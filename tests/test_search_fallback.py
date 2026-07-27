from __future__ import annotations

import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

import obsidian_ingest.search_fallback as fallback
from obsidian_ingest.search import search_notes
from tests.test_search_index import _config


def test_general_fallback_streams_and_terminates_after_candidate_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    original_popen = subprocess.Popen
    processes: list[subprocess.Popen[bytes]] = []
    reads: list[Path] = []
    marker = tmp_path / "producer-completed"
    producer = (
        "from pathlib import Path\n"
        "for i in range(500_000):\n"
        " print(f'/virtual/{i}.md', flush=True)\n"
        f"Path({str(marker)!r}).write_text('completed')\n"
    )

    def fake_popen(*_args, **_kwargs):
        process = original_popen(
            [sys.executable, "-c", producer],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        processes.append(process)
        return process

    def fake_read(self: Path, *args, **kwargs) -> str:
        reads.append(self)
        return f"# {self.stem}\n"

    def forbidden_run(*_args, **_kwargs):
        raise AssertionError("fallback must stream instead of capture_output")

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(subprocess, "run", forbidden_run)
    monkeypatch.setattr(Path, "read_text", fake_read)

    result = search_notes(config, "missing index", datetime(2026, 7, 26, tzinfo=UTC))

    assert result.candidate_count == 20
    assert len(reads) == 20
    assert processes[0].poll() is not None
    assert not marker.exists()


def test_general_fallback_times_out_and_reaps_silent_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    original_popen = subprocess.Popen
    processes: list[subprocess.Popen[bytes]] = []

    def fake_popen(*_args, **_kwargs):
        process = original_popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    monkeypatch.setattr(fallback, "FALLBACK_TIMEOUT_SECONDS", 0.02)

    started = time.monotonic()
    result = search_notes(config, "missing index", datetime(2026, 7, 26, tzinfo=UTC))
    elapsed = time.monotonic() - started

    assert result.candidate_count == 0
    assert result.fallback_used is True
    assert elapsed < 1
    assert processes[0].poll() is not None
