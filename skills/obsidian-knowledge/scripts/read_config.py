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
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ConfigResolutionError(Exception):
    code: str
    detail: str

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


def config_path() -> Path:
    override = os.environ.get("OBSIDIAN_INGEST_CONFIG")
    if override:
        return Path(override).expanduser()
    configured = os.environ.get("XDG_CONFIG_HOME")
    root = Path(configured).expanduser() if configured else Path.home() / ".config"
    return root / "obsidian-direct-ingest" / "config.toml"


def resolve_config(path: Path) -> dict[str, str]:
    try:
        with path.open("rb") as config_file:
            values = tomllib.load(config_file)
    except FileNotFoundError as error:
        raise ConfigResolutionError("config.missing", str(path)) from error
    except PermissionError as error:
        raise ConfigResolutionError("config.unreadable", str(path)) from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigResolutionError("config.invalid", str(error)) from error
    vault_value = values.get("vault")
    repository_value = values.get("repository")
    if not isinstance(vault_value, str) or not isinstance(repository_value, str):
        raise ConfigResolutionError(
            "config.invalid", "vault and repository must be strings"
        )
    vault = Path(vault_value).expanduser().resolve()
    repository = Path(repository_value).expanduser().resolve()
    ingest = repository / "ingest.py"
    validator = repository / "scripts" / "validate_knowledge_note.py"
    if not vault.is_dir():
        raise ConfigResolutionError("vault.invalid", str(vault))
    if not ingest.is_file() or not validator.is_file():
        raise ConfigResolutionError("repository.invalid", str(repository))
    return {
        "config": str(path.resolve()),
        "vault": str(vault),
        "repository": str(repository),
        "ingest": str(ingest),
        "validator": str(validator),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=config_path())
    arguments = parser.parse_args()
    try:
        payload = resolve_config(arguments.config)
    except ConfigResolutionError as error:
        print(
            json.dumps(
                {"status": "error", "code": error.code, "message": error.detail},
                ensure_ascii=False,
            )
        )
        return 1
    print(json.dumps({"status": "ok", **payload}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
