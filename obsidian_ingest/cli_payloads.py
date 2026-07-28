from __future__ import annotations

from .index_models import IndexSyncResult
from .models import CaptureAuditPayload, ProcessOutcome, ProcessOutcomePayload


def outcome_payload(
    outcome: ProcessOutcome,
    audit: CaptureAuditPayload,
) -> ProcessOutcomePayload:
    return {
        "source": str(outcome.source),
        "status": outcome.status.value,
        "reason": outcome.reason,
        "published": str(outcome.published) if outcome.published else None,
        **audit,
    }


def sync_payload(result: IndexSyncResult) -> dict[str, int | str]:
    return {
        "scanned_count": result.scanned_count,
        "read_count": result.read_count,
        "indexed_count": result.indexed_count,
        "removed_count": result.removed_count,
        "error_count": result.error_count,
        "last_synced_at": result.last_synced_at,
    }
