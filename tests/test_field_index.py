from __future__ import annotations

from pathlib import Path

import pytest

from obsidian_ingest import field_index
from obsidian_ingest.field_index import ensure_new_field, safe_write_text
from tests.helpers import config_for


def test_field_index_write_holds_on_concurrent_content_mismatch(tmp_path: Path) -> None:
    path = tmp_path / "지식 허브.md"
    path.write_text("사용자 수정", encoding="utf-8")

    assert not safe_write_text(path, "자동화가 읽은 이전 내용", "자동화 덮어쓰기")
    assert path.read_text(encoding="utf-8") == "사용자 수정"


def test_field_index_write_restores_a_user_edit_detected_during_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "지식 허브.md"
    path.write_text("자동화가 읽은 이전 내용", encoding="utf-8")
    original_swap = field_index.swap_paths

    def edit_then_swap(first: Path, second: Path) -> None:
        path.write_text("사용자 수정", encoding="utf-8")
        original_swap(first, second)

    monkeypatch.setattr(field_index, "swap_paths", edit_then_swap)

    assert not safe_write_text(path, "자동화가 읽은 이전 내용", "자동화 덮어쓰기")
    assert path.read_text(encoding="utf-8") == "사용자 수정"


def test_field_index_write_keeps_a_user_edit_after_candidate_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "지식 허브.md"
    path.write_text("자동화가 읽은 이전 내용", encoding="utf-8")
    original_swap = field_index.swap_paths
    calls = 0

    def swap_then_edit(first: Path, second: Path) -> None:
        nonlocal calls
        original_swap(first, second)
        calls += 1
        if calls == 1:
            path.write_text("사용자 수정", encoding="utf-8")

    monkeypatch.setattr(field_index, "swap_paths", swap_then_edit)

    assert not safe_write_text(path, "자동화가 읽은 이전 내용", "자동화 덮어쓰기")
    assert path.read_text(encoding="utf-8") == "사용자 수정"


def test_creates_new_field_artifacts_inside_their_registered_sections(tmp_path: Path) -> None:
    config = config_for(tmp_path)
    (config.vault / "템플릿").mkdir(parents=True)
    (config.vault / "지식 시스템").mkdir()
    (config.vault / "템플릿" / "분야 지식 허브 템플릿.md").write_text(
        "# {{domain_name}} 지식 허브\ndomain: {{domain_slug}}\n{{date:YYYY-MM-DD}}\n",
        encoding="utf-8",
    )
    (config.vault / "지식 허브.md").write_text(
        "# 지식 허브\n\n## 분야별 입구\n\n| 분야 | 설명 | 허브 |\n| --- | --- | --- |\n| AI | AI | [[AI 지식 허브]] |\n\n## 운영\n",
        encoding="utf-8",
    )
    (config.vault / "지식 시스템" / "신규 분야 후보.md").write_text(
        "# 신규 분야 후보\n\n## 후보 목록\n\n없음\n\n## 결정 완료 후보\n\n기록 없음.\n\n## 관련 문서\n",
        encoding="utf-8",
    )
    (config.vault / "지식 시스템" / "폴더 및 분류 규칙.md").write_text(
        "# 규칙\n", encoding="utf-8"
    )
    (config.vault / "지식 시스템" / "지식 시스템 변경 기록.md").write_text(
        "# 변경 기록\n", encoding="utf-8"
    )
    metadata = "domain: research\ndomain_candidate: research\ndomain_candidate_status: auto-created\n"

    created = ensure_new_field(config, "분야:research", metadata, "research/리서치 운영-2")

    root = (config.vault / "지식 허브.md").read_text(encoding="utf-8")
    register = (config.vault / "지식 시스템" / "신규 분야 후보.md").read_text(encoding="utf-8")
    assert created is True
    assert (config.vault / "research" / "research 지식 허브.md").is_file()
    assert root.index("| research |") < root.index("## 운영")
    assert register.index("### research (`research`)") < register.index("## 관련 문서")
    assert "- 상태: `auto-created`" in register
    assert "[[research/리서치 운영-2]]" in register
