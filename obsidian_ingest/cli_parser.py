from __future__ import annotations

import argparse
from enum import StrEnum
from pathlib import Path
from typing import Final

from .models import CaptureAction, CaptureOrigin

DEFAULT_CODEX: Final = Path("codex")
DEFAULT_TRASH: Final = Path.home() / ".Trash"
DEFAULT_UV: Final = Path("uv")


class PlistCommand(StrEnum):
    DAILY = "render-plist"
    HEALTH = "render-health-plist"
    WATCH = "render-watch-plist"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="obsidian-direct-ingest")
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("scan", "daily", "watch"):
        command = subparsers.add_parser(name)
        command.add_argument("--vault", type=Path, required=True)
        command.add_argument("--codex-bin", type=Path, default=DEFAULT_CODEX)
        command.add_argument("--cleanup-expired", action="store_true")
        if name == "watch":
            command.add_argument("--debounce-seconds", type=int, default=90)
    (sync := subparsers.add_parser("sync-index")).add_argument("--vault", type=Path, required=True)
    sync.add_argument("--path", type=Path)
    verify = subparsers.add_parser("verify-capture")
    verify.add_argument("--vault", type=Path, required=True)
    verify.add_argument("--path", type=Path, required=True)
    verify.add_argument(
        "--capture-origin",
        type=CaptureOrigin,
        choices=tuple(CaptureOrigin),
        default=CaptureOrigin.TRUSTED_CONVERSATION,
    )
    verify.add_argument(
        "--action",
        type=CaptureAction,
        choices=tuple(CaptureAction),
        default=CaptureAction.CREATE,
    )
    search = subparsers.add_parser("search")
    search.add_argument("--vault", type=Path, required=True)
    search.add_argument("--include-system", action="store_true")
    search.add_argument("--routing", action="store_true")
    search.add_argument("query")
    retrieve = subparsers.add_parser("retrieve")
    retrieve.add_argument("--vault", type=Path, required=True)
    retrieve.add_argument("--note-id", type=int, action="append", required=True)
    retrieve.add_argument("--used-chars", type=int, default=0)
    retrieve.add_argument("query")
    (check := subparsers.add_parser("index-check")).add_argument("--vault", type=Path, required=True)
    check.add_argument("--full", action="store_true")
    subparsers.add_parser("index-rebuild").add_argument("--vault", type=Path, required=True)
    subparsers.add_parser("knowledge-check").add_argument("--vault", type=Path, required=True)
    subparsers.add_parser("maintain-logs").add_argument("--vault", type=Path, required=True)
    cleanup = subparsers.add_parser("cleanup")
    cleanup.add_argument("--vault", type=Path, required=True)
    cleanup.add_argument("--trash", type=Path, default=DEFAULT_TRASH)
    migration = subparsers.add_parser("migrate-development-projects")
    migration.add_argument("--vault", type=Path, required=True)
    migration.add_argument("--apply", action="store_true")
    audit_access = subparsers.add_parser("audit-access")
    audit_access.add_argument("--vault", type=Path, required=True)
    audit_access.add_argument("--session-id", default="")
    audit_access.add_argument("--query", required=True)
    audit_access.add_argument("--candidates", type=int, default=0)
    audit_access.add_argument("--selected", action="append", default=[])
    audit_access.add_argument("--duration-ms", type=int, default=0)
    audit_access.add_argument("--fallback-used", action="store_true")
    audit_access.add_argument("--result", choices=("success", "held", "failed"), default="success")
    audit_change = subparsers.add_parser("audit-change")
    audit_change.add_argument("--vault", type=Path, required=True)
    audit_change.add_argument("--session-id", default="")
    audit_change.add_argument(
        "--action",
        choices=("create", "update", "merge", "move", "trash", "archive", "route"),
        required=True,
    )
    audit_change.add_argument("--target", required=True)
    audit_change.add_argument("--reason", required=True)
    audit_change.add_argument("--before-hash", default="")
    audit_change.add_argument("--after-hash", default="")
    audit_change.add_argument("--registry-match", choices=("true", "false"), default=None)
    audit_change.add_argument("--routing-rule", default="")
    audit_change.add_argument("--requested-destination", default="")
    audit_change.add_argument("--final-destination", default="")
    audit_change.add_argument("--result", choices=("success", "held", "failed"), default="success")
    audit_error = subparsers.add_parser("audit-error")
    audit_error.add_argument("--vault", type=Path, required=True)
    audit_error.add_argument("--session-id", default="")
    audit_error.add_argument("--operation", required=True)
    audit_error.add_argument("--target", default="")
    audit_error.add_argument("--reason", required=True)
    audit_error.add_argument("--retry-planned", action="store_true")
    audit_error.add_argument("--result", choices=("success", "held", "failed"), default="failed")
    for name in ("render-plist", "render-health-plist", "render-watch-plist"):
        plist = subparsers.add_parser(name)
        plist.add_argument("--vault", type=Path, required=True)
        plist.add_argument("--home", default=str(Path.home()))
        plist.add_argument("--uv", type=Path, default=DEFAULT_UV)
    return parser
