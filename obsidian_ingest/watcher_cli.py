from __future__ import annotations

import json
from collections.abc import Callable

from .models import IngestConfig
from .pipeline import has_inbox_sources
from .watcher import wait_for_quiet


def print_no_changes() -> None:
    print(json.dumps({"status": "no_changes", "outcomes": [], "model_calls": 0}, ensure_ascii=False))


def run_watch(config: IngestConfig, debounce_seconds: int, process: Callable[[], int]) -> int:
    wait_for_quiet(config.inbox, debounce_seconds)
    if not has_inbox_sources(config):
        print_no_changes()
        return 0
    return process()
