from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import assert_never

from .audit import (
    AuditPathError,
    AuditValueError,
    ChangeEvent,
    ErrorEvent,
    append_change_event,
    append_error_event,
)
from .models import (
    CaptureAction,
    CaptureAuditPayload,
    CaptureAuditStatus,
    CapturePostflightPayload,
    CapturePostflightResult,
    CapturePostflightState,
    IngestConfig,
    OutcomeStatus,
    ProcessOutcome,
)


@dataclass(frozen=True, slots=True)
class CaptureAuditResult:
    status: CaptureAuditStatus
    log_path: Path | None = None


def capture_audit_payload(result: CaptureAuditResult) -> CaptureAuditPayload:
    return {
        "audit_status": result.status.value,
        "audit_pending": result.status is CaptureAuditStatus.PENDING,
        "audit_log_path": str(result.log_path) if result.log_path is not None else None,
    }


def audit_postflight(
    config: IngestConfig,
    result: CapturePostflightResult,
    action: CaptureAction,
    now: datetime,
) -> CaptureAuditResult:
    target = _safe_target(config.vault, result.path)
    try:
        match result.state:
            case CapturePostflightState.SEARCHABLE:
                return CaptureAuditResult(
                    CaptureAuditStatus.RECORDED,
                    append_change_event(
                        config.vault,
                        _change_event(result, action, target, now, indexed=True),
                    ),
                )
            case CapturePostflightState.SAVED_INDEX_PENDING:
                return CaptureAuditResult(
                    CaptureAuditStatus.RECORDED,
                    append_change_event(
                        config.vault,
                        _change_event(result, action, target, now, indexed=False),
                    ),
                )
            case CapturePostflightState.HELD:
                return CaptureAuditResult(
                    CaptureAuditStatus.RECORDED,
                    append_error_event(
                        config.vault,
                        ErrorEvent(
                            occurred_at=now,
                            session_id="",
                            operation=action.value,
                            reason=_first_issue(result.issue_codes),
                            target_path=target,
                            retry_planned=False,
                            result="held",
                            capture_origin=result.capture_origin.value,
                            state=result.state.value,
                        ),
                    ),
                )
            case _:
                assert_never(result.state)
    except (AuditPathError, AuditValueError):
        return CaptureAuditResult(CaptureAuditStatus.PENDING)


def raw_outcome_audits(
    config: IngestConfig,
    outcomes: tuple[ProcessOutcome, ...],
    postflights: list[CapturePostflightPayload],
    now: datetime,
) -> list[CaptureAuditPayload]:
    audits: list[CaptureAuditPayload] = []
    postflight_index = 0
    for outcome in outcomes:
        match outcome.status:
            case OutcomeStatus.PROMOTED:
                postflight = postflights[postflight_index]
                postflight_index += 1
                audits.append(_audit_fields(postflight))
                continue
            case OutcomeStatus.DUPLICATE:
                audits.append(capture_audit_payload(CaptureAuditResult(CaptureAuditStatus.NOT_REQUIRED)))
                continue
            case OutcomeStatus.HELD:
                audits.append(capture_audit_payload(_audit_raw_hold(config, outcome, now)))
                continue
            case _:
                assert_never(outcome.status)
    return audits


def _audit_raw_hold(
    config: IngestConfig,
    outcome: ProcessOutcome,
    now: datetime,
) -> CaptureAuditResult:
    try:
        path = append_error_event(
            config.vault,
            ErrorEvent(
                occurred_at=now,
                session_id="",
                operation=CaptureAction.CREATE.value,
                reason=outcome.reason,
                target_path=_safe_target(config.vault, outcome.source),
                retry_planned=False,
                result="held",
                capture_origin="direct-inbox",
                state=CapturePostflightState.HELD.value,
            ),
        )
    except (AuditPathError, AuditValueError):
        return CaptureAuditResult(CaptureAuditStatus.PENDING)
    return CaptureAuditResult(CaptureAuditStatus.RECORDED, path)


def _change_event(
    result: CapturePostflightResult,
    action: CaptureAction,
    target: str,
    now: datetime,
    *,
    indexed: bool,
) -> ChangeEvent:
    summary = "pass"
    if result.issue_codes:
        summary = f"pass:{result.issue_codes[0]}"
    return ChangeEvent(
        occurred_at=now,
        session_id="",
        action=action.value,
        target_path=target,
        reason="validator:pass",
        before_hash="",
        after_hash="",
        capture_origin=result.capture_origin.value,
        validator_summary=summary,
        indexed=indexed,
        retrieval_rank=result.rank,
        state=result.state.value,
    )


def _first_issue(issue_codes: tuple[str, ...]) -> str:
    return issue_codes[0] if issue_codes else "postflight.held"


def _safe_target(vault: Path, path: Path) -> str:
    try:
        return path.resolve(strict=False).relative_to(vault.resolve()).as_posix()
    except (OSError, ValueError):
        return ""


def _audit_fields(payload: CapturePostflightPayload) -> CaptureAuditPayload:
    return {
        "audit_status": payload["audit_status"],
        "audit_pending": payload["audit_pending"],
        "audit_log_path": payload["audit_log_path"],
    }
