from __future__ import annotations

import fcntl
import json
import os
import re
import stat
from calendar import monthrange
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Final, NotRequired, TypedDict

from obsidian_ingest.launch_agent import (
    DIRECTORY_FLAGS,
    HealthLogPathError,
    prepare_health_log_directory,
)

FILE_FLAGS: Final = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
SECRET_PATTERN: Final = re.compile(
    r"(?i)\b(token|password|secret|api[_-]?key)\s*[:=]\s*[^\s,;]+"
)
LOG_PATTERN: Final = re.compile(r"^(access|changes|errors)-(\d{4})-(\d{2})\.jsonl$")
RETENTION_DAYS: Final = {"access": 30, "errors": 90, "changes": 365}


class AuditPathError(Exception):
    pass


class AuditValueError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class AccessEvent:
    occurred_at: datetime
    session_id: str
    query_summary: str
    candidate_count: int
    selected_paths: tuple[str, ...]
    duration_ms: int
    fallback_used: bool
    result: str = "success"


@dataclass(frozen=True, slots=True)
class ChangeEvent:
    occurred_at: datetime
    session_id: str
    action: str
    target_path: str
    reason: str
    before_hash: str
    after_hash: str
    result: str = "success"
    capture_origin: str = ""
    validator_summary: str = ""
    indexed: bool = False
    retrieval_rank: int | None = None
    state: str = ""
    registry_match: bool | None = None
    routing_rule: str = ""
    requested_destination: str = ""
    final_destination: str = ""


@dataclass(frozen=True, slots=True)
class ErrorEvent:
    occurred_at: datetime
    session_id: str
    operation: str
    reason: str
    target_path: str
    retry_planned: bool
    result: str = "failed"
    capture_origin: str = ""
    state: str = ""


class AccessPayload(TypedDict):
    event: str
    occurred_at: str
    session_id: str
    query_summary: str
    candidate_count: int
    selected_paths: list[str]
    duration_ms: int
    fallback_used: bool
    result: str


class ChangePayload(TypedDict):
    event: str
    occurred_at: str
    session_id: str
    action: str
    target_path: str
    reason: str
    before_hash: str
    after_hash: str
    result: str
    capture_origin: str
    validator_summary: str
    indexed: bool
    retrieval_rank: int | None
    state: str
    registry_match: NotRequired[bool]
    routing_rule: NotRequired[str]
    requested_destination: NotRequired[str]
    final_destination: NotRequired[str]


class ErrorPayload(TypedDict):
    event: str
    occurred_at: str
    session_id: str
    operation: str
    reason: str
    target_path: str
    retry_planned: bool
    result: str
    capture_origin: str
    state: str


def append_access_event(vault: Path, event: AccessEvent) -> Path:
    payload = _access_payload(event)
    relative_path = Path("logs") / f"access-{event.occurred_at:%Y-%m}.jsonl"
    _append_json_line(vault, relative_path.name, payload)
    return Path(".obsidian-ingest") / relative_path


def append_change_event(vault: Path, event: ChangeEvent) -> Path:
    if event.action == "route":
        _validate_routing_event(event)
    payload: ChangePayload = {
        "event": "note.change",
        "occurred_at": event.occurred_at.isoformat(),
        "session_id": _summary(event.session_id, 80),
        "action": _summary(event.action, 40),
        "target_path": _relative_note_path(event.target_path),
        "reason": _summary(event.reason, 200),
        "before_hash": _summary(event.before_hash, 128),
        "after_hash": _summary(event.after_hash, 128),
        "result": event.result,
        "capture_origin": _summary(event.capture_origin, 40),
        "validator_summary": _summary(event.validator_summary, 120),
        "indexed": event.indexed,
        "retrieval_rank": event.retrieval_rank,
        "state": _summary(event.state, 40),
    }
    if event.action == "route":
        payload["registry_match"] = event.registry_match is True
        payload["routing_rule"] = _summary(event.routing_rule.strip(), 80)
        payload["requested_destination"] = _summary(event.requested_destination.strip(), 80)
        payload["final_destination"] = _summary(event.final_destination.strip(), 80)
    return _append_event(vault, event.occurred_at, "changes", payload)


def _validate_routing_event(event: ChangeEvent) -> None:
    if (
        not isinstance(event.registry_match, bool)
        or not _routing_text(event.routing_rule)
        or not _routing_text(event.requested_destination)
        or not _routing_text(event.final_destination)
    ):
        raise AuditValueError(
            "route events require registry_match, routing_rule, requested_destination, and final_destination"
        )


def _routing_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def append_error_event(vault: Path, event: ErrorEvent) -> Path:
    payload: ErrorPayload = {
        "event": "ai.error",
        "occurred_at": event.occurred_at.isoformat(),
        "session_id": _summary(event.session_id, 80),
        "operation": _summary(event.operation, 80),
        "reason": _summary(event.reason, 200),
        "target_path": _relative_note_path(event.target_path) if event.target_path else "",
        "retry_planned": event.retry_planned,
        "result": event.result,
        "capture_origin": _summary(event.capture_origin, 40),
        "state": _summary(event.state, 40),
    }
    return _append_event(vault, event.occurred_at, "errors", payload)


def cleanup_audit_logs(vault: Path, now: datetime) -> tuple[Path, ...]:
    removed: list[Path] = []
    try:
        prepare_health_log_directory(vault)
        with _open_logs_directory(vault) as descriptor:
            for filename in os.listdir(descriptor):
                match = LOG_PATTERN.fullmatch(filename)
                if match is None or not _expired_month(match, now):
                    continue
                metadata = os.stat(filename, dir_fd=descriptor, follow_symlinks=False)
                if not stat.S_ISREG(metadata.st_mode):
                    continue
                os.unlink(filename, dir_fd=descriptor)
                removed.append(Path(".obsidian-ingest/logs") / filename)
    except (HealthLogPathError, OSError) as error:
        raise AuditPathError("audit log path is unsafe") from error
    return tuple(sorted(removed))


def _expired_month(match: re.Match[str], now: datetime) -> bool:
    stream, year_text, month_text = match.groups()
    year = int(year_text)
    month = int(month_text)
    if not 1 <= month <= 12:
        return False
    month_end = datetime(
        year,
        month,
        monthrange(year, month)[1],
        tzinfo=now.tzinfo,
    ).date()
    cutoff = (now - timedelta(days=RETENTION_DAYS[stream])).date()
    return month_end < cutoff


def _access_payload(event: AccessEvent) -> AccessPayload:
    if event.candidate_count < 0 or event.duration_ms < 0:
        raise AuditValueError("audit counts must be non-negative")
    return {
        "event": "ai.access",
        "occurred_at": event.occurred_at.isoformat(),
        "session_id": _summary(event.session_id, 80),
        "query_summary": _summary(event.query_summary, 200),
        "candidate_count": event.candidate_count,
        "selected_paths": [_relative_note_path(item) for item in event.selected_paths],
        "duration_ms": event.duration_ms,
        "fallback_used": event.fallback_used,
        "result": event.result,
    }


def _summary(value: str, limit: int) -> str:
    compact = " ".join(value.split())
    redacted = SECRET_PATTERN.sub(lambda match: f"{match.group(1)}=[REDACTED]", compact)
    return redacted[:limit]


def _relative_note_path(value: str) -> str:
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise AuditPathError("audit note paths must be vault-relative")
    return path.as_posix()


def _append_json_line(
    vault: Path,
    filename: str,
    payload: AccessPayload | ChangePayload | ErrorPayload,
) -> None:
    try:
        prepare_health_log_directory(vault)
        with _open_log_file(vault, filename) as descriptor:
            line = json.dumps(
                payload,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            )
            os.write(descriptor, f"{line}\n".encode())
    except (HealthLogPathError, OSError) as error:
        raise AuditPathError("audit log path is unsafe") from error


def _append_event(
    vault: Path,
    occurred_at: datetime,
    stream: str,
    payload: AccessPayload | ChangePayload | ErrorPayload,
) -> Path:
    filename = f"{stream}-{occurred_at:%Y-%m}.jsonl"
    _append_json_line(vault, filename, payload)
    return Path(".obsidian-ingest/logs") / filename


@contextmanager
def _open_log_file(vault: Path, filename: str) -> Generator[int]:
    with _open_logs_directory(vault) as logs_descriptor:
        file_descriptor: int | None = None
        try:
            file_descriptor = os.open(
                filename,
                FILE_FLAGS,
                mode=0o600,
                dir_fd=logs_descriptor,
            )
            os.fchmod(file_descriptor, 0o600)
            fcntl.flock(file_descriptor, fcntl.LOCK_EX)
            yield file_descriptor
        finally:
            if file_descriptor is not None:
                fcntl.flock(file_descriptor, fcntl.LOCK_UN)
                os.close(file_descriptor)


@contextmanager
def _open_logs_directory(vault: Path) -> Generator[int]:
    vault_descriptor = os.open(vault, DIRECTORY_FLAGS)
    state_descriptor: int | None = None
    logs_descriptor: int | None = None
    try:
        state_descriptor = os.open(".obsidian-ingest", DIRECTORY_FLAGS, dir_fd=vault_descriptor)
        logs_descriptor = os.open("logs", DIRECTORY_FLAGS, dir_fd=state_descriptor)
        yield logs_descriptor
    finally:
        if logs_descriptor is not None:
            os.close(logs_descriptor)
        if state_descriptor is not None:
            os.close(state_descriptor)
        os.close(vault_descriptor)
