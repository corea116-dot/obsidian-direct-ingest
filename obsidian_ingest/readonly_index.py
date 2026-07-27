from __future__ import annotations

import os
import sqlite3
import stat
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Final, override

from .errors import IndexUnavailableError
from .index_db import SCHEMA_VERSION

STATE_DIRECTORY: Final = ".obsidian-ingest"
DATABASE_NAME: Final = "state.sqlite3"
SIDECAR_NAMES: Final = tuple(
    f"{DATABASE_NAME}{suffix}" for suffix in ("-wal", "-shm", "-journal")
)
DIRECTORY_FLAGS: Final = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS: Final = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC


@dataclass(frozen=True, slots=True)
class UnsafeIndexError(Exception):
    reason: str

    @override
    def __str__(self) -> str:
        return self.reason


def _open_root(vault: Path) -> int:
    try:
        expected = vault.lstat()
    except FileNotFoundError as error:
        raise IndexUnavailableError("index-missing") from error
    if not stat.S_ISDIR(expected.st_mode):
        raise UnsafeIndexError("unsafe-vault")
    try:
        descriptor = os.open(vault, DIRECTORY_FLAGS)
    except OSError as error:
        raise UnsafeIndexError("unsafe-vault") from error
    try:
        actual = os.fstat(descriptor)
    except OSError as error:
        os.close(descriptor)
        raise UnsafeIndexError("vault-validation-failed") from error
    if (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino):
        os.close(descriptor)
        raise UnsafeIndexError("vault-replaced")
    return descriptor


def _open_component(
    parent: int,
    name: str,
    flags: int,
    expected_type: int,
) -> int:
    try:
        expected = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError as error:
        raise IndexUnavailableError("index-missing") from error
    if stat.S_IFMT(expected.st_mode) != expected_type:
        raise UnsafeIndexError("unsafe-index-path")
    try:
        descriptor = os.open(name, flags, dir_fd=parent)
    except OSError as error:
        raise UnsafeIndexError("index-path-replaced") from error
    try:
        actual = os.fstat(descriptor)
    except OSError as error:
        os.close(descriptor)
        raise UnsafeIndexError("index-validation-failed") from error
    if (expected.st_dev, expected.st_ino) != (actual.st_dev, actual.st_ino):
        os.close(descriptor)
        raise UnsafeIndexError("index-path-replaced")
    return descriptor


def _reject_sidecars(state_descriptor: int) -> None:
    for name in SIDECAR_NAMES:
        try:
            os.stat(name, dir_fd=state_descriptor, follow_symlinks=False)
        except FileNotFoundError:
            continue
        raise UnsafeIndexError("active-index-sidecar")


def _connect_descriptor(database_descriptor: int) -> sqlite3.Connection:
    uri = f"file:/dev/fd/{database_descriptor}?mode=ro&immutable=1"
    connection: sqlite3.Connection | None = None
    try:
        connection = sqlite3.connect(uri, uri=True)
        connection.execute("PRAGMA query_only = ON")
        row = connection.execute(
            "SELECT value FROM index_state WHERE key='schema_version'"
        ).fetchone()
    except sqlite3.Error as error:
        if connection is not None:
            connection.close()
        raise IndexUnavailableError("index-unavailable") from error
    if row != (SCHEMA_VERSION,):
        connection.close()
        raise UnsafeIndexError("index-schema-mismatch")
    return connection


@contextmanager
def open_readonly_index(vault: Path) -> Generator[sqlite3.Connection]:
    """Yield the validated immutable index while its no-follow descriptor remains open."""
    root_descriptor = _open_root(vault)
    state_descriptor: int | None = None
    database_descriptor: int | None = None
    connection: sqlite3.Connection | None = None
    try:
        state_descriptor = _open_component(
            root_descriptor,
            STATE_DIRECTORY,
            DIRECTORY_FLAGS,
            stat.S_IFDIR,
        )
        database_descriptor = _open_component(
            state_descriptor,
            DATABASE_NAME,
            FILE_FLAGS,
            stat.S_IFREG,
        )
        _reject_sidecars(state_descriptor)
        connection = _connect_descriptor(database_descriptor)
        yield connection
    finally:
        if connection is not None:
            connection.close()
        if database_descriptor is not None:
            os.close(database_descriptor)
        if state_descriptor is not None:
            os.close(state_descriptor)
        os.close(root_descriptor)
