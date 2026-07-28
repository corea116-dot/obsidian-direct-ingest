from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final

MANAGED_MANIFEST_NAME: Final = ".obsidian-direct-ingest-managed.json"
MANAGED_MANIFEST_VERSION: Final = 1
type JsonValue = (
    bool | int | float | str | list[JsonValue] | dict[str, JsonValue] | None
)


@dataclass(frozen=True, slots=True)
class ManagedManifest:
    files: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class ManagedSkillReport:
    created: tuple[Path, ...] = ()
    preserved: tuple[Path, ...] = ()
    updated: tuple[Path, ...] = ()
    user_modified: tuple[Path, ...] = ()
    source_drift: tuple[Path, ...] = ()
    legacy_skill: tuple[Path, ...] = ()


@dataclass(frozen=True, slots=True)
class ManagedInstallError(Exception):
    code: str
    detail: str

    def __str__(self) -> str:
        return f"{self.code}: {self.detail}"


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _source_hashes(source: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(source.rglob("*")):
        if path.is_symlink():
            raise ManagedInstallError("skill.source-symlink", str(path))
        if path.is_file():
            hashes[path.relative_to(source).as_posix()] = _file_hash(path)
    return hashes


def _manifest_payload(manifest: ManagedManifest) -> str:
    return json.dumps(
        {
            "version": MANAGED_MANIFEST_VERSION,
            "files": dict(sorted(manifest.files.items())),
        },
        ensure_ascii=False,
        indent=2,
    ) + "\n"


def _write_manifest(path: Path, manifest: ManagedManifest) -> None:
    with path.open("w", encoding="utf-8") as manifest_file:
        _ = manifest_file.write(_manifest_payload(manifest))


def _load_manifest(path: Path) -> ManagedManifest:
    try:
        payload: JsonValue = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ManagedInstallError("skill.manifest-invalid", str(error)) from error
    if not isinstance(payload, dict):
        raise ManagedInstallError("skill.manifest-invalid", "manifest must be an object")
    files = payload.get("files")
    if payload.get("version") != MANAGED_MANIFEST_VERSION or not isinstance(files, dict):
        raise ManagedInstallError(
            "skill.manifest-invalid", "unsupported schema or version"
        )
    parsed: dict[str, str] = {}
    for relative, digest in files.items():
        if not isinstance(digest, str):
            raise ManagedInstallError(
                "skill.manifest-invalid", "files must map paths to hashes"
            )
        if (
            not relative
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
        ):
            raise ManagedInstallError("skill.manifest-invalid", relative)
        parsed[relative] = digest
    return ManagedManifest(MappingProxyType(parsed))


def _managed_target(root: Path, relative: str) -> Path:
    relative_path = Path(relative)
    if relative_path.is_absolute() or ".." in relative_path.parts:
        raise ManagedInstallError("skill.path-escape", relative)
    target = root / relative_path
    if target.is_symlink():
        raise ManagedInstallError("skill.target-symlink", str(target))
    if not target.resolve(strict=False).is_relative_to(root.resolve()):
        raise ManagedInstallError("skill.path-escape", relative)
    return target


def _install_new_skill(source: Path, destination: Path) -> ManagedSkillReport:
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, destination)
    manifest_path = destination / MANAGED_MANIFEST_NAME
    _write_manifest(manifest_path, ManagedManifest(_source_hashes(source)))
    return ManagedSkillReport(created=(destination, manifest_path))


def _inspect_managed_skill(
    source: Path,
    destination: Path,
    manifest: ManagedManifest,
) -> ManagedSkillReport:
    source_hashes = _source_hashes(source)
    preserved: list[Path] = []
    user_modified: list[Path] = []
    source_drift: list[Path] = []
    for relative, installed_hash in sorted(manifest.files.items()):
        target = _managed_target(destination, relative)
        if source_hashes.get(relative) != installed_hash:
            source_drift.append(target)
        if not target.is_file() or _file_hash(target) != installed_hash:
            user_modified.append(target)
        else:
            preserved.append(target)
    for relative in sorted(source_hashes.keys() - manifest.files.keys()):
        source_drift.append(_managed_target(destination, relative))
    return ManagedSkillReport(
        preserved=tuple(preserved),
        user_modified=tuple(user_modified),
        source_drift=tuple(source_drift),
    )


def _update_managed_skill(
    source: Path,
    destination: Path,
    manifest: ManagedManifest,
) -> ManagedSkillReport:
    inspected = _inspect_managed_skill(source, destination, manifest)
    source_hashes = _source_hashes(source)
    updated: list[Path] = []
    preserved = list(inspected.preserved)
    next_hashes = dict(manifest.files)
    modified = set(inspected.user_modified)
    for relative, installed_hash in sorted(manifest.files.items()):
        target = _managed_target(destination, relative)
        source_hash = source_hashes.get(relative)
        if target in modified or source_hash is None or source_hash == installed_hash:
            continue
        shutil.copy2(source / relative, target)
        next_hashes[relative] = source_hash
        updated.append(target)
        preserved.remove(target)
    if updated:
        _write_manifest(
            destination / MANAGED_MANIFEST_NAME,
            ManagedManifest(MappingProxyType(next_hashes)),
        )
    return ManagedSkillReport(
        preserved=tuple(preserved),
        updated=tuple(updated),
        user_modified=inspected.user_modified,
        source_drift=tuple(
            path for path in inspected.source_drift if path not in updated
        ),
    )


def install_skill(
    source: Path,
    destination: Path,
    *,
    update: bool,
) -> ManagedSkillReport:
    if destination.is_symlink():
        raise ManagedInstallError("skill.target-symlink", str(destination))
    if not destination.exists():
        return _install_new_skill(source, destination)
    if not destination.is_dir():
        raise ManagedInstallError("skill.target-invalid", str(destination))
    manifest_path = destination / MANAGED_MANIFEST_NAME
    if not manifest_path.exists():
        return ManagedSkillReport(
            preserved=(destination,),
            legacy_skill=(destination,),
        )
    if manifest_path.is_symlink():
        raise ManagedInstallError("skill.target-symlink", str(manifest_path))
    manifest = _load_manifest(manifest_path)
    if update:
        return _update_managed_skill(source, destination, manifest)
    return _inspect_managed_skill(source, destination, manifest)
