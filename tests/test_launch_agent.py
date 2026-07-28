from __future__ import annotations

import stat
from pathlib import Path

from obsidian_ingest.launch_agent import (
    prepare_health_log_directory,
    render_health_launch_agent,
    render_launch_agent,
    render_watch_launch_agent,
)


def test_renders_periodic_launch_agent_with_explicit_environment() -> None:
    """Given stable runtime paths, when rendering the agent plist, then it is an independent periodic scanner."""
    # Given
    script = Path("/tmp/example-project/ingest.py")

    # When
    plist = render_launch_agent(
        script,
        Path("/tmp/example-vault"),
        Path("/tmp/example-project"),
        Path("/opt/homebrew/bin/uv"),
        "/tmp/example-user",
    )

    # Then
    assert "io.github.obsidian-direct-ingest" in plist
    assert "<key>StartCalendarInterval</key>" in plist
    assert "<key>Hour</key><integer>3</integer>" in plist
    assert "<key>Minute</key><integer>0</integer>" in plist
    assert "<string>daily</string>" in plist
    assert "<key>StartInterval</key>" not in plist
    assert "<key>WatchPaths</key>" not in plist
    assert "/tmp/example-user/.codex" in plist
    assert "/tmp/example-project" in plist
    assert "/" + "Users" + "/" not in plist


def test_renders_event_watcher_for_the_direct_inbox() -> None:
    script = Path("/tmp/example-project/ingest.py")
    vault = Path("/tmp/example-vault")

    plist = render_watch_launch_agent(
        script,
        vault,
        Path("/tmp/example-project"),
        Path("/opt/homebrew/bin/uv"),
        "/tmp/example-user",
    )

    assert "io.github.obsidian-direct-ingest.watch" in plist
    assert "<key>WatchPaths</key>" in plist
    assert f"<string>{vault / '수신함' / '직접 추가'}</string>" in plist
    assert "<string>watch</string>" in plist
    assert "<key>StartCalendarInterval</key>" not in plist
    assert "<key>ThrottleInterval</key><integer>10</integer>" in plist


def test_renders_separate_monthly_read_only_health_agent() -> None:
    script = Path("/tmp/example-project/ingest.py")

    plist = render_health_launch_agent(
        script,
        Path("/tmp/example-vault"),
        Path("/tmp/example-project"),
        Path("/opt/homebrew/bin/uv"),
        "/tmp/example-user",
    )

    assert "io.github.obsidian-direct-ingest.health" in plist
    assert "<key>Day</key><integer>1</integer>" in plist
    assert "<key>Hour</key><integer>21</integer>" in plist
    assert "<key>Minute</key><integer>15</integer>" in plist
    assert "<string>knowledge-check</string>" in plist
    assert "<string>daily</string>" not in plist
    assert "/tmp/example-vault/.obsidian-ingest/logs/knowledge-health.out.log" in plist
    assert "/tmp/example-vault/.obsidian-ingest/logs/knowledge-health.err.log" in plist
    assert "CODEX_HOME" not in plist


def test_prepare_health_log_directory_repairs_existing_permissions(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    logs = vault / ".obsidian-ingest" / "logs"
    logs.mkdir(parents=True)
    (vault / ".obsidian-ingest").chmod(0o755)
    logs.chmod(0o755)

    prepare_health_log_directory(vault)

    assert stat.S_IMODE((vault / ".obsidian-ingest").stat().st_mode) == 0o700
    assert stat.S_IMODE(logs.stat().st_mode) == 0o700
