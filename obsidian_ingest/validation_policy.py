from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

from .development_routing import resolve_development_routing
from .search_card_quality import core_search_card_issues


class FrontmatterLike(Protocol):
    def scalar(self, key: str) -> str: ...

    def values(self, key: str) -> tuple[str, ...]: ...

    def has_key(self, key: str) -> bool: ...


AI_CATEGORIES = frozenset(
    {"ai-tool", "skill", "mcp", "plugin", "know-how", "agent", "topic"}
)
GENERAL_TYPES = frozenset(
    {"reference", "know-how", "decision", "task-log", "tool", "project_artifact"}
)
VERIFICATION_STATES = frozenset({"verified", "partial", "preview-only", "unverified"})
COVERAGE_STATES = frozenset(
    {"text", "image-ocr", "video-transcript", "video-visual", "thread-complete", "comments"}
)
NOTE_STATES = frozenset({"inbox", "tested", "adopted", "archived"})
INTERNAL_SOURCES = frozenset({"experience", "conversation", "decision", "task-log", "project"})
KNOWN_ORIGINS = frozenset({"direct-inbox", "trusted-conversation"})
KNOWN_ROLES = frozenset({"vault-governance", "project-decision", "reusable-know-how", "reference"})
PLACEHOLDERS = ("{{", "이 자료를 언제, 어떤 문제에 쓰면 좋은가?", "[여기에 바로")
AI_CARD_LABELS = (
    "한줄결론",
    "사용시점",
    "할수있는일",
    "입력→출력",
    "필수·권장도구",
    "주의·제약",
)
GENERAL_CARD_LABELS = (
    "한줄결론",
    "사용시점",
    "사용하지않을시점",
    "할수있는일",
    "입력→출력",
    "관련프로젝트",
    "필수·권장도구",
    "주의·제약",
)


def _section(body: str, heading: str) -> str:
    marker = f"## {heading}"
    if marker not in body:
        return ""
    remainder = body.split(marker, 1)[1]
    return remainder.split("\n## ", 1)[0].strip()


def _card_values(body: str, heading: str) -> dict[str, str]:
    values: dict[str, str] = {}
    pattern = re.compile(r"^-\s+\*\*(.+?):\*\*\s*(.*)$")
    for line in _section(body, heading).splitlines():
        matched = pattern.match(line.strip())
        if matched is not None:
            values[matched.group(1).replace(" ", "")] = matched.group(2).strip()
    return values


def _common_metadata(frontmatter: FrontmatterLike) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []
    for key in ("domain", "source_type"):
        if not frontmatter.scalar(key):
            issues.append((f"metadata.{key}", f"{key} 값이 필요합니다."))
    keywords = frontmatter.values("keywords")
    keyword_text = " ".join(keywords)
    if (
        len(keywords) < 4
        or re.search(r"[가-힣]", keyword_text) is None
        or re.search(r"[A-Za-z]", keyword_text) is None
    ):
        issues.append(
            ("metadata.keywords", "한국어·영어를 포함한 검색 키워드가 4개 이상 필요합니다.")
        )
    for key in ("use_when", "capabilities", "tools"):
        if not frontmatter.values(key):
            issues.append((f"metadata.{key}", f"{key} 목록에 값이 하나 이상 필요합니다."))
    if frontmatter.scalar("source_verification") not in VERIFICATION_STATES:
        issues.append(
            ("metadata.source_verification", "출처 검증 상태가 허용된 값이 아닙니다.")
        )
    coverage = frontmatter.values("content_coverage")
    if not coverage or any(value not in COVERAGE_STATES for value in coverage):
        issues.append(
            (
                "metadata.content_coverage",
                "실제로 확인한 콘텐츠 범위를 허용된 값으로 기록해야 합니다.",
            )
        )
    if frontmatter.scalar("status") not in NOTE_STATES:
        issues.append(("metadata.status", "노트 상태가 허용된 값이 아닙니다."))
    source_type = frontmatter.scalar("source_type")
    url = frontmatter.scalar("url")
    if (
        source_type
        and source_type not in INTERNAL_SOURCES
        and not url.startswith(("https://", "http://"))
    ):
        issues.append(
            ("metadata.url", "외부 자료에는 http 또는 https 출처 URL이 필요합니다.")
        )
    return issues


def _search_card(
    body: str, heading: str, labels: tuple[str, ...]
) -> list[tuple[str, str]]:
    values = _card_values(body, heading)
    if not values:
        return [("body.search_card", f"{heading} 섹션이 필요합니다.")]
    missing = [label for label in labels if not values.get(label)]
    issues = list(core_search_card_issues(values))
    if missing:
        issues.append(
            (
                "body.search_card",
                f"검색 카드의 필수 항목이 비어 있습니다: {', '.join(missing)}",
            )
        )
    return issues


def _reuse(body: str, heading: str) -> list[tuple[str, str]]:
    content = _section(body, heading)
    meaningful = [
        line
        for line in content.splitlines()
        if line.strip() and not line.strip().startswith("```")
    ]
    if meaningful:
        return []
    apply_values = _card_values(body, "바로 적용할 방법")
    required = ("사용상황", "입력값/준비물", "실행순서", "기대결과")
    if all(apply_values.get(label) for label in required):
        return []
    return [("body.reuse", f"{heading} 섹션이나 완성된 바로 적용할 방법이 필요합니다.")]


def semantic_issues(
    frontmatter: FrontmatterLike,
    *,
    vault: Path | None = None,
    note_path: Path | None = None,
) -> tuple[tuple[str, str], ...]:
    destination = frontmatter.scalar("destination")
    origin = frontmatter.scalar("capture_origin")
    role = frontmatter.scalar("knowledge_role")
    resource_type = frontmatter.scalar("resource_type")
    source_type = frontmatter.scalar("source_type")
    issues: list[tuple[str, str]] = []
    if frontmatter.has_key("projects"):
        issues.append(
            (
                "metadata.projects-deprecated",
                "projects는 폐기되었습니다. project_id, related_projects, source_repository를 사용하세요.",
            )
        )
    if origin and origin not in KNOWN_ORIGINS:
        issues.append(
            ("metadata.capture_origin", "capture_origin 값이 허용된 값이 아닙니다.")
        )
    if role and role not in KNOWN_ROLES:
        issues.append(
            ("metadata.knowledge_role", "knowledge_role 값이 허용된 값이 아닙니다.")
        )
    if destination == "노하우" and resource_type and resource_type != "know-how":
        issues.append(
            (
                "semantic.destination",
                "노하우 목적지는 일반 자료의 resource_type: know-how와 일치해야 합니다.",
            )
        )
    if resource_type == "decision" and destination and destination != "지식 시스템":
        issues.append(
            (
                "semantic.decision_destination",
                "결정 노트는 지식 시스템 목적지에만 저장할 수 있습니다.",
            )
        )
    if destination == "지식 시스템":
        if resource_type != "decision":
            issues.append(
                (
                    "semantic.system_destination",
                    "지식 시스템 목적지는 resource_type: decision이 필요합니다.",
                )
            )
        if source_type not in {"conversation", "decision"}:
            issues.append(
                (
                    "semantic.decision_source",
                    "시스템 결정은 conversation 또는 decision 출처여야 합니다.",
                )
            )
    if role == "vault-governance" and destination != "지식 시스템":
        issues.append(
            (
                "semantic.governance_destination",
                "볼트 운영 결정은 지식 시스템에만 저장할 수 있습니다.",
            )
        )
    if origin == "direct-inbox" and role == "vault-governance":
        issues.append(
            (
                "semantic.trusted_capture",
                "볼트 운영 결정은 신뢰된 대화 저장 경로에서만 처리할 수 있습니다.",
            )
        )
    if origin == "direct-inbox" and destination == "지식 시스템":
        issues.append(
            (
                "semantic.direct_inbox",
                "직접 추가 자료는 지식 시스템 목적지에 저장할 수 없습니다.",
            )
        )
    issues.extend(_development_semantic_issues(frontmatter, vault, note_path))
    return tuple(issues)


def _development_semantic_issues(
    frontmatter: FrontmatterLike, vault: Path | None, note_path: Path | None
) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []
    domain = frontmatter.scalar("domain")
    destination = frontmatter.scalar("destination")
    relative = _published_relative(vault, note_path) if vault is not None else None
    is_project_path = relative is not None and relative.parent.as_posix() == "개발/프로젝트"
    if domain != "development":
        if destination == "개발" or destination.startswith("개발/"):
            issues.append(
                (
                    "semantic.development-destination-domain",
                    "개발 목적지는 domain: development 노트에만 사용할 수 있습니다.",
                )
            )
        if is_project_path:
            issues.append(
                (
                    "semantic.development-project-domain",
                    "개발/프로젝트에는 domain: development 노트만 저장할 수 있습니다.",
                )
            )
        return issues
    resource_type = frontmatter.scalar("resource_type")
    ownership = frontmatter.scalar("ownership")
    project_id = frontmatter.scalar("project_id")
    source_repository = frontmatter.scalar("source_repository")
    if resource_type == "project_artifact":
        if ownership != "user":
            issues.append(
                (
                    "metadata.ownership",
                    "project_artifact는 ownership: user가 필요합니다.",
                )
            )
        if not project_id:
            issues.append(
                (
                    "metadata.project_id",
                    "project_artifact는 등록부에 있는 project_id가 필요합니다.",
                )
            )
    if resource_type == "tool":
        if ownership != "external":
            issues.append(("metadata.ownership", "tool은 ownership: external이 필요합니다."))
        if not source_repository:
            issues.append(
                (
                    "metadata.source_repository",
                    "외부 tool은 source_repository가 필요합니다.",
                )
            )
    if ownership == "external" and resource_type != "tool":
        issues.append(
            (
                "semantic.external-resource-type",
                "외부 개발 자료는 resource_type: tool이어야 합니다.",
            )
        )
    if vault is None:
        return issues
    decision = resolve_development_routing(vault, frontmatter.scalar("destination"), frontmatter)
    if resource_type == "project_artifact" and project_id and not decision.registry_match:
        issues.append(
            (
                "semantic.project-id-unregistered",
                "project_id가 사용자 프로젝트 등록부에 없습니다.",
            )
        )
    if relative is None:
        return issues
    parent = relative.parent.as_posix()
    if parent == "개발/프로젝트":
        if ownership == "external":
            issues.append(
                (
                    "semantic.external-ownership-project-path",
                    "ownership: external 노트는 개발/프로젝트에 저장할 수 없습니다.",
                )
            )
        if decision.final_destination != "개발/프로젝트":
            issues.append(
                (
                    "semantic.development-project-path",
                    "개발/프로젝트에는 등록된 사용자 project_artifact만 저장할 수 있습니다.",
                )
            )
    if (
        decision.final_destination
        and relative.parts[:1] == ("개발",)
        and parent != decision.final_destination
    ):
        issues.append(
            (
                "semantic.destination-path",
                "개발 노트의 폴더 의미와 최종 라우팅 목적지가 일치하지 않습니다.",
            )
        )
    return issues


def _published_relative(vault: Path, note_path: Path | None) -> Path | None:
    if note_path is None:
        return None
    try:
        vault_root = vault.resolve()
        candidate = note_path if note_path.is_absolute() else vault_root / note_path
        relative = candidate.resolve(strict=False).relative_to(vault_root)
    except (OSError, ValueError):
        return None
    if relative.parts[:1] == (".obsidian-ingest",):
        return None
    return relative


def policy_issues(
    frontmatter: FrontmatterLike,
    body: str,
    full_text: str,
    *,
    vault: Path | None = None,
    note_path: Path | None = None,
) -> tuple[tuple[str, str], ...]:
    issues: list[tuple[str, str]] = []
    if any(placeholder in full_text for placeholder in PLACEHOLDERS):
        issues.append(("body.placeholder", "템플릿 자리표시자가 남아 있습니다."))
    kind = frontmatter.scalar("type")
    if kind not in {"ai-resource", "knowledge-resource", "system-decision"}:
        issues.append(
            (
                "metadata.type",
                "type은 ai-resource, knowledge-resource 또는 system-decision이어야 합니다.",
            )
        )
        return tuple(issues)
    issues.extend(_common_metadata(frontmatter))
    if kind == "ai-resource":
        if frontmatter.scalar("domain") != "ai":
            issues.append(("metadata.domain", "AI 자료의 domain은 ai여야 합니다."))
        if frontmatter.scalar("category") not in AI_CATEGORIES:
            issues.append(("metadata.category", "AI 자료의 category가 허용된 값이 아닙니다."))
    else:
        expected_types = {"decision"} if kind == "system-decision" else GENERAL_TYPES
        if frontmatter.scalar("resource_type") not in expected_types:
            issues.append(
                ("metadata.resource_type", "일반 자료의 resource_type이 허용된 값이 아닙니다.")
            )
    if re.search(r"^#\s+\S", body, re.MULTILINE) is None:
        issues.append(("body.title", "검색 가능한 H1 제목이 필요합니다."))
    if "[[지식 허브]]" not in body:
        issues.append(("links.root_hub", "최상위 [[지식 허브]] 링크가 필요합니다."))
    if kind == "ai-resource":
        issues.extend(_search_card(body, "AI 검색 카드", AI_CARD_LABELS))
        issues.extend(_reuse(body, "재사용 프롬프트 또는 워크플로"))
        if "[[AI 지식 허브]]" not in body:
            issues.append(
                ("links.domain_hub", "AI 노트에는 [[AI 지식 허브]] 링크가 필요합니다.")
            )
    else:
        issues.extend(_search_card(body, "지식 검색 카드", GENERAL_CARD_LABELS))
        heading = (
            "바로 쓸 수 있는 요청 예시"
            if kind == "system-decision"
            else "재사용 절차 또는 예시"
        )
        issues.extend(_reuse(body, heading))
        if (
            frontmatter.scalar("domain_candidate_status") == "proposed"
            and "[[신규 분야 후보]]" not in body
        ):
            issues.append(
                (
                    "links.domain_candidate",
                    "분야 후보 노트에는 [[신규 분야 후보]] 링크가 필요합니다.",
                )
            )
    issues.extend(semantic_issues(frontmatter, vault=vault, note_path=note_path))
    return tuple(issues)
