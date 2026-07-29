from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from .validation_policy import policy_issues


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class ValidationReport:
    path: Path
    issues: tuple[ValidationIssue, ...]

    @property
    def is_valid(self) -> bool:
        return not self.issues


@dataclass(frozen=True, slots=True)
class Frontmatter:
    scalars: tuple[tuple[str, str], ...]
    lists: tuple[tuple[str, tuple[str, ...]], ...]

    def scalar(self, key: str) -> str:
        return next((value for name, value in self.scalars if name == key), "")

    def values(self, key: str) -> tuple[str, ...]:
        listed = next((value for name, value in self.lists if name == key), ())
        if listed:
            return listed
        scalar = self.scalar(key)
        return (scalar,) if scalar else ()

    def has_key(self, key: str) -> bool:
        return any(name == key for name, _value in self.scalars) or any(
            name == key for name, _value in self.lists
        )


def _strip_quotes(value: str) -> str:
    stripped = value.strip()
    if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in {'"', "'"}:
        return stripped[1:-1].strip()
    return stripped


def _inline_list(value: str) -> list[str]:
    inner = value[1:-1].strip()
    if not inner:
        return []
    return [_strip_quotes(item) for item in next(csv.reader([inner], skipinitialspace=True))]


def parse_frontmatter(
    text: str,
) -> tuple[Frontmatter, str, tuple[ValidationIssue, ...]]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        issue = ValidationIssue(
            "frontmatter.boundary", "노트 첫 줄에 YAML frontmatter 시작 구분자가 필요합니다."
        )
        return Frontmatter((), ()), text, (issue,)

    closing = next(
        (index for index, line in enumerate(lines[1:], 1) if line.strip() == "---"), -1
    )
    if closing < 0:
        issue = ValidationIssue(
            "frontmatter.boundary", "YAML frontmatter 종료 구분자가 필요합니다."
        )
        return Frontmatter((), ()), text, (issue,)

    scalars: dict[str, str] = {}
    lists: dict[str, list[str]] = {}
    issues: list[ValidationIssue] = []
    pending_list: str | None = None
    for line in lines[1:closing]:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[:1].isspace() and line.strip().startswith("- "):
            if pending_list is None:
                issues.append(
                    ValidationIssue(
                        "frontmatter.syntax", "목록 항목에 대응하는 메타데이터 키가 없습니다."
                    )
                )
                continue
            lists[pending_list].append(_strip_quotes(line.strip()[2:]))
            continue
        pending_list = None
        if ":" not in line:
            issues.append(
                ValidationIssue(
                    "frontmatter.syntax", f"키와 값 구분자가 없습니다: {line.strip()}"
                )
            )
            continue
        key, raw_value = line.split(":", 1)
        key = key.strip()
        value = raw_value.split(" #", 1)[0].strip()
        if not key:
            issues.append(ValidationIssue("frontmatter.syntax", "빈 메타데이터 키가 있습니다."))
        elif value.startswith("[") and value.endswith("]"):
            lists[key] = _inline_list(value)
        elif value:
            scalars[key] = _strip_quotes(value)
        else:
            scalars[key] = ""
            _ = lists.setdefault(key, [])
            pending_list = key
    frontmatter = Frontmatter(
        tuple(scalars.items()),
        tuple((key, tuple(values)) for key, values in lists.items()),
    )
    return frontmatter, "\n".join(lines[closing + 1 :]), tuple(issues)


def validate_text(path: Path, text: str, vault: Path | None = None) -> ValidationReport:
    frontmatter, body, parse_issues = parse_frontmatter(text)
    issues = list(parse_issues)
    resolved_vault = vault.resolve() if vault is not None else _infer_vault(path)
    issues.extend(
        ValidationIssue(code, message)
        for code, message in policy_issues(
            frontmatter, body, text, vault=resolved_vault, note_path=path
        )
    )
    return ValidationReport(path, tuple(issues))


def _infer_vault(path: Path) -> Path | None:
    try:
        candidates = (path.resolve(strict=False).parent, *path.resolve(strict=False).parents)
    except OSError:
        return None
    return next(
        (
            candidate
            for candidate in candidates
            if (candidate / "지식 시스템" / "사용자 프로젝트 등록부.md").is_file()
        ),
        None,
    )
