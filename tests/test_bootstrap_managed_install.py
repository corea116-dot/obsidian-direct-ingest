from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from scripts.bootstrap import BootstrapPaths, install_public_workspace
from scripts.managed_install import MANAGED_MANIFEST_NAME, ManagedInstallError


def _copied_project(tmp_path: Path) -> Path:
    project = Path(__file__).parents[1]
    copied = tmp_path / "project"
    shutil.copytree(project / "starter-vault", copied / "starter-vault")
    shutil.copytree(
        project / "skills" / "obsidian-knowledge",
        copied / "skills" / "obsidian-knowledge",
    )
    return copied


def test_bootstrap_default_reports_source_drift_without_overwriting(tmp_path: Path) -> None:
    # Given
    project = _copied_project(tmp_path)
    paths = BootstrapPaths(
        project,
        tmp_path / "vault",
        tmp_path / "codex-home",
        tmp_path / "config.toml",
    )
    install_public_workspace(paths)
    installed = paths.codex_home / "skills" / "obsidian-knowledge" / "SKILL.md"
    before = installed.read_bytes()
    (project / "skills" / "obsidian-knowledge" / "SKILL.md").write_bytes(
        before + b"\nsource drift\n"
    )

    # When
    report = install_public_workspace(paths)

    # Then
    assert installed.read_bytes() == before
    assert installed in report.source_drift
    assert report.updated == ()


def test_bootstrap_explicit_update_replaces_only_unmodified_managed_file(
    tmp_path: Path,
) -> None:
    # Given
    project = _copied_project(tmp_path)
    paths = BootstrapPaths(
        project,
        tmp_path / "vault",
        tmp_path / "codex-home",
        tmp_path / "config.toml",
    )
    install_public_workspace(paths)
    installed = paths.codex_home / "skills" / "obsidian-knowledge" / "SKILL.md"
    changed = installed.read_bytes() + b"\nmanaged update\n"
    (project / "skills" / "obsidian-knowledge" / "SKILL.md").write_bytes(changed)

    # When
    report = install_public_workspace(paths, update_skill=True)

    # Then
    assert installed.read_bytes() == changed
    assert report.updated == (installed,)
    manifest = json.loads(
        (installed.parent / MANAGED_MANIFEST_NAME).read_text(encoding="utf-8")
    )
    assert manifest["files"]["SKILL.md"] == hashlib.sha256(changed).hexdigest()


def test_bootstrap_explicit_update_preserves_user_modified_managed_file(
    tmp_path: Path,
) -> None:
    # Given
    project = _copied_project(tmp_path)
    paths = BootstrapPaths(
        project,
        tmp_path / "vault",
        tmp_path / "codex-home",
        tmp_path / "config.toml",
    )
    install_public_workspace(paths)
    installed = paths.codex_home / "skills" / "obsidian-knowledge" / "SKILL.md"
    installed.write_bytes(b"user-owned bytes\n")
    (project / "skills" / "obsidian-knowledge" / "SKILL.md").write_bytes(
        b"upstream bytes\n"
    )

    # When
    report = install_public_workspace(paths, update_skill=True)

    # Then
    assert installed.read_bytes() == b"user-owned bytes\n"
    assert report.user_modified == (installed,)
    assert report.updated == ()


def test_bootstrap_explicit_update_preserves_legacy_install(tmp_path: Path) -> None:
    # Given
    project = _copied_project(tmp_path)
    paths = BootstrapPaths(
        project,
        tmp_path / "vault",
        tmp_path / "codex-home",
        tmp_path / "config.toml",
    )
    installed = paths.codex_home / "skills" / "obsidian-knowledge"
    installed.mkdir(parents=True)
    legacy = installed / "SKILL.md"
    legacy.write_bytes(b"legacy bytes\n")

    # When
    report = install_public_workspace(paths, update_skill=True)

    # Then
    assert legacy.read_bytes() == b"legacy bytes\n"
    assert report.legacy_skill == (installed,)
    assert report.updated == ()


def test_bootstrap_explicit_update_rejects_malformed_manifest(tmp_path: Path) -> None:
    # Given
    project = _copied_project(tmp_path)
    paths = BootstrapPaths(
        project,
        tmp_path / "vault",
        tmp_path / "codex-home",
        tmp_path / "config.toml",
    )
    install_public_workspace(paths)
    manifest = (
        paths.codex_home
        / "skills"
        / "obsidian-knowledge"
        / MANAGED_MANIFEST_NAME
    )
    manifest.write_text('{"version": 99, "files": []}', encoding="utf-8")

    # When / Then
    with pytest.raises(ManagedInstallError):
        install_public_workspace(paths, update_skill=True)


def test_bootstrap_explicit_update_rejects_symlinked_managed_file(
    tmp_path: Path,
) -> None:
    # Given
    project = _copied_project(tmp_path)
    paths = BootstrapPaths(
        project,
        tmp_path / "vault",
        tmp_path / "codex-home",
        tmp_path / "config.toml",
    )
    install_public_workspace(paths)
    installed = paths.codex_home / "skills" / "obsidian-knowledge" / "SKILL.md"
    outside = tmp_path / "outside.md"
    outside.write_bytes(b"outside\n")
    installed.unlink()
    installed.symlink_to(outside)

    # When / Then
    with pytest.raises(ManagedInstallError):
        install_public_workspace(paths, update_skill=True)
