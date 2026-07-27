from __future__ import annotations

import os
import re
import selectors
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
    rows = _fallback_rows(command)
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


def _fallback_rows(command: tuple[str, ...]) -> tuple[RankedNote, ...]:
    paths = _stream_paths(command)
    rows: list[RankedNote] = []
    for position, path in enumerate(paths, start=1):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        title_match = TITLE_PATTERN.search(text)
        title = title_match.group(1).strip() if title_match else path.stem
        rows.append(
            RankedNote(position, title, str(path), "", "", "", "", "", "", "", "", "", "")
        )
    return tuple(rows)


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
