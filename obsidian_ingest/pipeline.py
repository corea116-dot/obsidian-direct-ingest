from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import assert_never

from .audit import AuditPathError, AuditValueError, ChangeEvent, append_change_event
from .candidate_note import with_original_content
from .development_routing import RoutingDecision
from .errors import ExtractionError, SourceChangedError
from .extraction import extract_to_markdown
from .field_index import ensure_new_field
from .file_safety import (
    FIELD_DESTINATION,
    archive_destination,
    archive_source,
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
from .promotion import StageHeld, StageReady, classify, recover_pending, stage_valid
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


def has_unseen_sources(config: IngestConfig) -> bool:
    if not ensure_safe_directory(config, config.inbox):
        return False
    sources = _inbox_sources(config)
    if not sources:
        return False
    with open_database(config.database) as connection:
        for source in sources:
            try:
                sha256 = source_hash(source)
            except (OSError, UnicodeError):
                return True
            if not source_is_held(connection, sha256) and not source_is_processed(connection, sha256):
                return True
    return False


def has_inbox_sources(config: IngestConfig) -> bool:
    return bool(_inbox_sources(config))


def _inbox_sources(config: IngestConfig) -> tuple[Path, ...]:
    try:
        return tuple(
            sorted(
                (
                    source
                    for source in config.inbox.iterdir()
                    if source.is_file() and not source.is_symlink() and not source.name.startswith(".")
                ),
                key=lambda source: source.name,
            )
        )
    except OSError:
        return ()


def _cleanup_snapshot(snapshot: Path, extracted: Path) -> None:
    snapshot.unlink(missing_ok=True)
    extracted.unlink(missing_ok=True)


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
    for source in _inbox_sources(config):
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
                snapshot = config.staging_dir / f"{snapshot_name}.source{source.suffix.lower()}"
                extracted = config.staging_dir / f"{snapshot_name}.extracted.md"
                sha256, source_identity = source_snapshot(source, snapshot)
            except (OSError, UnicodeError):
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "unreadable-source", None))
                continue
            if source_is_held(connection, sha256):
                _cleanup_snapshot(snapshot, extracted)
                continue
            try:
                extraction = extract_to_markdown(snapshot, extracted, sha256, source.name)
                source_text = extraction.markdown
            except ExtractionError as error:
                _cleanup_snapshot(snapshot, extracted)
                reason = str(error) or "extraction-failed"
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, reason, None))
                record_held(connection, sha256, reason)
                continue
            urls = urls_in_text(source_text)
            if (
                sha256 in batch_hashes
                or bool(batch_urls.intersection(urls))
                or source_is_processed(connection, sha256)
                or urls_are_known(connection, urls)
            ):
                if not source_matches(source, source_identity, sha256):
                    _cleanup_snapshot(snapshot, extracted)
                    outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "source-changed", None))
                    continue
                try:
                    archived = archive_source(
                        source, archive_destination(config, source, sha256), source_identity, sha256
                    )
                except SourceChangedError:
                    _cleanup_snapshot(snapshot, extracted)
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
                _cleanup_snapshot(snapshot, extracted)
                continue
            routing_context = direct_inbox_context(config, source_text, now)
            classification, hold_reason = classify(extracted, classifier, routing_context)
            if classification is None:
                _cleanup_snapshot(snapshot, extracted)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, hold_reason, None))
                record_held(connection, sha256, hold_reason)
                continue
            if classification.role is KnowledgeRole.VAULT_GOVERNANCE:
                _cleanup_snapshot(snapshot, extracted)
                reason = "requires-trusted-conversation-capture"
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, reason, None))
                record_held(connection, sha256, reason)
                continue
            candidate = with_original_content(classification, source, sha256, extraction)
            stage_outcome = stage_valid(config, candidate, sha256)
            match stage_outcome:
                case StageHeld(reason=held_reason, decision=decision):
                    if decision is not None and not _record_routing_decision(
                        config, source, decision, now
                    ):
                        held_reason = "routing-audit-failed"
                    _cleanup_snapshot(snapshot, extracted)
                    outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, held_reason, None))
                    record_held(connection, sha256, held_reason)
                    continue
                case StageReady(
                    staged=staged, destination_dir=destination_dir, decision=decision
                ):
                    if not _record_routing_decision(config, source, decision, now):
                        staged.unlink(missing_ok=True)
                        _cleanup_snapshot(snapshot, extracted)
                        outcomes.append(
                            ProcessOutcome(source, OutcomeStatus.HELD, "routing-audit-failed", None)
                        )
                        record_held(connection, sha256, "routing-audit-failed")
                        continue
                case _:
                    assert_never(stage_outcome)
            title = safe_title(candidate.markdown, source.stem)
            if not source_matches(source, source_identity, sha256):
                staged.unlink(missing_ok=True)
                _cleanup_snapshot(snapshot, extracted)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "source-changed", None))
                continue
            try:
                archive_path = archive_destination(config, source, sha256)
                output_hash = source_hash(staged)
            except OSError:
                staged.unlink(missing_ok=True)
                _cleanup_snapshot(snapshot, extracted)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "archive-failed", None))
                record_held(connection, sha256, "archive-failed")
                continue
            record_pending(
                connection,
                sha256,
                source,
                archive_path,
                staged,
                decision.final_destination or "",
                title,
                output_hash,
            )
            try:
                archived = archive_source(source, archive_path, source_identity, sha256)
            except SourceChangedError:
                delete_pending(connection, sha256)
                staged.unlink(missing_ok=True)
                _cleanup_snapshot(snapshot, extracted)
                outcomes.append(ProcessOutcome(source, OutcomeStatus.HELD, "source-changed", None))
                continue
            except OSError:
                delete_pending(connection, sha256)
                _cleanup_snapshot(snapshot, extracted)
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
                _cleanup_snapshot(snapshot, extracted)
                continue
            final_destination = decision.final_destination or ""
            if FIELD_DESTINATION.fullmatch(final_destination) is not None:
                note_link = str(published.relative_to(config.vault).with_suffix(""))
                ensure_new_field(config, final_destination, candidate.markdown, note_link)
            _cleanup_snapshot(snapshot, extracted)
            record_processed(connection, sha256, OutcomeStatus.PROMOTED)
            delete_pending(connection, sha256)
            batch_hashes.add(sha256)
            batch_urls.update(urls)
            outcomes.append(ProcessOutcome(source, OutcomeStatus.PROMOTED, str(archived), published))
    return tuple(outcomes)


def _record_routing_decision(
    config: IngestConfig, source: Path, decision: RoutingDecision, now: datetime
) -> bool:
    if decision.routing_rule == "non-development":
        return True
    try:
        target = source.resolve(strict=False).relative_to(config.vault.resolve()).as_posix()
        append_change_event(
            config.vault,
            ChangeEvent(
                occurred_at=now,
                session_id="",
                action="route",
                target_path=target,
                reason=decision.reason,
                before_hash="",
                after_hash="",
                result="success" if decision.final_destination else "held",
                registry_match=decision.registry_match,
                routing_rule=decision.routing_rule,
                requested_destination=decision.requested_destination,
                final_destination=decision.final_destination or "held",
            ),
        )
    except (AuditPathError, AuditValueError, OSError, ValueError):
        return False
    return True
