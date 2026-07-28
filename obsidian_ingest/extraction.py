from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from .errors import ExtractionError

TEXT_SUFFIXES: Final = frozenset({".md", ".txt", ".json", ".csv"})
TEXTUTIL_SUFFIXES: Final = frozenset({".html", ".htm", ".rtf", ".doc", ".docx", ".odt"})
NATIVE_SUFFIXES: Final = frozenset({".pdf", ".png", ".jpg", ".jpeg", ".heic", ".tif", ".tiff"})
SUPPORTED_SUFFIXES: Final = TEXT_SUFFIXES | TEXTUTIL_SUFFIXES | NATIVE_SUFFIXES
MAX_SOURCE_BYTES: Final = 50 * 1024 * 1024
NATIVE_SOURCE: Final = Path(__file__).parents[1] / "native" / "obsidian_extract.swift"


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    markdown: str
    method: str
    used_ocr: bool


def source_is_supported(source: Path) -> bool:
    return source.suffix.lower() in SUPPORTED_SUFFIXES


def extract_to_markdown(
    source: Path, output: Path, sha256: str, original_name: str | None = None
) -> ExtractionResult:
    """Convert one trusted snapshot locally and retain source provenance in Markdown."""
    suffix = source.suffix.lower()
    try:
        size = source.stat().st_size
    except OSError as error:
        raise ExtractionError("source-unavailable") from error
    if size > MAX_SOURCE_BYTES:
        raise ExtractionError("source-too-large")
    if suffix in TEXT_SUFFIXES:
        body, method, used_ocr = _read_utf8(source), "utf-8", False
    elif suffix in TEXTUTIL_SUFFIXES:
        body, method, used_ocr = _textutil(source), "textutil", False
    elif suffix in NATIVE_SUFFIXES:
        body, method, used_ocr = _native(source, output.parent / ".native")
    else:
        raise ExtractionError("unsupported-format")
    markdown = _provenance_markdown(source, sha256, body, method, used_ocr, original_name)
    try:
        output.write_text(markdown, encoding="utf-8")
    except OSError as error:
        raise ExtractionError("extraction-write-failed") from error
    return ExtractionResult(markdown, method, used_ocr)


def _read_utf8(source: Path) -> str:
    try:
        return source.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as error:
        raise ExtractionError("unreadable-text-source") from error


def _textutil(source: Path) -> str:
    try:
        completed = subprocess.run(
            ("/usr/bin/textutil", "-convert", "txt", "-stdout", str(source)),
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as error:
        raise ExtractionError("textutil-extraction-failed") from error
    if completed.returncode != 0 or not completed.stdout.strip():
        raise ExtractionError("textutil-extraction-failed")
    return completed.stdout


def _native(source: Path, build_directory: Path) -> tuple[str, str, bool]:
    helper = _native_helper(build_directory)
    try:
        completed = subprocess.run(
            (str(helper), str(source)), check=False, capture_output=True, text=True, timeout=120
        )
        payload = json.loads(completed.stdout)
        text = payload["text"]
        method = payload["method"]
        used_ocr = payload["used_ocr"]
    except (OSError, subprocess.TimeoutExpired, UnicodeError, ValueError, KeyError, TypeError) as error:
        raise ExtractionError("native-extraction-failed") from error
    if completed.returncode != 0 or not isinstance(text, str) or not text.strip():
        raise ExtractionError("native-extraction-failed")
    if not isinstance(method, str) or not isinstance(used_ocr, bool):
        raise ExtractionError("native-extraction-failed")
    return text, method, used_ocr


def _native_helper(build_directory: Path) -> Path:
    helper = build_directory / "obsidian-extract"
    if helper.is_file() and helper.stat().st_mtime_ns >= NATIVE_SOURCE.stat().st_mtime_ns:
        return helper
    compiler = shutil.which("swiftc")
    if compiler is None or not NATIVE_SOURCE.is_file():
        raise ExtractionError("native-extractor-unavailable")
    try:
        build_directory.mkdir(parents=True, exist_ok=True)
        environment = dict(os.environ)
        environment["CLANG_MODULE_CACHE_PATH"] = str(build_directory / "swift-module-cache")
        completed = subprocess.run(
            (compiler, str(NATIVE_SOURCE), "-framework", "Vision", "-framework", "PDFKit", "-framework", "AppKit", "-o", str(helper)),
            check=False,
            capture_output=True,
            env=environment,
            text=True,
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeError) as error:
        raise ExtractionError("native-extractor-build-failed") from error
    if completed.returncode != 0 or not helper.is_file():
        helper.unlink(missing_ok=True)
        raise ExtractionError("native-extractor-build-failed")
    return helper


def _provenance_markdown(
    source: Path, sha256: str, body: str, method: str, used_ocr: bool, original_name: str | None
) -> str:
    display_name = (original_name or source.name).replace('"', "'")
    source_format = source.suffix.lower().removeprefix(".") or "unknown"
    coverage = "ocr" if used_ocr else "text"
    return (
        "---\n"
        f'source_original_name: "{display_name}"\n'
        f"source_format: {source_format}\n"
        f'source_sha256: "{sha256}"\n'
        f"source_extractor: {method}\n"
        f"source_ocr: {'true' if used_ocr else 'false'}\n"
        f"content_coverage: [{coverage}]\n"
        "---\n\n"
        "# 추출 원문\n\n"
        f"{body.rstrip()}\n"
    )
