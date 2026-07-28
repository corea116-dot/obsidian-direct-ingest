from __future__ import annotations

from pathlib import Path

from .indexing import EXCLUDED_FOLDERS
from .models import IngestConfig


def scoped_capture_note(config: IngestConfig, path: Path) -> tuple[Path, str | None]:
    if not path.is_absolute():
        return path, "postflight.path-not-absolute"
    try:
        vault = config.vault.resolve(strict=True)
        resolved = path.resolve(strict=True)
        relative = resolved.relative_to(vault)
    except FileNotFoundError:
        return path, "postflight.note-missing"
    except (OSError, ValueError):
        return path, "postflight.path-outside-vault"
    if path.is_symlink():
        return resolved, "postflight.path-symlink"
    if resolved.suffix.lower() != ".md" or any(
        part in EXCLUDED_FOLDERS for part in relative.parts
    ):
        return resolved, "postflight.path-excluded"
    if not resolved.is_file():
        return resolved, "postflight.note-missing"
    return resolved, None
