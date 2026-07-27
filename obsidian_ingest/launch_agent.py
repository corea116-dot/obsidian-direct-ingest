from __future__ import annotations

from html import escape
from pathlib import Path

LABEL = "io.github.obsidian-direct-ingest"
HEALTH_LABEL = f"{LABEL}.health"


class HealthLogPathError(Exception):
    def __str__(self) -> str:
        return "health log directory is unsafe"


def prepare_health_log_directory(vault: Path) -> None:
    vault.mkdir(parents=True, exist_ok=True)
    state = vault / ".obsidian-ingest"
    logs = state / "logs"
    if state.is_symlink() or logs.is_symlink():
        raise HealthLogPathError
    state.mkdir(exist_ok=True)
    if state.is_symlink() or not state.resolve().is_relative_to(vault.resolve()):
        raise HealthLogPathError
    logs.mkdir(exist_ok=True)
    if logs.is_symlink() or not logs.resolve().is_relative_to(state.resolve()):
        raise HealthLogPathError


def render_launch_agent(
    script: Path, vault: Path, working_directory: Path, uv: Path, home: str
) -> str:
    """Render an independent periodic scanner plist with no Safari automation overlap."""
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
<key>StartCalendarInterval</key><dict><key>Hour</key><integer>21</integer><key>Minute</key><integer>0</integer></dict>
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
