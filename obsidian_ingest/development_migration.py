from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from .audit import AuditPathError, AuditValueError, ChangeEvent, append_change_event
from .development_routing import (
    FrontmatterLike,
    registered_project_id_for_label,
    registered_project_ids,
    resolve_development_routing,
)
from .file_safety import move_no_overwrite, source_hash
from .note_validation import parse_frontmatter


@dataclass(frozen=True, slots=True)
class MigrationRecord:
    current_path: str
    planned_path: str
    reason: str
    metadata_changes: dict[str, str | list[str] | None]
    registry_match: bool
    routing_rule: str
    requested_destination: str
    final_destination: str
    updated_markdown: str = field(repr=False, compare=False)
    result: str = "planned"


@dataclass(frozen=True, slots=True)
class MigrationReport:
    dry_run: bool
    records: tuple[MigrationRecord, ...]


def plan_development_project_migration(vault: Path) -> MigrationReport:
    project_directory = vault / "개발" / "프로젝트"
    records: list[MigrationRecord] = []
    try:
        paths = tuple(sorted(path for path in project_directory.glob("*.md") if path.is_file()))
    except OSError:
        paths = ()
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        frontmatter, _body, issues = parse_frontmatter(text)
        if issues:
            continue
        current_path = path.relative_to(vault).as_posix()
        requested_destination = frontmatter.scalar("destination") or "개발/프로젝트"
        changes = _metadata_changes(vault, path, text, frontmatter)
        if not changes:
            decision = resolve_development_routing(vault, requested_destination, frontmatter)
            records.append(
                MigrationRecord(
                    current_path,
                    current_path,
                    decision.reason,
                    {},
                    decision.registry_match,
                    decision.routing_rule,
                    requested_destination,
                    decision.final_destination or "",
                    text,
                )
            )
            continue
        updated_markdown = _rewrite_metadata(text, changes)
        updated_frontmatter, _updated_body, updated_issues = parse_frontmatter(updated_markdown)
        if updated_issues:
            continue
        decision = resolve_development_routing(
            vault, requested_destination, updated_frontmatter
        )
        final_destination = decision.final_destination or "개발/프로젝트"
        planned_path = (Path(final_destination) / path.name).as_posix()
        records.append(
            MigrationRecord(
                current_path,
                planned_path,
                decision.reason,
                changes,
                decision.registry_match,
                decision.routing_rule,
                requested_destination,
                final_destination,
                updated_markdown,
            )
        )
    return MigrationReport(True, tuple(records))


def apply_development_project_migration(vault: Path, now: datetime | None = None) -> MigrationReport:
    planned = plan_development_project_migration(vault)
    occurred_at = now or datetime.now(UTC)
    applied: list[MigrationRecord] = []
    for record in planned.records:
        if not record.metadata_changes:
            applied.append(replace(record, result="skipped"))
            continue
        source = vault / record.current_path
        destination = vault / record.planned_path
        try:
            _ensure_safe_path(vault, source)
            _ensure_safe_path(vault, destination)
            before_hash = source_hash(source)
            if source != destination:
                move_no_overwrite(source, destination)
            _atomic_write(destination, record.updated_markdown)
            after_hash = source_hash(destination)
            _append_change(vault, record, occurred_at, before_hash, after_hash)
        except (AuditPathError, AuditValueError, OSError, UnicodeError):
            applied.append(replace(record, result="failed"))
            continue
        applied.append(replace(record, result="applied"))
    return MigrationReport(False, tuple(applied))


def write_migration_report(vault: Path, report: MigrationReport) -> Path:
    directory = vault / ".obsidian-ingest" / "reports"
    _ensure_safe_path(vault, directory / "report.json")
    filename = (
        "development-project-routing-dry-run.json"
        if report.dry_run
        else "development-project-routing-apply.json"
    )
    path = directory / filename
    payload = {
        "dry_run": report.dry_run,
        "records": [
            {
                "current_path": record.current_path,
                "planned_path": record.planned_path,
                "reason": record.reason,
                "metadata_changes": record.metadata_changes,
                "registry_match": record.registry_match,
                "routing_rule": record.routing_rule,
                "requested_destination": record.requested_destination,
                "final_destination": record.final_destination,
                "result": record.result,
            }
            for record in report.records
        ],
    }
    _atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return path.relative_to(vault)


def report_payload(report: MigrationReport) -> dict[str, object]:
    return {
        "dry_run": report.dry_run,
        "records": [
            {
                "current_path": record.current_path,
                "planned_path": record.planned_path,
                "reason": record.reason,
                "metadata_changes": record.metadata_changes,
                "registry_match": record.registry_match,
                "routing_rule": record.routing_rule,
                "requested_destination": record.requested_destination,
                "final_destination": record.final_destination,
                "result": record.result,
            }
            for record in report.records
        ],
    }


def _metadata_changes(
    vault: Path, path: Path, text: str, frontmatter: FrontmatterLike
) -> dict[str, str | list[str] | None]:
    project_id = frontmatter.scalar("project_id")
    if (
        frontmatter.scalar("ownership") == "user"
        and project_id in registered_project_ids(vault)
    ):
        return _user_project_changes(project_id, frontmatter)
    if _is_external_repository(frontmatter):
        source_repository = frontmatter.scalar("source_repository") or _repository_from_url(
            frontmatter.scalar("url")
        )
        if not source_repository:
            return {}
        changes: dict[str, str | list[str] | None] = {
            "resource_type": "tool",
            "ownership": "external",
            "source_repository": source_repository,
            "destination": "개발/도구",
            "projects": None,
        }
        if not frontmatter.has_key("related_projects"):
            changes["related_projects"] = []
        if frontmatter.has_key("project_id"):
            changes["project_id"] = None
        return changes
    project_id = project_id or registered_project_id_for_label(vault, _note_title(path, text))
    if project_id is None:
        return {}
    return _user_project_changes(project_id, frontmatter)


def _user_project_changes(
    project_id: str, frontmatter: FrontmatterLike
) -> dict[str, str | list[str] | None]:
    changes: dict[str, str | list[str] | None] = {
        "resource_type": "project_artifact",
        "ownership": "user",
        "project_id": project_id,
        "destination": "개발/프로젝트",
        "projects": None,
    }
    if not frontmatter.has_key("related_projects"):
        changes["related_projects"] = []
    return changes


def _is_external_repository(frontmatter: FrontmatterLike) -> bool:
    return (
        frontmatter.scalar("ownership") == "external"
        or frontmatter.scalar("source_type") == "repository"
        or bool(_repository_from_url(frontmatter.scalar("url")))
    )


def _repository_from_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.netloc.casefold() not in {"github.com", "www.github.com"}:
        return ""
    parts = tuple(part for part in parsed.path.split("/") if part)
    return "/".join(parts[:2]) if len(parts) >= 2 else ""


def _note_title(path: Path, text: str) -> str:
    title = next(
        (line[2:].strip() for line in text.splitlines() if line.startswith("# ")),
        path.stem,
    )
    return title.split(" — ", 1)[0]


def _rewrite_metadata(
    text: str, changes: dict[str, str | list[str] | None]
) -> str:
    lines = text.splitlines()
    closing = next((index for index, line in enumerate(lines[1:], 1) if line.strip() == "---"), -1)
    if not lines or lines[0].strip() != "---" or closing < 0:
        return text
    remaining = dict(changes)
    rewritten: list[str] = []
    for line in lines[1:closing]:
        key, separator, _value = line.partition(":")
        key = key.strip()
        if not separator or key not in remaining:
            rewritten.append(line)
            continue
        value = remaining.pop(key)
        if value is not None:
            rewritten.append(f"{key}: {_render_value(value)}")
    for key, value in remaining.items():
        if value is not None:
            rewritten.append(f"{key}: {_render_value(value)}")
    return "\n".join(("---", *rewritten, "---", *lines[closing + 1 :])) + "\n"


def _render_value(value: str | list[str]) -> str:
    if isinstance(value, list):
        return "[" + ", ".join(value) + "]"
    return value


def _ensure_safe_path(vault: Path, path: Path) -> None:
    vault_root = vault.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("unsafe migration path")
    path.resolve(strict=False).relative_to(vault_root)


def _atomic_write(path: Path, text: str) -> None:
    temporary = path.with_name(f".{path.name}.routing")
    if temporary.exists() or temporary.is_symlink():
        raise OSError("migration temporary path already exists")
    descriptor = os.open(
        temporary,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as output:
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _append_change(
    vault: Path,
    record: MigrationRecord,
    occurred_at: datetime,
    before_hash: str,
    after_hash: str,
) -> None:
    append_change_event(
        vault,
        ChangeEvent(
            occurred_at=occurred_at,
            session_id="development-project-migration",
            action="move" if record.current_path != record.planned_path else "update",
            target_path=record.planned_path,
            reason=record.reason,
            before_hash=before_hash,
            after_hash=after_hash,
            registry_match=record.registry_match,
            routing_rule=record.routing_rule,
            requested_destination=record.requested_destination,
            final_destination=record.final_destination,
        ),
    )
