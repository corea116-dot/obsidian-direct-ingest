from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from obsidian_ingest.note_validation import validate_text
from tests.helpers import VALID_AI_NOTE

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

```text
테스트, 환경 변수, 롤백 절차를 순서대로 확인한다.
```

## 연결

- 최상위 허브: [[지식 허브]]
"""


def test_valid_ai_and_general_notes_pass() -> None:
    assert validate_text(Path("ai.md"), VALID_AI_NOTE).is_valid
    assert validate_text(Path("general.md"), VALID_GENERAL_NOTE).is_valid


def test_missing_retrieval_metadata_and_placeholders_fail() -> None:
    missing_keywords = VALID_AI_NOTE.replace(
        "keywords: [자동화, AI, automation, Codex]", "keywords: []"
    )
    placeholder = VALID_AI_NOTE.replace(
        "테스트 자료를 AI 도구로 분류한다.",
        "이 자료를 언제, 어떤 문제에 쓰면 좋은가?",
    )

    keyword_codes = {
        issue.code for issue in validate_text(Path("missing.md"), missing_keywords).issues
    }
    placeholder_codes = {
        issue.code for issue in validate_text(Path("placeholder.md"), placeholder).issues
    }

    assert "metadata.keywords" in keyword_codes
    assert "body.placeholder" in placeholder_codes


@pytest.mark.parametrize(
    ("existing", "replacement"),
    (
        (
            "- **한 줄 결론:** 배포 전 필수 항목을 빠짐없이 확인한다.",
            "- **한 줄 결론:** 미확인",
        ),
        ("- **사용 시점:** 운영 배포 직전", "- **사용 시점:** {{사용 시점}}"),
        ("- **할 수 있는 일:** 배포 누락 방지", "- **할 수 있는 일:** 근거 없음"),
        ("- **입력 → 출력:** 변경 사항 → 점검 결과", "- **입력 → 출력:**"),
        (
            "- **주의·제약:** 프로젝트별 추가 항목은 별도 확인한다.",
            "- **주의·제약:** TBD",
        ),
    ),
)
def test_evidence_free_core_search_card_fields_fail_with_quality_contract_code(
    existing: str, replacement: str
) -> None:
    note = VALID_GENERAL_NOTE.replace(existing, replacement)

    issue_codes = {
        issue.code for issue in validate_text(Path("evidence-free.md"), note).issues
    }

    assert "insufficient-source-for-quality-contract" in issue_codes


def test_optional_search_card_fields_may_explicitly_say_none() -> None:
    note = VALID_GENERAL_NOTE.replace(
        "- **관련 프로젝트:** 공통", "- **관련 프로젝트:** 해당 없음"
    )

    assert validate_text(Path("optional-none.md"), note).is_valid


def test_validator_cli_rejects_an_invalid_note(tmp_path: Path) -> None:
    note = tmp_path / "invalid.md"
    note.write_text(VALID_AI_NOTE.replace("use_when: [", "use_when: [] # "), encoding="utf-8")
    script = Path(__file__).parents[1] / "scripts" / "validate_knowledge_note.py"

    result = subprocess.run(
        [sys.executable, str(script), str(note)],
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1


def test_development_project_path_rejects_external_or_unregistered_metadata(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    registry = vault / "지식 시스템" / "사용자 프로젝트 등록부.md"
    registry.parent.mkdir(parents=True)
    registry.write_text(
        "---\nregistered_project_ids: [store-maker]\n---\n# 사용자 프로젝트 등록부\n",
        encoding="utf-8",
    )
    path = vault / "개발" / "프로젝트" / "external.md"
    external_tool = (
        VALID_GENERAL_NOTE.replace("resource_type: know-how", "resource_type: tool")
        .replace(
            "resource_type: tool\n",
            "resource_type: tool\nownership: external\nsource_repository: acme/tool\n",
        )
        .replace("source_type: experience", "source_type: repository")
        .replace("url:\n", "url: https://github.com/acme/tool\n")
    )
    unregistered_artifact = VALID_GENERAL_NOTE.replace(
        "resource_type: know-how",
        "resource_type: project_artifact\nownership: user\nproject_id: acme-tool",
    )

    external_codes = {
        issue.code for issue in validate_text(path, external_tool).issues
    }
    unregistered_codes = {
        issue.code for issue in validate_text(path, unregistered_artifact).issues
    }

    assert "semantic.external-ownership-project-path" in external_codes
    assert "semantic.project-id-unregistered" in unregistered_codes


def test_non_development_note_cannot_use_a_development_project_path(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    path = vault / "개발" / "프로젝트" / "ai-note.md"
    ai_note = VALID_AI_NOTE.replace("domain: ai", "domain: ai\ndestination: 개발/프로젝트")

    issue_codes = {
        issue.code for issue in validate_text(path, ai_note, vault=vault).issues
    }

    assert "semantic.development-destination-domain" in issue_codes
    assert "semantic.development-project-domain" in issue_codes


def test_legacy_projects_metadata_is_rejected_for_every_knowledge_note() -> None:
    text = VALID_GENERAL_NOTE.replace(
        "resource_type: know-how", "projects: [legacy]\nresource_type: know-how"
    )

    result = validate_text(Path("legacy.md"), text)

    assert "metadata.projects-deprecated" in {issue.code for issue in result.issues}
