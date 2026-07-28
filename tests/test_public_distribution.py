from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from ingest import DEFAULT_CODEX, DEFAULT_UV, VALIDATOR
from scripts.bootstrap import (
    BootstrapPaths,
    install_public_workspace,
)
from scripts.managed_install import MANAGED_MANIFEST_NAME


def test_runtime_defaults_are_portable_and_validator_is_project_owned() -> None:
    project = Path(__file__).parents[1]

    assert Path("codex") == DEFAULT_CODEX
    assert Path("uv") == DEFAULT_UV
    assert project / "scripts" / "validate_knowledge_note.py" == VALIDATOR


def test_bootstrap_installs_skill_starter_vault_and_private_config(tmp_path: Path) -> None:
    # Given
    project = Path(__file__).parents[1]
    vault = tmp_path / "vault"
    codex_home = tmp_path / "codex-home"
    config = tmp_path / "config" / "config.toml"

    # When
    report = install_public_workspace(
        BootstrapPaths(project, vault, codex_home, config)
    )

    # Then
    assert report.created_count > 0
    assert (vault / "지식 허브.md").is_file()
    assert (vault / "지식 시스템" / "AI의 지식 검색 및 활용 규칙.md").is_file()
    assert (vault / "지식 시스템" / "자료 등록 절차.md").is_file()
    assert (vault / "템플릿" / "AI 콘텐츠 노트 템플릿.md").is_file()
    assert (vault / "수신함" / "직접 추가" / ".gitkeep").is_file()
    installed_skill = codex_home / "skills" / "obsidian-knowledge"
    assert (installed_skill / "SKILL.md").is_file()
    assert (installed_skill / "scripts" / "read_config.py").is_file()
    manifest = json.loads(
        (installed_skill / MANAGED_MANIFEST_NAME).read_text(encoding="utf-8")
    )
    assert manifest["version"] == 1
    assert manifest["files"]["SKILL.md"] == hashlib.sha256(
        (installed_skill / "SKILL.md").read_bytes()
    ).hexdigest()
    config_text = config.read_text(encoding="utf-8")
    assert f'vault = "{vault.resolve()}"' in config_text
    assert f'repository = "{project.resolve()}"' in config_text


def test_bootstrap_preserves_existing_vault_files_and_matching_install(tmp_path: Path) -> None:
    # Given
    project = Path(__file__).parents[1]
    vault = tmp_path / "vault"
    codex_home = tmp_path / "codex-home"
    config = tmp_path / "config" / "config.toml"
    paths = BootstrapPaths(project, vault, codex_home, config)
    install_public_workspace(paths)
    root_hub = vault / "지식 허브.md"
    root_hub.write_text("# 내 허브\n", encoding="utf-8")

    # When
    report = install_public_workspace(paths)

    # Then
    assert root_hub.read_text(encoding="utf-8") == "# 내 허브\n"
    assert report.preserved_count > 0


@pytest.mark.parametrize(
    ("config_text", "expected_code"),
    [
        (None, "config.missing"),
        ('vault = 42\nrepository = "repo"\n', "config.invalid"),
        ('vault = "."\nrepository = "missing-repository"\n', "repository.invalid"),
    ],
)
def test_read_config_fails_closed_with_machine_readable_code(
    tmp_path: Path,
    config_text: str | None,
    expected_code: str,
) -> None:
    # Given
    project = Path(__file__).parents[1]
    config = tmp_path / "config.toml"
    if config_text is not None:
        config.write_text(config_text, encoding="utf-8")

    # When
    result = subprocess.run(
        [
            sys.executable,
            str(
                project
                / "skills"
                / "obsidian-knowledge"
                / "scripts"
                / "read_config.py"
            ),
            "--config",
            str(config),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    # Then
    payload = json.loads(result.stdout)
    assert result.returncode == 1
    assert payload["status"] == "error"
    assert payload["code"] == expected_code



def test_public_tree_contains_no_personal_home_paths() -> None:
    project = Path(__file__).parents[1]
    forbidden = ("/" + "Users" + "/", "com" + ".b.", "창이" + "월드")
    scanned = (
        project / "README.md",
        project / "ingest.py",
        *(project / "obsidian_ingest").glob("*.py"),
        *(project / "scripts").glob("*.py"),
        *(project / "skills" / "obsidian-knowledge").rglob("*"),
        *(project / "starter-vault").rglob("*"),
        *(project / "tests").glob("*.py"),
    )

    leaks: list[str] = []
    for path in scanned:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if any(pattern in text for pattern in forbidden):
            leaks.append(str(path.relative_to(project)))

    assert leaks == []
