from __future__ import annotations

import os
import re
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .models import CaptureOrigin

URL_PATTERN = re.compile(r"https?://[^\s<>()\[\]{}\"']+")


@dataclass(frozen=True, slots=True)
class PendingCapturePostflight:
    note_path: str
    capture_origin: CaptureOrigin
    reason: str
    updated_at: str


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
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    directory_descriptor = os.open(
        path.parent,
        os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
    )
    file_descriptor: int | None = None
    try:
        os.fchmod(directory_descriptor, 0o700)
        file_descriptor = os.open(
            path.name,
            os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
            mode=0o600,
            dir_fd=directory_descriptor,
        )
        os.fchmod(file_descriptor, 0o600)
        connection = sqlite3.connect(path)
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
        connection.execute(
            "CREATE TABLE IF NOT EXISTS pending_capture_postflights ("
            "note_path TEXT PRIMARY KEY, capture_origin TEXT NOT NULL, "
            "reason TEXT NOT NULL, updated_at TEXT NOT NULL)"
        )
        columns = {
            str(row[1]) for row in connection.execute("PRAGMA table_info(pending_promotions)")
        }
        if "output_hash" not in columns:
            connection.execute(
                "ALTER TABLE pending_promotions ADD COLUMN output_hash TEXT NOT NULL DEFAULT ''"
            )
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()
    finally:
        if file_descriptor is not None:
            os.close(file_descriptor)
        os.close(directory_descriptor)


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


def record_capture_postflight_pending(
    connection: sqlite3.Connection,
    note_path: Path,
    capture_origin: CaptureOrigin,
    reason: str,
    updated_at: str,
) -> None:
    connection.execute(
        "INSERT INTO pending_capture_postflights "
        "(note_path, capture_origin, reason, updated_at) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(note_path) DO UPDATE SET "
        "capture_origin=excluded.capture_origin, reason=excluded.reason, "
        "updated_at=excluded.updated_at",
        (str(note_path), capture_origin.value, reason, updated_at),
    )


def pending_capture_postflights(
    connection: sqlite3.Connection,
) -> tuple[PendingCapturePostflight, ...]:
    rows = connection.execute(
        "SELECT note_path, capture_origin, reason, updated_at "
        "FROM pending_capture_postflights ORDER BY note_path"
    ).fetchall()
    return tuple(
        PendingCapturePostflight(
            note_path=str(row[0]),
            capture_origin=CaptureOrigin(str(row[1])),
            reason=str(row[2]),
            updated_at=str(row[3]),
        )
        for row in rows
    )


def clear_capture_postflight_pending(
    connection: sqlite3.Connection,
    note_path: Path,
) -> None:
    connection.execute("DELETE FROM pending_capture_postflights WHERE note_path = ?", (str(note_path),))


def persist_capture_postflight_pending(
    database: Path,
    note_path: Path,
    capture_origin: CaptureOrigin,
    reason: str,
    updated_at: str,
) -> None:
    with open_database(database) as connection:
        record_capture_postflight_pending(
            connection,
            note_path,
            capture_origin,
            reason,
            updated_at,
        )


def remove_capture_postflight_pending(database: Path, note_path: Path) -> None:
    with open_database(database) as connection:
        clear_capture_postflight_pending(connection, note_path)
