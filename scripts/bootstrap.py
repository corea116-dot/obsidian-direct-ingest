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

if __package__:
    from .managed_install import ManagedInstallError, install_skill
else:
    from managed_install import ManagedInstallError, install_skill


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
    updated: tuple[Path, ...] = ()
    user_modified: tuple[Path, ...] = ()
    source_drift: tuple[Path, ...] = ()
    legacy_skill: tuple[Path, ...] = ()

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


def install_public_workspace(
    paths: BootstrapPaths,
    *,
    update_skill: bool = False,
) -> BootstrapReport:
    repository = paths.repository.resolve()
    starter = repository / "starter-vault"
    skill = repository / "skills" / "obsidian-knowledge"
    if not (starter.is_dir() and skill.is_dir()):
        raise FileNotFoundError("starter-vault 또는 공개 스킬을 찾을 수 없습니다.")

    created, preserved = _copy_missing_tree(starter, paths.vault.resolve())
    skill_report = install_skill(
        skill,
        paths.codex_home.resolve() / "skills" / "obsidian-knowledge",
        update=update_skill,
    )
    created.extend(skill_report.created)
    preserved.extend(skill_report.preserved)
    added, kept = _install_config(paths)
    created.extend(added)
    preserved.extend(kept)
    return BootstrapReport(
        tuple(created),
        tuple(preserved),
        skill_report.updated,
        skill_report.user_modified,
        skill_report.source_drift,
        skill_report.legacy_skill,
    )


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
    parser.add_argument("--update-skill", action="store_true")
    return parser


def _print_error(
    code: str,
    error: ManagedInstallError | FileNotFoundError,
) -> int:
    print(
        json.dumps(
            {"status": "error", "code": code, "message": str(error)},
            ensure_ascii=False,
        )
    )
    return 1


def main() -> int:
    arguments = _parser().parse_args()
    repository = Path(__file__).resolve().parents[1]
    try:
        report = install_public_workspace(
            BootstrapPaths(
                repository,
                arguments.vault,
                arguments.codex_home,
                arguments.config,
            ),
            update_skill=arguments.update_skill,
        )
    except ManagedInstallError as error:
        return _print_error(error.code, error)
    except FileNotFoundError as error:
        return _print_error("bootstrap.source-missing", error)
    print(
        json.dumps(
            {
                "status": "ok",
                "created": [str(path) for path in report.created],
                "preserved": [str(path) for path in report.preserved],
                "updated": [str(path) for path in report.updated],
                "user_modified": [str(path) for path in report.user_modified],
                "source_drift": [str(path) for path in report.source_drift],
                "legacy_skill": [str(path) for path in report.legacy_skill],
                "next": "Codex를 다시 시작한 뒤 $obsidian-knowledge를 사용하세요.",
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
