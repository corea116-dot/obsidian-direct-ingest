from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from obsidian_ingest import pipeline
from obsidian_ingest.audit import AuditPathError
from obsidian_ingest.development_routing import RoutingDecision
from obsidian_ingest.indexing import sync_index
from obsidian_ingest.models import Classification, Confidence, KnowledgeRole
from obsidian_ingest.pipeline import process_stable_sources
from obsidian_ingest.promotion import StageReady
from obsidian_ingest.routing import RoutingContext
from tests.helpers import VALID_AI_NOTE, StubClassifier, config_for, write_stable_source


def test_promotes_valid_note_and_archives_source_when_confident_result(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    source = write_stable_source(config, "tool.md", "https://example.com/ai-tool", now)
    classifier = StubClassifier(
        [Classification("AI 도구", VALID_AI_NOTE, Confidence.HIGH, "clear")]
    )

    outcomes = process_stable_sources(config, classifier, now)

    assert [outcome.status for outcome in outcomes] == ["promoted"]
    assert (config.vault / "AI 도구" / "테스트 AI 도구 자동 분류.md").is_file()
    assert not source.exists()
    assert len(list(config.archive_dir.glob("*.md"))) == 1
    assert classifier.reasoning_efforts == ["medium"]


def test_holds_before_archive_or_publish_when_routing_audit_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime(2026, 7, 29, tzinfo=UTC)
    config = config_for(tmp_path)
    source = write_stable_source(config, "tool.md", "https://example.com/tool", now)
    decision = RoutingDecision(
        False,
        "external-tool",
        "개발/프로젝트",
        "개발/도구",
        "external-tool-routes-to-development-tools",
    )

    def ready_stage(_config, _classification, sha256: str):
        staged = config.staging_dir / f"{sha256}.md"
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.write_text(VALID_AI_NOTE, encoding="utf-8")
        return StageReady(staged, config.vault / "개발" / "도구", decision)

    def fail_audit(*_args, **_kwargs):
        raise AuditPathError("audit unavailable")

    monkeypatch.setattr(pipeline, "stage_valid", ready_stage)
    monkeypatch.setattr(pipeline, "append_change_event", fail_audit)

    outcomes = process_stable_sources(
        config,
        StubClassifier([Classification("AI 도구", VALID_AI_NOTE, Confidence.HIGH, "clear")]),
        now,
    )

    assert [outcome.reason for outcome in outcomes] == ["routing-audit-failed"]
    assert source.is_file()
    assert not list(config.archive_dir.glob("*.md"))
    assert not (config.vault / "개발" / "도구").exists()


def test_promotes_text_source_through_markdown_extraction_and_preserves_original(
    tmp_path: Path,
) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    source = write_stable_source(config, "메모.txt", "원본 텍스트", now)

    class InspectingClassifier(StubClassifier):
        extracted_markdown = ""

        def classify(
            self, snapshot: Path, reasoning_effort: str, context: RoutingContext
        ) -> Classification:
            self.extracted_markdown = snapshot.read_text(encoding="utf-8")
            return super().classify(snapshot, reasoning_effort, context)

    classifier = InspectingClassifier(
        [Classification("AI 도구", VALID_AI_NOTE, Confidence.HIGH, "clear")]
    )

    outcomes = process_stable_sources(config, classifier, now)

    assert [outcome.status for outcome in outcomes] == ["promoted"]
    assert "source_format: txt" in classifier.extracted_markdown
    assert "원본 텍스트" in classifier.extracted_markdown
    published = config.vault / "AI 도구" / "테스트 AI 도구 자동 분류.md"
    assert "## 원본 추출 내용" in published.read_text(encoding="utf-8")
    assert "원본 텍스트" in published.read_text(encoding="utf-8")
    assert not source.exists()
    assert len(list(config.archive_dir.glob("*.txt"))) == 1


def test_holds_unsupported_source_without_calling_classifier(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    source = config.inbox / "bundle.zip"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"PK")
    timestamp = (now - timedelta(seconds=301)).timestamp()
    import os

    os.utime(source, (timestamp, timestamp))
    classifier = StubClassifier([])

    outcomes = process_stable_sources(config, classifier, now)

    assert [outcome.reason for outcome in outcomes] == ["unsupported-format"]
    assert classifier.reasoning_efforts == []
    assert source.is_file()


def test_archives_exact_url_duplicate_without_calling_classifier(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    existing = config.vault / "AI 도구" / "existing.md"
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_text("url: https://example.com/ai-tool\n", encoding="utf-8")
    sync_index(config, now)
    source = write_stable_source(
        config, "duplicate.md", "https://example.com/ai-tool/?utm_source=mail", now
    )
    classifier = StubClassifier([])

    outcomes = process_stable_sources(config, classifier, now)

    assert [outcome.status for outcome in outcomes] == ["duplicate"]
    assert not source.exists()
    assert classifier.reasoning_efforts == []
    assert len(list((config.vault / "AI 도구").glob("*.md"))) == 1


def test_keeps_a_duplicate_source_when_it_changes_after_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    existing = config.vault / "AI 도구" / "existing.md"
    existing.parent.mkdir(parents=True, exist_ok=True)
    existing.write_text("url: https://example.com/ai-tool\n", encoding="utf-8")
    sync_index(config, now)
    source = write_stable_source(config, "duplicate.md", "https://example.com/ai-tool", now)
    original_snapshot = pipeline.source_snapshot

    def mutate_after_snapshot(path: Path, snapshot: Path) -> tuple[str, tuple[int, int, int, int]]:
        result = original_snapshot(path, snapshot)
        source.write_text("https://example.com/changed", encoding="utf-8")
        return result

    monkeypatch.setattr(pipeline, "source_snapshot", mutate_after_snapshot)

    outcomes = process_stable_sources(config, StubClassifier([]), now)

    assert [outcome.reason for outcome in outcomes] == ["source-changed"]
    assert source.read_text(encoding="utf-8") == "https://example.com/changed"
    assert not list(config.archive_dir.glob("*.md"))


def test_archives_a_same_batch_url_duplicate_without_a_second_model_call(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    write_stable_source(config, "first.md", "https://example.com/same", now)
    write_stable_source(config, "second.md", "https://example.com/same?utm_source=test", now)
    classifier = StubClassifier(
        [Classification("AI 도구", VALID_AI_NOTE, Confidence.HIGH, "clear")]
    )

    outcomes = process_stable_sources(config, classifier, now)

    assert [outcome.status for outcome in outcomes] == ["promoted", "duplicate"]
    assert classifier.reasoning_efforts == ["medium"]


def test_holds_source_after_one_high_retry_when_confidence_stays_low(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    source = write_stable_source(config, "ambiguous.md", "애매한 메모", now)
    low = Classification("노하우", VALID_AI_NOTE, Confidence.LOW, "ambiguous")
    classifier = StubClassifier([low, low])

    outcomes = process_stable_sources(config, classifier, now)

    assert [outcome.status for outcome in outcomes] == ["held"]
    assert source.is_file()
    assert classifier.reasoning_efforts == ["medium", "high"]
    assert not (config.vault / "노하우").exists()
    assert process_stable_sources(config, classifier, now + timedelta(minutes=1)) == ()
    assert classifier.reasoning_efforts == ["medium", "high"]


def test_holds_vault_governance_from_direct_inbox_without_publishing(tmp_path: Path) -> None:
    """Given a vault policy in the direct inbox, when classified, then it stays held."""
    # Given
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    source = write_stable_source(config, "policy.md", "볼트 전체 운영 정책", now)
    classifier = StubClassifier(
        [
            Classification(
                "노하우",
                VALID_AI_NOTE,
                Confidence.HIGH,
                "vault policy",
                KnowledgeRole.VAULT_GOVERNANCE,
            )
        ]
    )

    # When
    outcomes = process_stable_sources(config, classifier, now)

    # Then
    assert [outcome.status for outcome in outcomes] == ["held"]
    assert outcomes[0].reason == "requires-trusted-conversation-capture"
    assert source.is_file()
    assert classifier.reasoning_efforts == ["medium"]
    assert not (config.vault / "노하우").exists()


def test_processes_a_source_after_the_sixty_second_stability_window(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    source = config.inbox / "recent.md"
    source.parent.mkdir(parents=True)
    source.write_text("아직 묶는 중", encoding="utf-8")
    timestamp = (now - timedelta(seconds=61)).timestamp()
    source.touch()
    source.chmod(0o600)
    import os

    os.utime(source, (timestamp, timestamp))
    classifier = StubClassifier(
        [Classification("AI 도구", VALID_AI_NOTE, Confidence.HIGH, "clear")]
    )

    outcomes = process_stable_sources(config, classifier, now)

    assert [outcome.status for outcome in outcomes] == ["promoted"]
    assert not source.exists()
    assert classifier.reasoning_efforts == ["medium"]


def test_holds_source_when_it_changes_after_snapshot(tmp_path: Path) -> None:
    now = datetime(2026, 7, 26, tzinfo=UTC)
    config = config_for(tmp_path)
    source = write_stable_source(config, "changed.md", "원본", now)

    class MutatingClassifier:
        def classify(
            self, snapshot: Path, reasoning_effort: str, context: RoutingContext
        ) -> Classification:
            source.write_text("변경됨", encoding="utf-8")
            return Classification("AI 도구", VALID_AI_NOTE, Confidence.HIGH, "clear")

    outcomes = process_stable_sources(config, MutatingClassifier(), now)

    assert [outcome.reason for outcome in outcomes] == ["source-changed"]
    assert source.read_text(encoding="utf-8") == "변경됨"
    assert not list(config.archive_dir.glob("*.md"))
