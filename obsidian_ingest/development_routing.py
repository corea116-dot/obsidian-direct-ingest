from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

REGISTRY_PATH = Path("지식 시스템") / "사용자 프로젝트 등록부.md"


class FrontmatterLike(Protocol):
    def scalar(self, key: str) -> str: ...

    def values(self, key: str) -> tuple[str, ...]: ...

    def has_key(self, key: str) -> bool: ...


@dataclass(frozen=True, slots=True)
class RoutingDecision:
    registry_match: bool
    routing_rule: str
    requested_destination: str
    final_destination: str | None
    reason: str


def resolve_development_routing(
    vault: Path, requested_destination: str, frontmatter: FrontmatterLike
) -> RoutingDecision:
    requested = requested_destination.strip()
    if frontmatter.scalar("domain") != "development":
        if requested == "개발" or requested.startswith("개발/"):
            return RoutingDecision(
                False,
                "non-development-development-destination",
                requested,
                None,
                "non-development-cannot-use-development-destination",
            )
        return RoutingDecision(
            False,
            "non-development",
            requested,
            requested,
            "non-development-requested-destination",
        )
    if frontmatter.has_key("projects"):
        return RoutingDecision(
            False,
            "legacy-projects-metadata",
            requested,
            None,
            "legacy-projects-metadata",
        )
    resource_type = frontmatter.scalar("resource_type")
    ownership = frontmatter.scalar("ownership")
    project_id = frontmatter.scalar("project_id")
    source_repository = frontmatter.scalar("source_repository")
    if resource_type == "project_artifact":
        if ownership != "user":
            return RoutingDecision(
                False,
                "project-artifact-ownership",
                requested,
                None,
                "project-artifact-requires-user-ownership",
            )
        if not project_id:
            return RoutingDecision(
                False,
                "project-artifact-missing-id",
                requested,
                None,
                "project-id-required",
            )
        project_ids = registered_project_ids(vault)
        if project_id not in project_ids:
            return RoutingDecision(
                False,
                "unregistered-project-artifact",
                requested,
                None,
                "project-id-not-registered",
            )
        return RoutingDecision(
            True,
            "registered-user-project-artifact",
            requested,
            "개발/프로젝트",
            "registered-user-project-artifact",
        )
    if resource_type == "tool":
        if ownership != "external":
            return RoutingDecision(
                False,
                "tool-ownership",
                requested,
                None,
                "tool-requires-external-ownership",
            )
        if not source_repository:
            return RoutingDecision(
                False,
                "external-tool-source",
                requested,
                None,
                "source-repository-required",
            )
        return RoutingDecision(
            False,
            "external-tool",
            requested,
            "개발/도구",
            "external-tool-routes-to-development-tools",
        )
    if ownership == "external":
        return RoutingDecision(
            False,
            "external-resource-type",
            requested,
            None,
            "external-development-resource-requires-tool",
        )
    if requested == "개발/프로젝트":
        return RoutingDecision(
            False,
            "project-destination-without-artifact",
            requested,
            None,
            "project-artifact-required-for-development-projects",
        )
    if source_repository:
        return RoutingDecision(
            False,
            "source-repository-without-tool",
            requested,
            None,
            "source-repository-requires-external-tool-metadata",
        )
    return RoutingDecision(
        False,
        "development-reference",
        requested,
        "개발/참고자료",
        "development-reference-routes-to-reference",
    )


def registered_project_ids(vault: Path) -> frozenset[str]:
    path = vault / REGISTRY_PATH
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return frozenset()
    return frozenset(_registry_values(text))


def registered_project_id_for_label(vault: Path, label: str) -> str | None:
    normalized = _normalized_label(label)
    return next(
        (
            project_id
            for project_id in registered_project_ids(vault)
            if _normalized_label(project_id) == normalized
        ),
        None,
    )


def _registry_values(text: str) -> tuple[str, ...]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return ()
    for line in lines[1:]:
        if line.strip() == "---":
            return ()
        key, separator, raw_value = line.partition(":")
        if separator and key.strip() == "registered_project_ids":
            value = raw_value.strip()
            if value.startswith("[") and value.endswith("]"):
                return tuple(
                    item.strip().strip("'\"")
                    for item in next(csv.reader([value[1:-1]], skipinitialspace=True))
                    if item.strip()
                )
            return (value.strip("'\""),) if value else ()
    return ()


def _normalized_label(value: str) -> str:
    return " ".join(value.casefold().replace("-", " ").replace("_", " ").split())
