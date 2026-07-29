from __future__ import annotations

import json
from pathlib import Path

from ingest import main
from obsidian_ingest.development_migration import (
    apply_development_project_migration,
    plan_development_project_migration,
)


def _write_registry(vault: Path) -> None:
    path = vault / "지식 시스템" / "사용자 프로젝트 등록부.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\nregistered_project_ids: [store-maker]\n---\n# 사용자 프로젝트 등록부\n",
        encoding="utf-8",
    )


def _write_note(path: Path, metadata: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{metadata}\n---\n# {path.stem}\n", encoding="utf-8")


def test_dry_run_marks_external_repositories_for_tool_migration(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    _write_registry(vault)
    project_dir = vault / "개발" / "프로젝트"
    _write_note(
        project_dir / "OpenCodex.md",
        "domain: development\nresource_type: project\nprojects: [opencodex, lidge-jun/opencodex]\n"
        "source_type: repository\nurl: https://github.com/lidge-jun/opencodex",
    )
    _write_note(
        project_dir / "katok.md",
        "domain: development\nresource_type: project\nprojects: [katok, NomaDamas/katok]\n"
        "source_type: repository\nurl: https://github.com/NomaDamas/katok",
    )
    _write_note(
        project_dir / "Store Maker.md",
        "domain: development\nresource_type: project\nprojects: [Store Maker]\n"
        "source_type: project",
    )

    report = plan_development_project_migration(vault)
    records = {record.current_path: record for record in report.records}

    opencodex = records["개발/프로젝트/OpenCodex.md"]
    katok = records["개발/프로젝트/katok.md"]
    store_maker = records["개발/프로젝트/Store Maker.md"]

    assert report.dry_run is True
    assert opencodex.planned_path == "개발/도구/OpenCodex.md"
    assert katok.planned_path == "개발/도구/katok.md"
    assert opencodex.reason == "external-tool-routes-to-development-tools"
    assert katok.metadata_changes == {
        "resource_type": "tool",
        "ownership": "external",
        "source_repository": "NomaDamas/katok",
        "related_projects": [],
        "destination": "개발/도구",
        "projects": None,
    }
    assert store_maker.planned_path == "개발/프로젝트/Store Maker.md"
    assert store_maker.metadata_changes == {
        "resource_type": "project_artifact",
        "ownership": "user",
        "project_id": "store-maker",
        "related_projects": [],
        "destination": "개발/프로젝트",
        "projects": None,
    }


def test_dry_run_cli_writes_a_body_free_report(
    tmp_path: Path,
    capsys,
) -> None:
    vault = tmp_path / "vault"
    _write_registry(vault)
    _write_note(
        vault / "개발" / "프로젝트" / "katok.md",
        "domain: development\nresource_type: project\nprojects: [katok, NomaDamas/katok]\n"
        "source_type: repository\nurl: https://github.com/NomaDamas/katok",
    )

    assert main(["migrate-development-projects", "--vault", str(vault)]) == 0

    payload = json.loads(capsys.readouterr().out)
    report = vault / payload["report_path"]

    assert payload["migration"]["dry_run"] is True
    assert report.is_file()
    assert "NomaDamas/katok" in report.read_text(encoding="utf-8")
    assert (vault / "개발" / "프로젝트" / "katok.md").is_file()


def test_apply_moves_external_tool_and_updates_metadata(tmp_path: Path, capsys) -> None:
    vault = tmp_path / "vault"
    _write_registry(vault)
    _write_note(
        vault / "개발" / "프로젝트" / "katok.md",
        "domain: development\nresource_type: project\nprojects: [katok, NomaDamas/katok]\n"
        "source_type: repository\nurl: https://github.com/NomaDamas/katok",
    )

    assert main(["migrate-development-projects", "--vault", str(vault), "--apply"]) == 0

    payload = json.loads(capsys.readouterr().out)
    moved = vault / "개발" / "도구" / "katok.md"
    text = moved.read_text(encoding="utf-8")

    assert payload["migration"]["dry_run"] is False
    assert payload["migration"]["records"][0]["result"] == "applied"
    assert not (vault / "개발" / "프로젝트" / "katok.md").exists()
    assert "resource_type: tool" in text
    assert "ownership: external" in text
    assert "source_repository: NomaDamas/katok" in text
    assert "related_projects: []" in text
    assert "\nprojects:" not in text


def test_registered_user_owned_github_project_stays_a_project_artifact(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    _write_registry(vault)
    _write_note(
        vault / "개발" / "프로젝트" / "Store Maker.md",
        "domain: development\nresource_type: project\nownership: user\n"
        "project_id: store-maker\nsource_type: repository\n"
        "url: https://github.com/example/store-maker",
    )

    record = plan_development_project_migration(vault).records[0]

    assert record.planned_path == "개발/프로젝트/Store Maker.md"
    assert record.metadata_changes["resource_type"] == "project_artifact"
    assert record.metadata_changes["ownership"] == "user"


def test_migration_preserves_existing_related_projects(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    _write_registry(vault)
    project_dir = vault / "개발" / "프로젝트"
    _write_note(
        project_dir / "OpenCodex.md",
        "domain: development\nresource_type: project\nprojects: [opencodex]\n"
        "related_projects: [store-maker]\nsource_type: repository\n"
        "url: https://github.com/lidge-jun/opencodex",
    )
    _write_note(
        project_dir / "Store Maker.md",
        "domain: development\nresource_type: project\nprojects: [Store Maker]\n"
        "related_projects: [commerce]\nownership: user\nproject_id: store-maker\n"
        "source_type: repository\nurl: https://github.com/example/store-maker",
    )

    planned = plan_development_project_migration(vault)
    records = {record.current_path: record for record in planned.records}

    assert "related_projects" not in records["개발/프로젝트/OpenCodex.md"].metadata_changes
    assert "related_projects" not in records["개발/프로젝트/Store Maker.md"].metadata_changes

    applied = apply_development_project_migration(vault)

    assert {record.result for record in applied.records} == {"applied"}
    external_text = (vault / "개발" / "도구" / "OpenCodex.md").read_text(encoding="utf-8")
    project_text = (vault / "개발" / "프로젝트" / "Store Maker.md").read_text(
        encoding="utf-8"
    )
    assert "related_projects: [store-maker]" in external_text
    assert "related_projects: [commerce]" in project_text
