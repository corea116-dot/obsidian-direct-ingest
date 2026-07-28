from __future__ import annotations

import os
from pathlib import Path

import pytest
from pytest import CaptureFixture

from ingest import main


def test_render_plist_resolves_the_default_uv_from_path(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved_uv = tmp_path / "bin" / "uv"
    monkeypatch.setattr("ingest.shutil.which", lambda _: str(resolved_uv))

    exit_code = main(
        [
            "render-plist",
            "--vault",
            str(tmp_path / "vault"),
            "--home",
            str(tmp_path / "home"),
        ]
    )

    plist = capsys.readouterr().out
    assert exit_code == 0
    assert f"<string>{resolved_uv}</string>" in plist


def test_render_health_plist_resolves_uv_without_changing_daily_command(
    tmp_path: Path,
    capsys: CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    resolved_uv = tmp_path / "bin" / "uv"
    monkeypatch.setattr("ingest.shutil.which", lambda _: str(resolved_uv))

    health_exit = main(
        [
            "render-health-plist",
            "--vault",
            str(tmp_path / "vault"),
            "--home",
            str(tmp_path / "home"),
        ]
    )
    health_plist = capsys.readouterr().out
    daily_exit = main(
        [
            "render-plist",
            "--vault",
            str(tmp_path / "vault"),
            "--home",
            str(tmp_path / "home"),
        ]
    )
    daily_plist = capsys.readouterr().out

    assert health_exit == daily_exit == 0
    assert f"<string>{resolved_uv}</string>" in health_plist
    assert "<string>knowledge-check</string>" in health_plist
    assert "<string>daily</string>" in daily_plist
    assert "knowledge-check" not in daily_plist


def test_render_health_plist_prepares_only_safe_log_directory(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    vault = tmp_path / "fresh-vault"

    exit_code = main(
        ["render-health-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"]
    )

    assert exit_code == 0
    assert (vault / ".obsidian-ingest" / "logs").is_dir()
    assert list(vault.rglob("*.md")) == []
    assert not (vault / ".obsidian-ingest" / "state.sqlite3").exists()
    _ = capsys.readouterr()


def test_render_health_plist_rejects_state_directory_symlink(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    external = tmp_path / "external"
    external.mkdir()
    vault.mkdir()
    (vault / ".obsidian-ingest").symlink_to(external, target_is_directory=True)

    with pytest.raises(SystemExit):
        main(["render-health-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"])

    assert not (external / "logs").exists()


@pytest.mark.parametrize("file_kind", ["state", "logs"])
def test_render_health_plist_rejects_regular_file_log_components(
    tmp_path: Path, file_kind: str
) -> None:
    # Given
    vault = tmp_path / "vault"
    vault.mkdir()
    state = vault / ".obsidian-ingest"
    if file_kind == "state":
        state.write_text("not a directory", encoding="utf-8")
    else:
        state.mkdir()
        (state / "logs").write_text("not a directory", encoding="utf-8")

    # When / Then
    with pytest.raises(SystemExit, match="health log directory is unsafe"):
        main(["render-health-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"])


def test_render_health_plist_rejects_state_symlink_swap_without_external_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Given
    vault = tmp_path / "vault"
    external = tmp_path / "external"
    external.mkdir()
    original_open = os.open
    swapped = False

    def swap_before_open(path, flags, mode=0o777, *, dir_fd=None):
        nonlocal swapped
        state = vault / ".obsidian-ingest"
        if path == ".obsidian-ingest" and dir_fd is not None and state.is_dir() and not swapped:
            state.rename(vault / ".state-held")
            state.symlink_to(external, target_is_directory=True)
            swapped = True
        return original_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", swap_before_open)

    # When / Then
    with pytest.raises(SystemExit, match="health log directory is unsafe"):
        main(["render-health-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"])
    assert not (external / "logs").exists()


def test_daily_plist_renderer_keeps_the_vault_untouched(
    tmp_path: Path, capsys: CaptureFixture[str]
) -> None:
    vault = tmp_path / "daily-vault"

    exit_code = main(["render-plist", "--vault", str(vault), "--uv", "/opt/homebrew/bin/uv"])

    assert exit_code == 0
    assert not vault.exists()
    assert "<string>daily</string>" in capsys.readouterr().out
