from __future__ import annotations

import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path

from obsidian_ingest.operational_logs import (
    OperationalLogPolicy,
    maintain_operational_logs,
)

NOW = datetime(2026, 7, 28, 12, 0, tzinfo=UTC)


def test_maintenance_rotates_large_log_and_retains_three_private_archives(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    logs = vault / ".obsidian-ingest" / "logs"
    logs.mkdir(parents=True)
    current = logs / "watcher.out.log"
    current.write_text("newest payload", encoding="utf-8")
    current.chmod(0o644)
    for offset in range(3):
        archived = logs / f"watcher.out.log.2026072{offset}T120000Z"
        archived.write_text(str(offset), encoding="utf-8")
        archived.chmod(0o644)

    result = maintain_operational_logs(
        vault,
        NOW,
        OperationalLogPolicy(max_bytes=8, retained_archives=3),
    )

    archives = sorted(logs.glob("watcher.out.log.*"))
    assert current.read_text(encoding="utf-8") == ""
    assert len(archives) == 3
    assert any(path.read_text(encoding="utf-8") == "newest payload" for path in archives)
    assert result.rotated == (Path(".obsidian-ingest/logs/watcher.out.log"),)
    assert len(result.removed) == 1
    assert stat.S_IMODE(current.stat().st_mode) == 0o600
    assert all(stat.S_IMODE(path.stat().st_mode) == 0o600 for path in archives)


def test_maintenance_hardens_private_state_files_without_rotating_small_logs(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    logs = vault / ".obsidian-ingest" / "logs"
    logs.mkdir(parents=True)
    database = vault / ".obsidian-ingest" / "state.sqlite3"
    lock = vault / ".obsidian-ingest" / "scan.lock"
    current = logs / "knowledge-health.err.log"
    for path in (database, lock, current):
        path.write_text("small", encoding="utf-8")
        path.chmod(0o644)

    result = maintain_operational_logs(vault, NOW)

    assert result.rotated == ()
    assert result.removed == ()
    assert stat.S_IMODE(database.stat().st_mode) == 0o600
    assert stat.S_IMODE(lock.stat().st_mode) == 0o600
    assert stat.S_IMODE(current.stat().st_mode) == 0o600


def test_maintenance_ignores_symlinked_operational_log(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    logs = vault / ".obsidian-ingest" / "logs"
    logs.mkdir(parents=True)
    outside = tmp_path / "outside.log"
    outside.write_text("outside payload", encoding="utf-8")
    (logs / "watcher.err.log").symlink_to(outside)

    result = maintain_operational_logs(
        vault,
        NOW + timedelta(seconds=1),
        OperationalLogPolicy(max_bytes=1, retained_archives=3),
    )

    assert result.rotated == ()
    assert outside.read_text(encoding="utf-8") == "outside payload"
