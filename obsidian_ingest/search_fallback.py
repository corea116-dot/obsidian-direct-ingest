from __future__ import annotations

import os
import re
import selectors
import stat
import subprocess
import time
from pathlib import Path
from typing import Final

from .index_models import SearchResult
from .models import IngestConfig
from .search_ranking import CARD_CHAR_LIMIT, MAX_CANDIDATES, RankedNote, cards

FALLBACK_TIMEOUT_SECONDS: Final = 2.0
PROCESS_STOP_TIMEOUT_SECONDS: Final = 0.2
MAX_PATH_BYTES: Final = 4_096
MAX_NOTE_BYTES: Final = 64 * 1_024
DIRECTORY_FLAGS: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS: Final = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
TITLE_PATTERN: Final = re.compile(r"^# (.+)$", flags=re.MULTILINE)


def fallback_search(config: IngestConfig, query: str, reason: str) -> SearchResult:
    command = (
        "rg",
        "--files-with-matches",
        "--max-count",
        "1",
        "--glob",
        "*.md",
        "--",
        query,
        str(config.vault),
    )
    rows = _fallback_rows(config.vault, command)
    result_cards = cards(rows, query)
    return SearchResult(
        result_cards,
        len(rows),
        sum(card.chars_used for card in result_cards),
        CARD_CHAR_LIMIT,
        None,
        True,
        True,
        reason,
    )


def _fallback_rows(vault: Path, command: tuple[str, ...]) -> tuple[RankedNote, ...]:
    paths = _stream_paths(command)
    rows: list[RankedNote] = []
    try:
        vault_descriptor = os.open(vault, DIRECTORY_FLAGS)
    except OSError:
        return ()
    try:
        vault_absolute = Path(os.path.abspath(vault))
        for path in paths:
            relative = _relative_path(vault_absolute, path)
            if relative is None:
                continue
            text = _read_note(vault_descriptor, relative)
            if text is None:
                continue
            title_match = TITLE_PATTERN.search(text)
            title = title_match.group(1).strip() if title_match else relative.stem
            rows.append(
                RankedNote(
                    len(rows) + 1,
                    title,
                    relative.as_posix(),
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                )
            )
    finally:
        os.close(vault_descriptor)
    return tuple(rows)


def _relative_path(vault: Path, emitted: Path) -> Path | None:
    if emitted.is_absolute():
        try:
            relative = Path(os.path.abspath(emitted)).relative_to(vault)
        except ValueError:
            return None
    else:
        relative = emitted
    if relative.suffix.casefold() != ".md" or any(part in {"", ".", ".."} for part in relative.parts):
        return None
    return relative


def _read_note(vault_descriptor: int, relative: Path) -> str | None:
    parent = os.dup(vault_descriptor)
    note_descriptor: int | None = None
    try:
        for component in relative.parts[:-1]:
            child = os.open(component, DIRECTORY_FLAGS, dir_fd=parent)
            os.close(parent)
            parent = child
        note_descriptor = os.open(relative.name, FILE_FLAGS, dir_fd=parent)
        if not stat.S_ISREG(os.fstat(note_descriptor).st_mode):
            return None
        return os.read(note_descriptor, MAX_NOTE_BYTES).decode("utf-8")
    except (OSError, UnicodeError):
        return None
    finally:
        if note_descriptor is not None:
            os.close(note_descriptor)
        os.close(parent)


def _stream_paths(command: tuple[str, ...]) -> tuple[Path, ...]:
    try:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        return ()
    assert process.stdout is not None
    output = process.stdout
    selector = selectors.DefaultSelector()
    selector.register(output, selectors.EVENT_READ)
    deadline = time.monotonic() + FALLBACK_TIMEOUT_SECONDS
    paths: list[Path] = []
    line = bytearray()
    try:
        while len(paths) < MAX_CANDIDATES:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not selector.select(remaining):
                break
            value = os.read(output.fileno(), 1)
            if not value:
                if line:
                    paths.append(Path(os.fsdecode(bytes(line))))
                break
            if value == b"\n":
                paths.append(Path(os.fsdecode(bytes(line))))
                line.clear()
            elif len(line) < MAX_PATH_BYTES:
                line.extend(value)
            else:
                break
    finally:
        selector.close()
        output.close()
        _stop_process(process)
    return tuple(paths)


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=PROCESS_STOP_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=PROCESS_STOP_TIMEOUT_SECONDS)
