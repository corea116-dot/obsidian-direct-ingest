from __future__ import annotations

import fcntl
import os
import re
import stat
from collections.abc import Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Final

from .launch_agent import DIRECTORY_FLAGS, HealthLogPathError, prepare_health_log_directory

OPERATIONAL_LOG_NAMES: Final = (
    "watcher.out.log",
    "watcher.err.log",
    "event-watcher.out.log",
    "event-watcher.err.log",
    "knowledge-health.out.log",
    "knowledge-health.err.log",
)
PRIVATE_STATE_PATTERN: Final = re.compile(
    r"^(?:scan\.lock|state\.sqlite3(?:-(?:wal|shm|journal))?)$"
)
ARCHIVE_PATTERN: Final = re.compile(r"^.+\.log\.\d{8}T\d{6}Z(?:\.\d+)?$")
READ_WRITE_FLAGS: Final = os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC
CREATE_FLAGS: Final = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC


class OperationalLogPathError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class OperationalLogPolicy:
    max_bytes: int = 5 * 1024 * 1024
    retained_archives: int = 3


DEFAULT_POLICY: Final = OperationalLogPolicy()


@dataclass(frozen=True, slots=True)
class OperationalLogMaintenance:
    rotated: tuple[Path, ...]
    removed: tuple[Path, ...]


def maintain_operational_logs(
    vault: Path,
    now: datetime,
    policy: OperationalLogPolicy = DEFAULT_POLICY,
) -> OperationalLogMaintenance:
    if policy.max_bytes < 1 or policy.retained_archives < 1:
        raise ValueError("operational log policy values must be positive")
    rotated: list[Path] = []
    removed: list[Path] = []
    try:
        prepare_health_log_directory(vault)
        _harden_private_state_files(vault)
        with _open_logs_directory(vault) as logs_descriptor:
            for filename in OPERATIONAL_LOG_NAMES:
                if _rotate_one(logs_descriptor, filename, now, policy.max_bytes):
                    rotated.append(_relative(filename))
                removed.extend(
                    _prune_archives(
                        logs_descriptor,
                        filename,
                        policy.retained_archives,
                    )
                )
    except (HealthLogPathError, OSError) as error:
        raise OperationalLogPathError("operational log path is unsafe") from error
    return OperationalLogMaintenance(tuple(sorted(rotated)), tuple(sorted(removed)))


def _harden_private_state_files(vault: Path) -> None:
    vault_descriptor = os.open(vault, DIRECTORY_FLAGS)
    state_descriptor: int | None = None
    try:
        state_descriptor = os.open(".obsidian-ingest", DIRECTORY_FLAGS, dir_fd=vault_descriptor)
        for filename in os.listdir(state_descriptor):
            if PRIVATE_STATE_PATTERN.fullmatch(filename) is None:
                continue
            metadata = os.stat(filename, dir_fd=state_descriptor, follow_symlinks=False)
            if not stat.S_ISREG(metadata.st_mode):
                continue
            descriptor = os.open(filename, READ_WRITE_FLAGS, dir_fd=state_descriptor)
            try:
                os.fchmod(descriptor, 0o600)
            finally:
                os.close(descriptor)
    finally:
        if state_descriptor is not None:
            os.close(state_descriptor)
        os.close(vault_descriptor)


def _rotate_one(directory: int, filename: str, now: datetime, max_bytes: int) -> bool:
    try:
        metadata = os.stat(filename, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(metadata.st_mode):
        return False
    source = os.open(filename, READ_WRITE_FLAGS, dir_fd=directory)
    archive: int | None = None
    archive_name = ""
    try:
        os.fchmod(source, 0o600)
        if os.fstat(source).st_size <= max_bytes:
            return False
        fcntl.flock(source, fcntl.LOCK_EX)
        archive_name, archive = _create_archive(directory, filename, now)
        os.lseek(source, 0, os.SEEK_SET)
        while chunk := os.read(source, 64 * 1024):
            _write_all(archive, chunk)
        os.fsync(archive)
        os.ftruncate(source, 0)
        os.lseek(source, 0, os.SEEK_SET)
        return True
    except Exception:
        if archive_name:
            with suppress(FileNotFoundError):
                os.unlink(archive_name, dir_fd=directory)
        raise
    finally:
        if archive is not None:
            os.close(archive)
        try:
            fcntl.flock(source, fcntl.LOCK_UN)
        finally:
            os.close(source)


def _create_archive(directory: int, filename: str, now: datetime) -> tuple[str, int]:
    timestamp = now.strftime("%Y%m%dT%H%M%SZ")
    suffix = 0
    while True:
        extra = "" if suffix == 0 else f".{suffix}"
        archive_name = f"{filename}.{timestamp}{extra}"
        try:
            descriptor = os.open(
                archive_name,
                CREATE_FLAGS,
                mode=0o600,
                dir_fd=directory,
            )
            os.fchmod(descriptor, 0o600)
            return archive_name, descriptor
        except FileExistsError:
            suffix += 1


def _prune_archives(
    directory: int,
    filename: str,
    retained_archives: int,
) -> list[Path]:
    prefix = f"{filename}."
    archives: list[str] = []
    for candidate in os.listdir(directory):
        if not candidate.startswith(prefix) or ARCHIVE_PATTERN.fullmatch(candidate) is None:
            continue
        metadata = os.stat(candidate, dir_fd=directory, follow_symlinks=False)
        if not stat.S_ISREG(metadata.st_mode):
            continue
        descriptor = os.open(candidate, READ_WRITE_FLAGS, dir_fd=directory)
        try:
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        archives.append(candidate)
    removed: list[Path] = []
    for candidate in sorted(archives)[:-retained_archives]:
        os.unlink(candidate, dir_fd=directory)
        removed.append(_relative(candidate))
    return removed


def _write_all(descriptor: int, data: bytes) -> None:
    offset = 0
    while offset < len(data):
        offset += os.write(descriptor, data[offset:])


def _relative(filename: str) -> Path:
    return Path(".obsidian-ingest/logs") / filename


@contextmanager
def _open_logs_directory(vault: Path) -> Generator[int]:
    vault_descriptor = os.open(vault, DIRECTORY_FLAGS)
    state_descriptor: int | None = None
    logs_descriptor: int | None = None
    try:
        state_descriptor = os.open(".obsidian-ingest", DIRECTORY_FLAGS, dir_fd=vault_descriptor)
        logs_descriptor = os.open("logs", DIRECTORY_FLAGS, dir_fd=state_descriptor)
        yield logs_descriptor
    finally:
        if logs_descriptor is not None:
            os.close(logs_descriptor)
        if state_descriptor is not None:
            os.close(state_descriptor)
        os.close(vault_descriptor)
