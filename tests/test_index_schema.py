from __future__ import annotations

import sqlite3
from pathlib import Path

from obsidian_ingest.index_db import SCHEMA_VERSION, ensure_index_schema


def test_index_schema_retires_legacy_projects_column(tmp_path: Path) -> None:
    database = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE notes_metadata (note_id INTEGER PRIMARY KEY, projects TEXT NOT NULL)"
        )

        ensure_index_schema(connection)

        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(notes_metadata)")
        }
        schema_version = connection.execute(
            "SELECT value FROM index_state WHERE key = 'schema_version'"
        ).fetchone()

    assert "projects" not in columns
    assert {"related_projects", "project_id", "source_repository", "ownership"} <= columns
    assert schema_version == (SCHEMA_VERSION,)
