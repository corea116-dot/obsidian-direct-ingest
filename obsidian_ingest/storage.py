from __future__ import annotations

import re
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

URL_PATTERN = re.compile(r"https?://[^\s<>()\[\]{}\"']+")


def normalize_url(raw_url: str) -> str:
    """Return the exact-duplicate key while removing only known tracking parameters."""
    parsed = urlsplit(raw_url.rstrip(".,;:!?"))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return ""
    filtered_query = tuple(
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid"}
    )
    normalized_path = parsed.path.rstrip("/")
    return urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            normalized_path,
            urlencode(sorted(filtered_query)),
            "",
        )
    )


def urls_in_text(text: str) -> frozenset[str]:
    """Extract normalized HTTP source URLs from Markdown text."""
    return frozenset(
        normalized for raw in URL_PATTERN.findall(text) if (normalized := normalize_url(raw))
    )


@contextmanager
def open_database(path: Path) -> Generator[sqlite3.Connection]:
    """Yield an initialized SQLite connection and close it deterministically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS processed_sources (sha256 TEXT PRIMARY KEY, status TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS known_urls (url TEXT PRIMARY KEY, note_path TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS held_sources (sha256 TEXT PRIMARY KEY, reason TEXT NOT NULL)"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS pending_promotions (sha256 TEXT PRIMARY KEY, source_path TEXT NOT NULL, archive_path TEXT NOT NULL, staged_path TEXT NOT NULL, destination TEXT NOT NULL, title TEXT NOT NULL, output_hash TEXT NOT NULL DEFAULT '')"
        )
        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(pending_promotions)")
        }
        if "output_hash" not in columns:
            connection.execute(
                "ALTER TABLE pending_promotions ADD COLUMN output_hash TEXT NOT NULL DEFAULT ''"
            )
        yield connection
        connection.commit()
    finally:
        connection.close()


def source_is_processed(connection: sqlite3.Connection, sha256: str) -> bool:
    """Return whether the exact source content already has a terminal record."""
    row = connection.execute(
        "SELECT 1 FROM processed_sources WHERE sha256 = ? LIMIT 1", (sha256,)
    ).fetchone()
    return row is not None


def source_is_held(connection: sqlite3.Connection, sha256: str) -> bool:
    """Return whether unchanged source content already awaits explicit user action."""
    row = connection.execute(
        "SELECT 1 FROM held_sources WHERE sha256 = ? LIMIT 1", (sha256,)
    ).fetchone()
    return row is not None


def urls_are_known(connection: sqlite3.Connection, urls: frozenset[str]) -> bool:
    """Return whether any normalized source URL already appears in the vault index."""
    return any(
        connection.execute("SELECT 1 FROM known_urls WHERE url = ? LIMIT 1", (url,)).fetchone()
        is not None
        for url in urls
    )


def record_processed(connection: sqlite3.Connection, sha256: str, status: str) -> None:
    """Persist the terminal outcome so restarts cannot reprocess the same source."""
    connection.execute(
        "INSERT OR REPLACE INTO processed_sources (sha256, status) VALUES (?, ?)", (sha256, status)
    )


def record_held(connection: sqlite3.Connection, sha256: str, reason: str) -> None:
    """Persist a hold so periodic scans cannot repeat an automatic model retry."""
    connection.execute(
        "INSERT OR REPLACE INTO held_sources (sha256, reason) VALUES (?, ?)", (sha256, reason)
    )


def record_pending(
    connection: sqlite3.Connection,
    sha256: str,
    source: Path,
    archive: Path,
    staged: Path,
    destination: str,
    title: str,
    output_hash: str = "",
) -> None:
    """Durably record a promotion before moving its source out of the inbox."""
    connection.execute(
        "INSERT OR REPLACE INTO pending_promotions VALUES (?, ?, ?, ?, ?, ?, ?)",
        (sha256, str(source), str(archive), str(staged), destination, title, output_hash),
    )
    connection.commit()


def pending_promotions(connection: sqlite3.Connection) -> tuple[tuple[str, ...], ...]:
    """Return incomplete promotions in deterministic recovery order."""
    rows = connection.execute(
        "SELECT sha256, source_path, archive_path, staged_path, destination, title, output_hash FROM pending_promotions ORDER BY sha256"
    ).fetchall()
    return tuple(tuple(str(value) for value in row) for row in rows)


def delete_pending(connection: sqlite3.Connection, sha256: str) -> None:
    """Remove a recovery record only after publish or source restoration succeeds."""
    connection.execute("DELETE FROM pending_promotions WHERE sha256 = ?", (sha256,))
