#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///

# ─── How to run ───
# 1. Install uv: https://docs.astral.sh/uv/getting-started/installation/
# 2. Run:
#      uv run --script scripts/validate_knowledge_note.py /absolute/path/to/note.md
# ──────────────────

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    from obsidian_ingest.note_validation import validate_text

    parser = argparse.ArgumentParser()
    parser.add_argument("--vault", type=Path)
    parser.add_argument("path", type=Path)
    arguments = parser.parse_args()
    path = arguments.path.expanduser()
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        print(f"ERROR {path}: {error}", file=sys.stderr)
        return 2
    report = validate_text(path, text, arguments.vault)
    if report.is_valid:
        print(f"PASS {path}")
        return 0
    print(f"FAIL {path}", file=sys.stderr)
    for issue in report.issues:
        print(f"- {issue.code}: {issue.message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
