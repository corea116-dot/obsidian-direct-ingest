from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from pathlib import Path

from .errors import SourceChangedError
from .field_index import ensure_new_field
from .file_safety import (
    FIELD_DESTINATION,
    archive_destination,
    archive_source,
    destination_directory,
    ensure_safe_directory,
    move_no_overwrite,
    publish,
    safe_title,
    source_hash,
    source_matches,
    source_snapshot,
)
from .file_safety import cleanup_expired as cleanup_expired
from .models import Classifier, IngestConfig, KnowledgeRole, OutcomeStatus, ProcessOutcome
from .promotion import classify, recover_pending, stage_valid
from .routing import direct_inbox_context
from .storage import (
    delete_pending,
    open_database,
    record_held,
    record_pending,
    record_processed,
    source_is_held,
    source_is_processed,
    urls_are_known,
    urls_in_text,
)


def process_stable_sources(
    config: IngestConfig, classifier: Classifier, now: datetime
) -> tuple[ProcessOutcome, ...]:
    if not all(
        (
            ensure_safe_directory(config, config.inbox),
            ensure_safe_directory(config, config.archive_dir),
            ensure_safe_directory(config, config.staging_dir),
        )
    ):
        return ()
    outcomes: list[ProcessOutcome] = []
    stable_sources: list[Path] = []
    for source in sorted(config.inbox.glob("*.md")):
        try:
            metadata = source.stat(follow_symlinks=False)
            if source.is_symlink() or source.name.startswith(".") or metadata.st_size == 0:
                continue
            modified = datetime.fromtimestamp(metadata.st_mtime, tz=now.tzinfo)
            if now - modified >= timedelta(seconds=config.stability_seconds):
                stable_sources.append(source)
        except OSError:
            outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "source-unavailable", None))
    with open_database(config.database) as connection:
        recover_pending(config, connection)
        batch_hashes: set[str] = set()
        batch_urls: set[str] = set()
        for source in stable_sources:
            try:
                source_stat = source.stat(follow_symlinks=False)
            except OSError:
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "source-unavailable", None))
                continue
            if source.is_symlink() or source.name.startswith(".") or source_stat.st_size == 0:
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "unsupported-or-empty", None))
                continue
            modified = datetime.fromtimestamp(source_stat.st_mtime, tz=now.tzinfo)
            if now - modified < timedelta(seconds=config.stability_seconds):
                continue
            try:
                snapshot_name = hashlib.sha256(str(source).encode("utf-8")).hexdigest()
                snapshot = config.staging_dir / f"{snapshot_name}.source.md"
                sha256, source_identity = source_snapshot(source, snapshot)
                source_text = snapshot.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "unreadable-source", None))
                continue
            if source_is_held(connection, sha256):
                snapshot.unlink(missing_ok=True)
                continue
            urls = urls_in_text(source_text)
            if (
                sha256 in batch_hashes
                or bool(batch_urls.intersection(urls))
                or source_is_processed(connection, sha256)
                or urls_are_known(connection, urls)
            ):
                if not source_matches(source, source_identity, sha256):
                    snapshot.unlink(missing_ok=True)
                    outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "source-changed", None))
                    continue
                try:
                    archived = archive_source(
                        source, archive_destination(config, source, sha256), source_identity, sha256
                    )
                except SourceChangedError:
                    snapshot.unlink(missing_ok=True)
                    outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "source-changed", None))
                    continue
                except OSError:
                    outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "archive-failed", None))
                    record_held(connection, sha256, "archive-failed")
                    continue
                record_processed(connection, sha256, OutcomeStatus.DUPLICATE)
                batch_hashes.add(sha256)
                batch_urls.update(urls)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.DUPLICATE, str(archived), None))
                snapshot.unlink(missing_ok=True)
                continue
            routing_context = direct_inbox_context(config, source_text, now)
            classification, hold_reason = classify(snapshot, classifier, routing_context)
            if classification is None:
                snapshot.unlink(missing_ok=True)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, hold_reason, None))
                record_held(connection, sha256, hold_reason)
                continue
            if classification.role is KnowledgeRole.VAULT_GOVERNANCE:
                snapshot.unlink(missing_ok=True)
                reason = "requires-trusted-conversation-capture"
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, reason, None))
                record_held(connection, sha256, reason)
                continue
            staged = stage_valid(config, classification, sha256)
            destination_dir = destination_directory(config, classification.destination)
            if staged is None or destination_dir is None:
                if staged is not None:
                    staged.unlink(missing_ok=True)
                snapshot.unlink(missing_ok=True)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "validation-or-destination", None))
                record_held(connection, sha256, "validation-or-destination")
                continue
            title = safe_title(classification.markdown, source.stem)
            if not source_matches(source, source_identity, sha256):
                staged.unlink(missing_ok=True)
                snapshot.unlink(missing_ok=True)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "source-changed", None))
                continue
            try:
                archive_path = archive_destination(config, source, sha256)
                output_hash = source_hash(staged)
            except OSError:
                staged.unlink(missing_ok=True)
                snapshot.unlink(missing_ok=True)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "archive-failed", None))
                record_held(connection, sha256, "archive-failed")
                continue
            record_pending(
                connection,
                sha256,
                source,
                archive_path,
                staged,
                classification.destination,
                title,
                output_hash,
            )
            try:
                archived = archive_source(source, archive_path, source_identity, sha256)
            except SourceChangedError:
                delete_pending(connection, sha256)
                staged.unlink(missing_ok=True)
                snapshot.unlink(missing_ok=True)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "source-changed", None))
                continue
            except OSError:
                delete_pending(connection, sha256)
                snapshot.unlink(missing_ok=True)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "archive-failed", None))
                record_held(connection, sha256, "archive-failed")
                continue
            try:
                published = publish(staged, destination_dir, title)
            except OSError:
                try:
                    move_no_overwrite(archived, source)
                    delete_pending(connection, sha256)
                    reason = "publish-failed"
                except OSError:
                    reason = "publish-recovery-pending"
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, reason, None))
                record_held(connection, sha256, reason)
                snapshot.unlink(missing_ok=True)
                continue
            if FIELD_DESTINATION.fullmatch(classification.destination) is not None:
                note_link = str(published.relative_to(config.vault).with_suffix(""))
                ensure_new_field(config, classification.destination, classification.markdown, note_link)
            snapshot.unlink(missing_ok=True)
            record_processed(connection, sha256, OutcomeStatus.PROMOTED)
            delete_pending(connection, sha256)
            batch_hashes.add(sha256)
            batch_urls.update(urls)
            outcomes.append(ProcessOutcome(source, OutcomeStatus.PROMOTED, str(archived), published))
    return tuple(outcomes)
