from __future__ import annotations

import sqlite3
from typing import Final

from .errors import IndexUnavailableError
from .index_models import IndexState

SCHEMA_VERSION: Final = "2"


def ensure_index_schema(connection: sqlite3.Connection) -> None:
    connection.execute("PRAGMA foreign_keys = ON")
    schema = (
        "CREATE TABLE IF NOT EXISTS index_state ("
        "key TEXT PRIMARY KEY, value TEXT NOT NULL);"
        "CREATE TABLE IF NOT EXISTS notes_metadata ("
        "note_id INTEGER PRIMARY KEY, note_path TEXT NOT NULL UNIQUE, "
        "mtime_ns INTEGER NOT NULL, size_bytes INTEGER NOT NULL, content_hash TEXT NOT NULL, "
        "title TEXT NOT NULL, domain TEXT NOT NULL, category TEXT NOT NULL, "
        "resource_type TEXT NOT NULL, project_id TEXT NOT NULL, related_projects TEXT NOT NULL, "
        "source_repository TEXT NOT NULL, ownership TEXT NOT NULL, keywords TEXT NOT NULL, "
        "use_when TEXT NOT NULL, status TEXT NOT NULL, source_verification TEXT NOT NULL, "
        "aliases TEXT NOT NULL, summary TEXT NOT NULL, search_card TEXT NOT NULL, "
        "headings TEXT NOT NULL, body TEXT NOT NULL);"
        "CREATE TABLE IF NOT EXISTS note_urls ("
        "note_id INTEGER NOT NULL REFERENCES notes_metadata(note_id) ON DELETE CASCADE, "
        "normalized_url TEXT NOT NULL, PRIMARY KEY (note_id, normalized_url));"
        "CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5("
        "note_id UNINDEXED, title, aliases, keywords, use_when, summary, "
        "search_card, headings, body, tokenize='unicode61');"
        "CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts_trigram USING fts5("
        "note_id UNINDEXED, title, aliases, keywords, summary, tokenize='trigram');"
    )
    try:
        connection.executescript(schema)
        _migrate_notes_metadata(connection)
    except sqlite3.DatabaseError as error:
        raise IndexUnavailableError(f"fts-unavailable: {error}") from error
    set_index_state(connection, "schema_version", SCHEMA_VERSION)


def _migrate_notes_metadata(connection: sqlite3.Connection) -> None:
    columns = {
        str(row[1])
        for row in connection.execute("PRAGMA table_info(notes_metadata)").fetchall()
    }
    if "projects" in columns and "related_projects" not in columns:
        connection.execute("ALTER TABLE notes_metadata RENAME COLUMN projects TO related_projects")
        columns.remove("projects")
        columns.add("related_projects")
    for column in ("project_id", "source_repository", "ownership"):
        if column not in columns:
            connection.execute(
                f"ALTER TABLE notes_metadata ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
            )


def index_available(connection: sqlite3.Connection) -> bool:
    try:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE name IN ('notes_fts', 'notes_fts_trigram')"
        ).fetchall()
    except sqlite3.DatabaseError:
        return False
    return {str(row[0]) for row in rows} == {"notes_fts", "notes_fts_trigram"}


def read_index_state(connection: sqlite3.Connection) -> IndexState:
    rows = connection.execute(
        "SELECT key, value FROM index_state WHERE key IN ('last_successful_sync_at', 'last_error')"
    ).fetchall()
    values = {str(key): str(value) for key, value in rows}
    return IndexState(values.get("last_successful_sync_at"), values.get("last_error") or None)


def set_index_state(connection: sqlite3.Connection, key: str, value: str) -> None:
    connection.execute(
        "INSERT INTO index_state (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
