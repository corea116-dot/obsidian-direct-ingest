from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from enum import StrEnum
from typing import assert_never

from obsidian_ingest.audit import (
    AccessEvent,
    ChangeEvent,
    ErrorEvent,
    append_access_event,
    append_change_event,
    append_error_event,
)


class AuditCommand(StrEnum):
    ACCESS = "audit-access"
    CHANGE = "audit-change"
    ERROR = "audit-error"


def run_audit_command(arguments: argparse.Namespace) -> int:
    now = datetime.now(UTC)
    vault = arguments.vault.resolve()
    command = AuditCommand(arguments.command)
    match command:
        case AuditCommand.ACCESS:
            path = append_access_event(
                vault,
                AccessEvent(
                    now,
                    arguments.session_id,
                    arguments.query,
                    arguments.candidates,
                    tuple(arguments.selected),
                    arguments.duration_ms,
                    arguments.fallback_used,
                    arguments.result,
                ),
            )
        case AuditCommand.CHANGE:
            missing = _missing_routing_fields(arguments)
            if missing:
                print(
                    json.dumps(
                        {"status": "error", "issue": "route-fields-required", "missing": missing},
                        ensure_ascii=False,
                    ),
                    file=sys.stderr,
                )
                return 2
            path = append_change_event(
                vault,
                ChangeEvent(
                    now,
                    arguments.session_id,
                    arguments.action,
                    arguments.target,
                    arguments.reason,
                    arguments.before_hash,
                    arguments.after_hash,
                    arguments.result,
                    registry_match=(
                        None
                        if not arguments.registry_match
                        else arguments.registry_match == "true"
                    ),
                    routing_rule=arguments.routing_rule,
                    requested_destination=arguments.requested_destination,
                    final_destination=arguments.final_destination,
                ),
            )
        case AuditCommand.ERROR:
            path = append_error_event(
                vault,
                ErrorEvent(
                    now,
                    arguments.session_id,
                    arguments.operation,
                    arguments.reason,
                    arguments.target,
                    arguments.retry_planned,
                    arguments.result,
                ),
            )
        case _:
            assert_never(command)
    print(json.dumps({"status": "ok", "log_path": str(path)}, ensure_ascii=False))
    return 0


def _missing_routing_fields(arguments: argparse.Namespace) -> list[str]:
    if arguments.action != "route":
        return []
    missing = [] if arguments.registry_match in {"true", "false"} else ["registry_match"]
    values = {
        "routing_rule": arguments.routing_rule,
        "requested_destination": arguments.requested_destination,
        "final_destination": arguments.final_destination,
    }
    return [*missing, *(name for name, value in values.items() if not _routing_text(value))]


def _routing_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())
