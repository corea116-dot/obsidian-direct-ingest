from __future__ import annotations

import os
import re
import sqlite3
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from .errors import CodexRunError
from .file_safety import (
    destination_directory,
    ensure_safe_directory,
    move_no_overwrite,
    publish,
    source_hash,
)
from .models import (
    CaptureOrigin,
    Classification,
    Classifier,
    Confidence,
    IngestConfig,
    OutcomeStatus,
)
from .storage import delete_pending, pending_promotions, record_processed

if TYPE_CHECKING:
    from .routing import RoutingContext

INGEST_METADATA_KEYS: Final = frozenset({"capture_origin", "destination", "knowledge_role"})
VALIDATOR_ISSUE: Final = re.compile(r"^-\s+([a-z0-9_.-]+):")


@dataclass(frozen=True, slots=True)
class StageReady:
    staged: Path
    destination_dir: Path


@dataclass(frozen=True, slots=True)
class StageHeld:
    reason: str


StageOutcome = StageReady | StageHeld


def classify(
    source: Path, classifier: Classifier, context: RoutingContext
) -> tuple[Classification | None, str]:
    try:
        medium = classifier.classify(source, "medium", context)
    except CodexRunError as error:
        return None, str(error)
    if medium.confidence is Confidence.HIGH:
        return medium, ""
    try:
        high = classifier.classify(source, "high", context)
    except CodexRunError as error:
        return None, str(error)
    if high.confidence is Confidence.HIGH:
        return high, ""
    return None, "low-confidence"


def stage_valid(
    config: IngestConfig, classification: Classification, sha256: str
) -> StageOutcome:
    destination_dir = destination_directory(config, classification.destination)
    if destination_dir is None:
        return StageHeld("invalid-destination")
    if not ensure_safe_directory(config, config.staging_dir):
        return StageHeld("staging-unavailable")
    try:
        staged = config.staging_dir / f"{sha256}.md"
        staged.write_text(_with_ingest_metadata(classification), encoding="utf-8")
    except OSError:
        return StageHeld("staging-write-failed")
    validation_reason = _validation_failure_reason(config, staged)
    if validation_reason is not None:
        staged.unlink(missing_ok=True)
        return StageHeld(validation_reason)
    return StageReady(staged, destination_dir)


def _with_ingest_metadata(classification: Classification) -> str:
    """Attach non-forgeable capture metadata before the local validator reads the note."""
    lines = classification.markdown.splitlines()
    if not lines or lines[0].strip() != "---":
        return classification.markdown
    closing = next((index for index, line in enumerate(lines[1:], 1) if line.strip() == "---"), -1)
    if closing < 0:
        return classification.markdown
    frontmatter = [
        line
        for line in lines[1:closing]
        if _frontmatter_key(line) not in INGEST_METADATA_KEYS
    ]
    metadata = (
        f"capture_origin: {CaptureOrigin.DIRECT_INBOX.value}",
        f"destination: {classification.destination}",
        f"knowledge_role: {classification.role.value}",
    )
    return "\n".join(("---", *metadata, *frontmatter, "---", *lines[closing + 1 :])) + "\n"


def _frontmatter_key(line: str) -> str:
    if ":" not in line:
        return ""
    return line.split(":", 1)[0].strip()


def recover_pending(config: IngestConfig, connection: sqlite3.Connection) -> None:
    if not ensure_safe_directory(config, config.archive_dir) or not ensure_safe_directory(
        config, config.staging_dir
    ):
        return
    for sha256, source_text, archive_text, staged_text, destination, title, output_hash in pending_promotions(
        connection
    ):
        source = Path(source_text)
        archive = Path(archive_text)
        staged = Path(staged_text)
        if (
            source.parent != config.inbox
            or archive.parent != config.archive_dir
            or staged.parent != config.staging_dir
        ):
            continue
        destination_dir = destination_directory(config, destination)
        if archive.exists() and staged.exists() and destination_dir is not None:
            try:
                publish(staged, destination_dir, title)
            except OSError:
                continue
            record_processed(connection, sha256, OutcomeStatus.PROMOTED)
            delete_pending(connection, sha256)
            continue
        if (
            archive.exists()
            and not staged.exists()
            and destination_dir is not None
            and _published_hash_matches(destination_dir, title, output_hash)
        ):
            record_processed(connection, sha256, OutcomeStatus.PROMOTED)
            delete_pending(connection, sha256)
            continue
        if archive.exists() and not staged.exists() and not source.exists():
            if not ensure_safe_directory(config, config.inbox):
                continue
            try:
                move_no_overwrite(archive, source)
            except OSError:
                continue
            delete_pending(connection, sha256)


def _validation_failure_reason(config: IngestConfig, staged: Path) -> str | None:
    environment = dict(os.environ)
    environment["UV_CACHE_DIR"] = str(config.state_dir / "uv-cache")
    try:
        completed = subprocess.run(
            ("uv", "run", str(config.validator), str(staged)),
            check=False,
            capture_output=True,
            env=environment,
            text=True,
        )
    except (OSError, UnicodeError):
        return "quality:validator-unavailable"
    if completed.returncode == 0 and completed.stdout.startswith("PASS "):
        return None
    issue = next(
        (matched.group(1) for line in completed.stderr.splitlines() if (matched := VALIDATOR_ISSUE.match(line))),
        "",
    )
    return _quality_reason(issue)


def _quality_reason(issue: str) -> str:
    if issue == "insufficient-source-for-quality-contract":
        return issue
    if issue == "frontmatter.boundary":
        return "quality:source-boundary"
    if issue:
        return f"quality:{issue}"
    return "quality:validation-failed"


def _published_hash_matches(destination_dir: Path, title: str, output_hash: str) -> bool:
    if not output_hash:
        return False
    for candidate in destination_dir.glob(f"{title}*.md"):
        if not candidate.is_file():
            continue
        try:
            if source_hash(candidate) == output_hash:
                return True
        except OSError:
            continue
    return False
