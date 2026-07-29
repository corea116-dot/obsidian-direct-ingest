from __future__ import annotations

import hashlib
import os
import re
import stat
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from .errors import SourceChangedError
from .models import IngestConfig

ALLOWED_DESTINATIONS = frozenset(
    {
        "AI 도구",
        "스킬",
        "MCP",
        "플러그인",
        "노하우",
        "에이전트",
        "개발",
        "개발/도구",
        "개발/프로젝트",
        "개발/참고자료",
        "사업",
        "일반",
    }
)
FIELD_DESTINATION = re.compile(r"^분야:([a-z0-9][a-z0-9-]{1,48})$")
SourceIdentity = tuple[int, int, int, int]


def source_hash(source: Path) -> str:
    _, digest = _source_fingerprint(source)
    return digest


def source_snapshot(source: Path, snapshot: Path) -> tuple[str, SourceIdentity]:
    data, identity = _read_source(source)
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    snapshot.write_bytes(data)
    return hashlib.sha256(data).hexdigest(), identity


def source_matches(source: Path, identity: SourceIdentity, digest: str) -> bool:
    try:
        current_identity, current_digest = _source_fingerprint(source)
    except (OSError, UnicodeError):
        return False
    return current_identity == identity and current_digest == digest


def safe_title(markdown: str, fallback: str) -> str:
    for line in markdown.splitlines():
        if line.startswith("# "):
            title = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", line[2:].strip())
            return title.strip(". ") or fallback
    return fallback


def next_path(directory: Path, stem: str, suffix: str) -> Path:
    candidate = directory / f"{stem}{suffix}"
    counter = 2
    while candidate.exists():
        candidate = directory / f"{stem}-{counter}{suffix}"
        counter += 1
    return candidate


def destination_directory(config: IngestConfig, destination: str) -> Path | None:
    if destination in ALLOWED_DESTINATIONS:
        candidate = config.vault / destination
    else:
        field = FIELD_DESTINATION.fullmatch(destination)
        if field is None:
            return None
        candidate = config.vault / field.group(1)
    return candidate if ensure_safe_directory(config, candidate) else None


def ensure_safe_directory(config: IngestConfig, directory: Path) -> bool:
    try:
        config.vault.mkdir(parents=True, exist_ok=True)
        if stat.S_ISLNK(os.lstat(config.vault).st_mode):
            return False
        relative = directory.relative_to(config.vault)
        current = config.vault
        for component in relative.parts:
            current /= component
            try:
                mode = os.lstat(current).st_mode
            except FileNotFoundError:
                current.mkdir()
                mode = os.lstat(current).st_mode
            if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
                return False
    except (OSError, ValueError):
        return False
    return True


def archive_destination(config: IngestConfig, source: Path, sha256: str) -> Path:
    if not ensure_safe_directory(config, config.archive_dir):
        raise OSError("unsafe archive directory")
    return next_path(config.archive_dir, f"{sha256[:12]}-{source.stem}", source.suffix)


def archive_source(
    source: Path,
    destination: Path,
    identity: SourceIdentity | None = None,
    digest: str | None = None,
) -> Path:
    move_no_overwrite(source, destination, identity, digest)
    return destination


def move_no_overwrite(
    source: Path,
    destination: Path,
    expected_identity: SourceIdentity | None = None,
    expected_digest: str | None = None,
) -> None:
    identity, digest = _source_fingerprint(source)
    if expected_identity is not None and identity != expected_identity:
        raise SourceChangedError("source identity changed before move")
    if expected_digest is not None and digest != expected_digest:
        raise SourceChangedError("source content changed before move")
    handoff = source.with_name(f".{source.name}.{uuid.uuid4().hex}.moving")
    handoff_created = destination_created = False
    try:
        os.rename(source, handoff)
        handoff_created = True
        if not source_matches(handoff, identity, digest):
            raise SourceChangedError("source changed during move")
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.link(handoff, destination, follow_symlinks=False)
        destination_created = True
        if not source_matches(handoff, identity, digest):
            raise SourceChangedError("source changed during move")
        handoff.unlink()
    except OSError:
        if destination_created:
            destination.unlink(missing_ok=True)
        if handoff_created:
            _restore_handoff(handoff, source)
        raise


def publish(staged: Path, destination_dir: Path, title: str) -> Path:
    flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0)
    directory_fd = os.open(destination_dir, flags)
    try:
        while True:
            destination = next_path(destination_dir, title, ".md")
            try:
                os.link(staged, destination.name, dst_dir_fd=directory_fd, follow_symlinks=False)
            except FileExistsError:
                continue
            staged.unlink()
            return destination
    finally:
        os.close(directory_fd)


def cleanup_expired(config: IngestConfig, now: datetime, trash: Path) -> tuple[Path, ...]:
    if not config.archive_dir.exists() or not ensure_safe_directory(config, config.archive_dir):
        return ()
    trash.mkdir(parents=True, exist_ok=True)
    cutoff = now - timedelta(days=config.archive_days)
    moved: list[Path] = []
    for archived in sorted(config.archive_dir.iterdir(), key=lambda path: path.name):
        try:
            modified = datetime.fromtimestamp(archived.stat(follow_symlinks=False).st_mtime, tz=now.tzinfo)
        except OSError:
            continue
        if not archived.is_file() or archived.is_symlink() or archived.name.startswith(".") or modified > cutoff:
            continue
        destination = next_path(trash, archived.stem, archived.suffix)
        try:
            move_no_overwrite(archived, destination)
        except OSError:
            continue
        moved.append(destination)
    return tuple(moved)


def _source_fingerprint(source: Path) -> tuple[SourceIdentity, str]:
    data, identity = _read_source(source)
    return identity, hashlib.sha256(data).hexdigest()


def _read_source(source: Path) -> tuple[bytes, SourceIdentity]:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(source, flags)
    try:
        before = os.fstat(fd)
        chunks: list[bytes] = []
        while chunk := os.read(fd, 1024 * 1024):
            chunks.append(chunk)
        after = os.fstat(fd)
    finally:
        os.close(fd)
    identity = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
    after_identity = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns)
    if identity != after_identity:
        raise SourceChangedError("source changed while reading")
    return b"".join(chunks), identity


def _restore_handoff(handoff: Path, source: Path) -> None:
    if not handoff.exists() or source.exists():
        return
    try:
        os.link(handoff, source, follow_symlinks=False)
    except OSError:
        return
    handoff.unlink(missing_ok=True)
