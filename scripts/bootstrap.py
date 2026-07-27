#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.13"
# dependencies = []
# ///

# ─── How to run ───
# 1. Install uv: https://docs.astral.sh/uv/getting-started/installation/
# 2. From this repository, run:
#      uv run --script scripts/bootstrap.py --vault "/absolute/path/to/vault"
# 3. Restart Codex after the skill is installed.
# ──────────────────

from __future__ import annotations

import argparse
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class BootstrapPaths:
    repository: Path
    vault: Path
    codex_home: Path
    config: Path


@dataclass(frozen=True, slots=True)
class BootstrapReport:
    created: tuple[Path, ...]
    preserved: tuple[Path, ...]

    @property
    def created_count(self) -> int:
        return len(self.created)

    @property
    def preserved_count(self) -> int:
        return len(self.preserved)


def _copy_missing_tree(source: Path, destination: Path) -> tuple[list[Path], list[Path]]:
    created: list[Path] = []
    preserved: list[Path] = []
    for source_file in sorted(path for path in source.rglob("*") if path.is_file()):
        relative = source_file.relative_to(source)
        destination_file = destination / relative
        if destination_file.exists():
            preserved.append(destination_file)
            continue
        destination_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_file, destination_file)
        created.append(destination_file)
    return created, preserved


def _install_skill(source: Path, destination: Path) -> tuple[list[Path], list[Path]]:
    if destination.exists():
        return [], [destination]
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination)
    return [destination], []


def _toml_string(value: Path) -> str:
    return json.dumps(str(value.resolve()), ensure_ascii=False)


def _install_config(paths: BootstrapPaths) -> tuple[list[Path], list[Path]]:
    if paths.config.exists():
        return [], [paths.config]
    paths.config.parent.mkdir(parents=True, exist_ok=True)
    content = (
        f"vault = {_toml_string(paths.vault)}\n"
        f"repository = {_toml_string(paths.repository)}\n"
    )
    with paths.config.open("x", encoding="utf-8") as config_file:
        _ = config_file.write(content)
    return [paths.config], []


def install_public_workspace(paths: BootstrapPaths) -> BootstrapReport:
    repository = paths.repository.resolve()
    starter = repository / "starter-vault"
    skill = repository / "skills" / "obsidian-knowledge"
    if not (starter.is_dir() and skill.is_dir()):
        raise FileNotFoundError("starter-vault 또는 공개 스킬을 찾을 수 없습니다.")

    created, preserved = _copy_missing_tree(starter, paths.vault.resolve())
    added, kept = _install_skill(
        skill, paths.codex_home.resolve() / "skills" / "obsidian-knowledge"
    )
    created.extend(added)
    preserved.extend(kept)
    added, kept = _install_config(paths)
    created.extend(added)
    preserved.extend(kept)
    return BootstrapReport(tuple(created), tuple(preserved))


def _default_config() -> Path:
    configured = os.environ.get("XDG_CONFIG_HOME")
    root = Path(configured).expanduser() if configured else Path.home() / ".config"
    return root / "obsidian-direct-ingest" / "config.toml"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Obsidian 스타터 볼트와 Codex 지식 스킬을 안전하게 설치합니다."
    )
    parser.add_argument("--vault", type=Path, required=True)
    parser.add_argument(
        "--codex-home",
        type=Path,
        default=Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))),
    )
    parser.add_argument("--config", type=Path, default=_default_config())
    return parser


def main() -> int:
    arguments = _parser().parse_args()
    repository = Path(__file__).resolve().parents[1]
    report = install_public_workspace(
        BootstrapPaths(repository, arguments.vault, arguments.codex_home, arguments.config)
    )
    print(
        json.dumps(
            {
                "status": "ok",
                "created": [str(path) for path in report.created],
                "preserved": [str(path) for path in report.preserved],
                "next": "Codex를 다시 시작한 뒤 $obsidian-knowledge를 사용하세요.",
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
