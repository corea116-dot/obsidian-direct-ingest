from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import assert_never

from .capture_audit import CaptureAuditResult, audit_postflight, capture_audit_payload
from .capture_postflight import run_capture_postflight
from .models import (
    CaptureAction,
    CaptureAuditStatus,
    CaptureOrigin,
    CapturePostflightPayload,
    CapturePostflightResult,
    CapturePostflightState,
    IngestConfig,
)


def capture_postflight_payload(
    result: CapturePostflightResult,
    audit: CaptureAuditResult | None = None,
) -> CapturePostflightPayload:
    match result.state:
        case CapturePostflightState.SEARCHABLE:
            state = CapturePostflightState.SEARCHABLE.value
        case CapturePostflightState.SAVED_INDEX_PENDING:
            state = CapturePostflightState.SAVED_INDEX_PENDING.value
        case CapturePostflightState.HELD:
            state = CapturePostflightState.HELD.value
        case _:
            assert_never(result.state)
    audit_payload = capture_audit_payload(
        audit
        if audit is not None
        else CaptureAuditResult(CaptureAuditStatus.NOT_REQUIRED)
    )
    return {
        "path": str(result.path),
        "capture_origin": result.capture_origin.value,
        "state": state,
        "issue_codes": list(result.issue_codes),
        "future_query": result.future_query,
        "rank": result.rank,
        "top_paths": list(result.top_paths),
        "index_error_count": result.index_error_count,
        "pending_recorded": result.pending_recorded,
        **audit_payload,
    }


def capture_postflight_payloads(
    config: IngestConfig,
    paths: Sequence[Path],
    capture_origin: CaptureOrigin,
    now: datetime,
    action: CaptureAction = CaptureAction.CREATE,
) -> list[CapturePostflightPayload]:
    payloads: list[CapturePostflightPayload] = []
    for path in paths:
        result = run_capture_postflight(config, path, capture_origin, now)
        audit = audit_postflight(config, result, action, now)
        payloads.append(capture_postflight_payload(result, audit))
    return payloads


def verify_capture(
    config: IngestConfig,
    path: Path,
    capture_origin: CaptureOrigin,
    now: datetime,
    action: CaptureAction,
) -> int:
    result = run_capture_postflight(config, path, capture_origin, now)
    audit = audit_postflight(config, result, action, now)
    print(json.dumps(capture_postflight_payload(result, audit), ensure_ascii=False))
    return 0
