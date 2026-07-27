#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///

# ─── How to run ───
# 1. Install the project with scripts/bootstrap.py.
# 2. Run: uv run --script scripts/read_config.py
# 3. Optionally set OBSIDIAN_INGEST_CONFIG to another TOML file.
# ──────────────────

from __future__ import annotations

import argparse
import json
import os
import tomllib
from pathlib import Path


def _default_config() -> Path:
    override = os.environ.get("OBSIDIAN_INGEST_CONFIG")
    if override:
        return Path(override).expanduser()
    configured = os.environ.get("XDG_CONFIG_HOME")
    root = Path(configured).expanduser() if configured else Path.home() / ".config"
    return root / "obsidian-direct-ingest" / "config.toml"


def resolve_config(path: Path) -> dict[str, str]:
    with path.open("rb") as config_file:
        values = tomllib.load(config_file)
    vault_value = values.get("vault")
    repository_value = values.get("repository")
    if not isinstance(vault_value, str) or not isinstance(repository_value, str):
        raise ValueError("config.toml에는 vault와 repository 문자열이 필요합니다.")
    vault = Path(vault_value).expanduser().resolve()
    repository = Path(repository_value).expanduser().resolve()
    ingest = repository / "ingest.py"
    validator = repository / "scripts" / "validate_knowledge_note.py"
    if not vault.is_dir():
        raise FileNotFoundError(f"볼트를 찾을 수 없습니다: {vault}")
    if not ingest.is_file() or not validator.is_file():
        raise FileNotFoundError(f"공개 프로젝트 파일을 찾을 수 없습니다: {repository}")
    return {
        "config": str(path.resolve()),
        "vault": str(vault),
        "repository": str(repository),
        "ingest": str(ingest),
        "validator": str(validator),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=_default_config())
    arguments = parser.parse_args()
    try:
        payload = resolve_config(arguments.config)
    except (OSError, ValueError) as error:
        print(json.dumps({"status": "error", "message": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps({"status": "ok", **payload}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
