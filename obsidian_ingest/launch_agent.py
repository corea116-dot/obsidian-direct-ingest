from __future__ import annotations

import os
from html import escape
from pathlib import Path
from typing import Final

LABEL = "io.github.obsidian-direct-ingest"
HEALTH_LABEL = f"{LABEL}.health"
WATCH_LABEL = f"{LABEL}.watch"
DIRECTORY_FLAGS: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class HealthLogPathError(Exception):
    def __str__(self) -> str:
        return "health log directory is unsafe"


def prepare_health_log_directory(vault: Path) -> None:
    try:
        vault.mkdir(parents=True, exist_ok=True)
        vault_descriptor = os.open(vault, DIRECTORY_FLAGS)
    except OSError as error:
        raise HealthLogPathError from error
    state_descriptor: int | None = None
    logs_descriptor: int | None = None
    try:
        state_descriptor = _open_or_create_directory(vault_descriptor, ".obsidian-ingest")
        logs_descriptor = _open_or_create_directory(state_descriptor, "logs")
    finally:
        if logs_descriptor is not None:
            os.close(logs_descriptor)
        if state_descriptor is not None:
            os.close(state_descriptor)
        os.close(vault_descriptor)


def prepare_state_directory(vault: Path) -> None:
    try:
        vault.mkdir(parents=True, exist_ok=True)
        vault_descriptor = os.open(vault, DIRECTORY_FLAGS)
    except OSError as error:
        raise HealthLogPathError from error
    state_descriptor: int | None = None
    try:
        state_descriptor = _open_or_create_directory(vault_descriptor, ".obsidian-ingest")
    finally:
        if state_descriptor is not None:
            os.close(state_descriptor)
        os.close(vault_descriptor)


def _open_or_create_directory(parent: int, name: str) -> int:
    try:
        descriptor = os.open(name, DIRECTORY_FLAGS, dir_fd=parent)
    except FileNotFoundError:
        try:
            os.mkdir(name, mode=0o700, dir_fd=parent)
            descriptor = os.open(name, DIRECTORY_FLAGS, dir_fd=parent)
        except OSError as error:
            raise HealthLogPathError from error
    except OSError as error:
        raise HealthLogPathError from error
    try:
        os.fchmod(descriptor, 0o700)
    except OSError as error:
        os.close(descriptor)
        raise HealthLogPathError from error
    return descriptor


def render_launch_agent(
    script: Path, vault: Path, working_directory: Path, uv: Path, home: str
) -> str:
    log_dir = vault / ".obsidian-ingest" / "logs"
    values = {
        "home": escape(home),
        "uv": escape(str(uv)),
        "script": escape(str(script)),
        "vault": escape(str(vault)),
        "working_directory": escape(str(working_directory)),
        "code_home": escape(f"{home}/.codex"),
        "out": escape(str(log_dir / "watcher.out.log")),
        "err": escape(str(log_dir / "watcher.err.log")),
    }
    return f"""<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\"><dict>
<key>Label</key><string>{LABEL}</string>
<key>ProgramArguments</key><array><string>{values["uv"]}</string><string>run</string><string>--script</string><string>{values["script"]}</string><string>daily</string><string>--vault</string><string>{values["vault"]}</string></array>
<key>WorkingDirectory</key><string>{values["working_directory"]}</string>
<key>EnvironmentVariables</key><dict><key>HOME</key><string>{values["home"]}</string><key>CODEX_HOME</key><string>{values["code_home"]}</string><key>PATH</key><string>{values["home"]}/.local/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
<key>ProcessType</key><string>Background</string>
    <key>StartCalendarInterval</key><dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>0</integer></dict>
<key>StandardOutPath</key><string>{values["out"]}</string>
<key>StandardErrorPath</key><string>{values["err"]}</string>
</dict></plist>"""


def render_watch_launch_agent(
    script: Path, vault: Path, working_directory: Path, uv: Path, home: str
) -> str:
    log_dir = vault / ".obsidian-ingest" / "logs"
    inbox = vault / "수신함" / "직접 추가"
    values = {
        "home": escape(home),
        "uv": escape(str(uv)),
        "script": escape(str(script)),
        "vault": escape(str(vault)),
        "working_directory": escape(str(working_directory)),
        "code_home": escape(f"{home}/.codex"),
        "inbox": escape(str(inbox)),
        "out": escape(str(log_dir / "event-watcher.out.log")),
        "err": escape(str(log_dir / "event-watcher.err.log")),
    }
    return f"""<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\"><dict>
<key>Label</key><string>{WATCH_LABEL}</string>
<key>ProgramArguments</key><array><string>{values["uv"]}</string><string>run</string><string>--script</string><string>{values["script"]}</string><string>watch</string><string>--vault</string><string>{values["vault"]}</string></array>
<key>WorkingDirectory</key><string>{values["working_directory"]}</string>
<key>EnvironmentVariables</key><dict><key>HOME</key><string>{values["home"]}</string><key>CODEX_HOME</key><string>{values["code_home"]}</string><key>PATH</key><string>{values["home"]}/.local/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
<key>ProcessType</key><string>Background</string>
<key>ThrottleInterval</key><integer>10</integer>
<key>WatchPaths</key><array><string>{values["inbox"]}</string></array>
<key>StandardOutPath</key><string>{values["out"]}</string>
<key>StandardErrorPath</key><string>{values["err"]}</string>
</dict></plist>"""


def render_health_launch_agent(
    script: Path, vault: Path, working_directory: Path, uv: Path, home: str
) -> str:
    """Render the separate monthly read-only knowledge health job."""
    log_dir = vault / ".obsidian-ingest" / "logs"
    values = {
        "home": escape(home),
        "uv": escape(str(uv)),
        "script": escape(str(script)),
        "vault": escape(str(vault)),
        "working_directory": escape(str(working_directory)),
        "out": escape(str(log_dir / "knowledge-health.out.log")),
        "err": escape(str(log_dir / "knowledge-health.err.log")),
    }
    return f"""<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\"><dict>
<key>Label</key><string>{HEALTH_LABEL}</string>
<key>ProgramArguments</key><array><string>{values["uv"]}</string><string>run</string><string>--script</string><string>{values["script"]}</string><string>knowledge-check</string><string>--vault</string><string>{values["vault"]}</string></array>
<key>WorkingDirectory</key><string>{values["working_directory"]}</string>
<key>EnvironmentVariables</key><dict><key>HOME</key><string>{values["home"]}</string><key>PATH</key><string>{values["home"]}/.local/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
<key>ProcessType</key><string>Background</string>
<key>StartCalendarInterval</key><dict><key>Day</key><integer>1</integer><key>Hour</key><integer>21</integer><key>Minute</key><integer>15</integer></dict>
<key>StandardOutPath</key><string>{values["out"]}</string>
<key>StandardErrorPath</key><string>{values["err"]}</string>
</dict></plist>"""
