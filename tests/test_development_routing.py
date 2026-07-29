from __future__ import annotations

from pathlib import Path

from obsidian_ingest.development_routing import resolve_development_routing
from obsidian_ingest.models import Classification, Confidence
from obsidian_ingest.note_validation import parse_frontmatter
from obsidian_ingest.promotion import StageHeld, StageReady, stage_valid
from tests.helpers import VALID_AI_NOTE, config_for

VALID_GENERAL_NOTE = """\
---
type: knowledge-resource
domain: development
resource_type: know-how
keywords: ["배포", "deployment", "검증", "checklist"]
use_when: ["배포 전 점검이 필요할 때"]
capabilities: ["배포 전 누락 항목을 확인한다"]
tools: ["해당 없음"]
source_type: experience
source_verification: verified
content_coverage: [text]
status: adopted
url:
---

# 배포 전 체크리스트로 누락 방지

## 지식 검색 카드

- **한 줄 결론:** 배포 전 필수 항목을 빠짐없이 확인한다.
- **사용 시점:** 운영 배포 직전
- **사용하지 않을 시점:** 로컬 실험 단계
- **할 수 있는 일:** 배포 누락 방지
- **입력 → 출력:** 변경 사항 → 점검 결과
- **관련 프로젝트:** 공통
- **필수·권장 도구:** 해당 없음
- **주의·제약:** 프로젝트별 추가 항목은 별도 확인한다.

## 재사용 절차 또는 예시

테스트, 환경 변수, 롤백 절차를 순서대로 확인한다.

## 연결

- 최상위 허브: [[지식 허브]]
"""


def _write_registry(vault: Path, project_ids: list[str]) -> None:
    registry = vault / "지식 시스템" / "사용자 프로젝트 등록부.md"
    registry.parent.mkdir(parents=True, exist_ok=True)
    registry.write_text(
        "---\n"
        f"registered_project_ids: [{', '.join(project_ids)}]\n"
        "---\n\n"
        "# 사용자 프로젝트 등록부\n",
        encoding="utf-8",
    )


def _frontmatter(markdown: str):
    frontmatter, _body, issues = parse_frontmatter(markdown)
    assert not issues
    return frontmatter


def _tool_note() -> str:
    return (
        VALID_GENERAL_NOTE.replace("resource_type: know-how", "resource_type: tool")
        .replace("source_type: experience", "source_type: repository")
        .replace("url:\n", "url: https://github.com/NomaDamas/katok\n")
        .replace(
            "resource_type: tool\n",
            "resource_type: tool\nownership: external\nsource_repository: NomaDamas/katok\n",
        )
    )


def _project_note(project_id: str) -> str:
    return VALID_GENERAL_NOTE.replace(
        "resource_type: know-how",
        "resource_type: project_artifact\nownership: user\nproject_id: " + project_id,
    )


def test_external_tool_overrides_untrusted_project_destination(tmp_path: Path) -> None:
    # Given
    vault = tmp_path / "vault"
    _write_registry(vault, ["store-maker"])

    # When
    decision = resolve_development_routing(
        vault, "개발/프로젝트", _frontmatter(_tool_note())
    )

    # Then
    assert decision.registry_match is False
    assert decision.routing_rule == "external-tool"
    assert decision.requested_destination == "개발/프로젝트"
    assert decision.final_destination == "개발/도구"
    assert decision.reason == "external-tool-routes-to-development-tools"


def test_project_artifact_requires_a_registered_project_id(tmp_path: Path) -> None:
    # Given
    vault = tmp_path / "vault"
    _write_registry(vault, ["store-maker"])

    # When
    decision = resolve_development_routing(
        vault, "개발/프로젝트", _frontmatter(_project_note("outside-repository"))
    )

    # Then
    assert decision.registry_match is False
    assert decision.routing_rule == "unregistered-project-artifact"
    assert decision.final_destination is None
    assert decision.reason == "project-id-not-registered"


def test_registered_user_artifact_routes_to_development_projects(tmp_path: Path) -> None:
    # Given
    vault = tmp_path / "vault"
    _write_registry(vault, ["store-maker"])

    # When
    decision = resolve_development_routing(
        vault, "개발/도구", _frontmatter(_project_note("store-maker"))
    )

    # Then
    assert decision.registry_match is True
    assert decision.routing_rule == "registered-user-project-artifact"
    assert decision.final_destination == "개발/프로젝트"


def test_stage_uses_final_tool_destination_not_model_destination(tmp_path: Path) -> None:
    # Given
    config = config_for(tmp_path)
    _write_registry(config.vault, ["store-maker"])
    classification = Classification(
        "개발/프로젝트", _tool_note(), Confidence.HIGH, "model requested project"
    )

    # When
    outcome = stage_valid(config, classification, "d" * 64)

    # Then
    assert isinstance(outcome, StageReady)
    assert outcome.destination_dir == config.vault / "개발" / "도구"
    assert outcome.decision.requested_destination == "개발/프로젝트"
    assert outcome.decision.final_destination == "개발/도구"
    staged = outcome.staged.read_text(encoding="utf-8")
    assert "requested_destination: 개발/프로젝트" in staged
    assert "destination: 개발/도구" in staged


def test_stage_holds_a_non_development_note_that_requests_a_project_path(tmp_path: Path) -> None:
    config = config_for(tmp_path)
    classification = Classification(
        "개발/프로젝트", VALID_AI_NOTE, Confidence.HIGH, "model requested project"
    )

    outcome = stage_valid(config, classification, "e" * 64)

    assert isinstance(outcome, StageHeld)
    assert outcome.reason == "routing:non-development-cannot-use-development-destination"
    assert outcome.decision is not None
    assert outcome.decision.final_destination is None
