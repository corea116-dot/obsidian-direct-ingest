from __future__ import annotations

from pathlib import Path

from obsidian_ingest.promotion import recover_pending
from obsidian_ingest.storage import open_database, record_pending, source_is_processed
from tests.helpers import VALID_AI_NOTE, config_for


def test_recovers_an_archived_source_with_a_valid_staged_note_after_interruption(
    tmp_path: Path,
) -> None:
    config = config_for(tmp_path)
    source = config.inbox / "interrupted.md"
    archive = config.archive_dir / "sha-interrupted.md"
    staged = config.staging_dir / "sha.md"
    archive.parent.mkdir(parents=True)
    staged.parent.mkdir(parents=True)
    archive.write_text("원본", encoding="utf-8")
    staged.write_text(VALID_AI_NOTE, encoding="utf-8")
    with open_database(config.database) as connection:
        record_pending(connection, "sha", source, archive, staged, "AI 도구", "복구 노트")

    with open_database(config.database) as connection:
        recover_pending(config, connection)

    assert (config.vault / "AI 도구" / "복구 노트.md").is_file()
    assert archive.is_file()
    assert not staged.exists()
    with open_database(config.database) as connection:
        assert source_is_processed(connection, "sha")


def test_restores_archived_source_when_an_unverified_title_collision_exists(tmp_path: Path) -> None:
    config = config_for(tmp_path)
    source = config.inbox / "published.md"
    archive = config.archive_dir / "sha-published.md"
    staged = config.staging_dir / "sha.md"
    final = config.vault / "AI 도구" / "완료 노트.md"
    archive.parent.mkdir(parents=True)
    final.parent.mkdir(parents=True)
    archive.write_text("원본", encoding="utf-8")
    final.write_text(VALID_AI_NOTE, encoding="utf-8")
    with open_database(config.database) as connection:
        record_pending(connection, "sha", source, archive, staged, "AI 도구", "완료 노트")

    with open_database(config.database) as connection:
        recover_pending(config, connection)

    assert not archive.exists()
    assert source.read_text(encoding="utf-8") == "원본"
    assert final.read_text(encoding="utf-8") == VALID_AI_NOTE
    with open_database(config.database) as connection:
        assert not source_is_processed(connection, "sha")


def test_recovers_known_output_only_when_content_hash_matches(tmp_path: Path) -> None:
    config = config_for(tmp_path)
    source = config.inbox / "published.md"
    archive = config.archive_dir / "sha-published.md"
    staged = config.staging_dir / "sha.md"
    final = config.vault / "AI 도구" / "완료 노트.md"
    archive.parent.mkdir(parents=True)
    final.parent.mkdir(parents=True)
    archive.write_text("원본", encoding="utf-8")
    final.write_text("다른 노트", encoding="utf-8")
    with open_database(config.database) as connection:
        record_pending(
            connection,
            "sha",
            source,
            archive,
            staged,
            "AI 도구",
            "완료 노트",
            "expected-output-hash",
        )

    with open_database(config.database) as connection:
        recover_pending(config, connection)

    assert source.read_text(encoding="utf-8") == "원본"
    assert final.read_text(encoding="utf-8") == "다른 노트"
