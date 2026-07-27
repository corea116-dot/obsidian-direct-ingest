from __future__ import annotations

import ctypes
import errno
import fcntl
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Final

from .errors import FieldIndexError
from .file_safety import FIELD_DESTINATION
from .models import IngestConfig

AT_FDCWD: Final = -2
RENAME_SWAP: Final = 0x00000002


def insert_table_row(text: str, heading: str, row: str) -> str:
    section_start = text.find(heading)
    if section_start < 0:
        raise FieldIndexError(f"missing required section: {heading}")
    table_start = text.find("\n|", section_start)
    separator_end = text.find("\n", text.find("\n", table_start + 1) + 1)
    if table_start < 0 or separator_end < 0:
        raise FieldIndexError(f"missing required table: {heading}")
    return text[: separator_end + 1] + row + "\n" + text[separator_end + 1 :]


def insert_section_entry(text: str, heading: str, entry: str) -> str:
    section_start = text.find(heading)
    if section_start < 0:
        raise FieldIndexError(f"missing required section: {heading}")
    content_start = text.find("\n", section_start) + 1
    while content_start < len(text) and text[content_start] == "\n":
        content_start += 1
    return text[:content_start] + entry + "\n\n" + text[content_start:]


def safe_write_text(path: Path, original: str, updated: str) -> bool:
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.pending")
    temporary_is_candidate = False
    try:
        with path.open("r+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            initial = handle.read()
            if initial != original:
                return False
            fingerprint = os.fstat(handle.fileno())
            with temporary.open("x", encoding="utf-8") as staged:
                staged.write(updated)
                staged.flush()
                os.fsync(staged.fileno())
            temporary_is_candidate = True
            candidate_fingerprint = os.stat(temporary, follow_symlinks=False)
            handle.seek(0)
            current = handle.read()
            final_fingerprint = os.fstat(handle.fileno())
            if current != original or _fingerprint(final_fingerprint) != _fingerprint(fingerprint):
                temporary.unlink(missing_ok=True)
                return False
            swap_paths(path, temporary)
            temporary_is_candidate = False
            if _matches_snapshot(temporary, original, fingerprint):
                if _matches_snapshot(path, updated, candidate_fingerprint):
                    temporary.unlink(missing_ok=True)
                    return True
                temporary.unlink(missing_ok=True)
                return False
            if not _matches_snapshot(path, updated, candidate_fingerprint):
                return False
            swap_paths(path, temporary)
            if _matches_snapshot(temporary, updated, candidate_fingerprint):
                temporary.unlink(missing_ok=True)
            return False
    except (OSError, UnicodeError):
        if temporary_is_candidate:
            temporary.unlink(missing_ok=True)
        return False


def swap_paths(first: Path, second: Path) -> None:
    if sys.platform != "darwin":
        raise OSError(errno.ENOTSUP, "atomic path swapping requires macOS")
    library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    try:
        rename = library.renameatx_np
    except AttributeError as error:
        raise OSError(errno.ENOTSUP, "atomic path swapping is unavailable") from error
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    result = rename(AT_FDCWD, os.fsencode(first), AT_FDCWD, os.fsencode(second), RENAME_SWAP)
    if result != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(first))


def ensure_new_field(
    config: IngestConfig, destination: str, markdown: str, note_link: str | None
) -> bool:
    field = FIELD_DESTINATION.fullmatch(destination)
    if field is None:
        return True
    slug = field.group(1)
    required = (
        f"domain: {slug}",
        f"domain_candidate: {slug}",
        "domain_candidate_status: auto-created",
    )
    if not all(value in markdown for value in required):
        return False
    try:
        directory = config.vault / slug
        directory.mkdir(parents=True, exist_ok=True)
        hub = directory / f"{slug} 지식 허브.md"
        if not hub.exists():
            template = (config.vault / "템플릿" / "분야 지식 허브 템플릿.md").read_text(
                encoding="utf-8"
            )
            try:
                with hub.open("x", encoding="utf-8") as handle:
                    handle.write(
                        template.replace("{{domain_slug}}", slug)
                        .replace("{{domain_name}}", slug)
                        .replace("{{date:YYYY-MM-DD}}", datetime.now().date().isoformat())
                    )
            except FileExistsError:
                if not hub.is_file():
                    return False
        root = config.vault / "지식 허브.md"
        root_text = root.read_text(encoding="utf-8")
        if f"| {slug} |" not in root_text and not safe_write_text(
            root,
            root_text,
            insert_table_row(
                root_text,
                "## 분야별 입구",
                f"| {slug} | 자동 생성 분야 | [[{slug} 지식 허브]] |",
            ),
        ):
            return False
        register = config.vault / "지식 시스템" / "신규 분야 후보.md"
        register_text = register.read_text(encoding="utf-8")
        marker = f"### {slug} (`{slug}`)"
        if marker not in register_text and note_link is not None:
            entry = (
                f"{marker}\n\n- 상태: `auto-created`\n- 신뢰도: `high`\n"
                f"- 연결된 후보 노트: [[{note_link}]]"
            )
            if not safe_write_text(
                register, register_text, insert_section_entry(register_text, "## 결정 완료 후보", entry)
            ):
                return False
        rules = config.vault / "지식 시스템" / "폴더 및 분류 규칙.md"
        rules_text = rules.read_text(encoding="utf-8")
        if f"## 자동 생성 분야: {slug}" not in rules_text and not safe_write_text(
            rules,
            rules_text,
            rules_text
            + f"\n## 자동 생성 분야: {slug}\n\n- 폴더: `{slug}/`\n- 허브: [[{slug} 지식 허브]]\n",
        ):
            return False
        changes = config.vault / "지식 시스템" / "지식 시스템 변경 기록.md"
        changes_text = changes.read_text(encoding="utf-8")
        marker = f"자동 생성 분야 `{slug}`"
        if marker not in changes_text and not safe_write_text(
            changes,
            changes_text,
            changes_text
            + f"\n- {datetime.now().date().isoformat()}: {marker}; 폴더·허브·분류 규칙·후보 기록을 생성.\n",
        ):
            return False
    except (FieldIndexError, OSError, UnicodeError):
        return False
    return True


def _fingerprint(value: os.stat_result) -> tuple[int, int, int, int]:
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns


def _matches_snapshot(path: Path, text: str, fingerprint: os.stat_result) -> bool:
    try:
        return path.read_text(encoding="utf-8") == text and _fingerprint(
            os.stat(path, follow_symlinks=False)
        ) == _fingerprint(fingerprint)
    except (OSError, UnicodeError):
        return False
