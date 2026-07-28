from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path


def inbox_fingerprint(inbox: Path) -> tuple[tuple[str, int, int], ...]:
    """Return the observable top-level inbox state without reading file contents."""
    try:
        sources = tuple(sorted(inbox.iterdir(), key=lambda item: item.name))
    except OSError:
        return ()
    fingerprint: list[tuple[str, int, int]] = []
    for source in sources:
        try:
            metadata = source.stat(follow_symlinks=False)
        except OSError:
            continue
        if source.is_file() and not source.is_symlink() and not source.name.startswith("."):
            fingerprint.append((source.name, metadata.st_size, metadata.st_mtime_ns))
    return tuple(fingerprint)


def wait_for_quiet(
    inbox: Path,
    quiet_seconds: int = 90,
    poll_seconds: int = 2,
    monotonic: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Block until the inbox has not changed for the configured debounce period."""
    previous = inbox_fingerprint(inbox)
    quiet_since = monotonic()
    while monotonic() - quiet_since < quiet_seconds:
        sleep(float(poll_seconds))
        current = inbox_fingerprint(inbox)
        if current != previous:
            previous = current
            quiet_since = monotonic()
