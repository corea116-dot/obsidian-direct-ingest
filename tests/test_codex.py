from __future__ import annotations

import json
from pathlib import Path

import pytest

from obsidian_ingest.codex import CodexClassifier, CodexConfig, _schema
from obsidian_ingest.errors import CodexRunError


def test_schema_requires_one_explicit_knowledge_role() -> None:
    """Given the model output schema, when inspected, then role cannot be omitted or invented."""
    # Given / When
    schema = json.loads(_schema())

    # Then
    assert "role" in schema["required"]
    assert schema["properties"]["role"]["enum"] == [
        "vault-governance",
        "project-decision",
        "reusable-know-how",
        "reference",
    ]


def test_omits_web_search_when_research_frontmatter_is_not_true(tmp_path: Path) -> None:
    """Given ordinary frontmatter, when building a Codex command, then web search is absent."""
    # Given
    source = tmp_path / "ordinary.md"
    source.write_text("---\nresearch: false\n---\n본문", encoding="utf-8")
    classifier = CodexClassifier(CodexConfig(Path("/bin/codex"), tmp_path, tmp_path))

    # When
    command = classifier.command_for(source, "medium")

    # Then
    assert "--search" not in command
    assert "gpt-5.6-luna" in command
    assert 'model_reasoning_effort="medium"' in command


def test_adds_web_search_only_when_research_frontmatter_is_true(tmp_path: Path) -> None:
    """Given explicit research permission, when building a Codex command, then web search is present."""
    # Given
    source = tmp_path / "research.md"
    source.write_text("---\nresearch: true\n---\n본문", encoding="utf-8")
    classifier = CodexClassifier(CodexConfig(Path("/bin/codex"), tmp_path, tmp_path))

    # When
    command = classifier.command_for(source, "high")

    # Then
    assert "--search" in command
    assert 'model_reasoning_effort="high"' in command


def test_rejects_nested_research_frontmatter_permission(tmp_path: Path) -> None:
    """Given nested research metadata, when building a command, then web search remains disabled."""
    # Given
    source = tmp_path / "nested.md"
    source.write_text("---\nmetadata:\n  research: true\n---\n본문", encoding="utf-8")
    classifier = CodexClassifier(CodexConfig(Path("/bin/codex"), tmp_path, tmp_path))

    # When
    command = classifier.command_for(source, "medium")

    # Then
    assert "--search" not in command


def test_holds_a_schema_filesystem_error_as_a_codex_run_error(tmp_path: Path) -> None:
    """Given an unusable state path, when classification starts, then the caller receives a holdable error."""
    # Given
    source = tmp_path / "ordinary.md"
    state = tmp_path / "state"
    source.write_text("본문", encoding="utf-8")
    state.write_text("not a directory", encoding="utf-8")
    classifier = CodexClassifier(CodexConfig(Path("/bin/codex"), tmp_path, state))

    # When / Then
    with pytest.raises(CodexRunError, match="model-unavailable-or-failed"):
        classifier.classify(source, "medium")
