"""Safe ZIP helpers for RF Atlas portable archives."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any, Iterable

ARCHIVE_FORMAT = "rfatlas-archive"
LEGACY_ARCHIVE_FORMAT = "wrdt-archive"
ARCHIVE_META_NAMES = ("rfatlas_archive.json", "wrdt_archive.json")
ARCHIVE_VERSION = 1
MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
MAX_EXTRACT_BYTES = 1024 * 1024 * 1024
SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")


def safe_id(value: str, *, label: str = "identifier") -> str:
    text = str(value or "").strip()
    if not SAFE_ID.fullmatch(text):
        raise ValueError(f"Unsafe {label}: {value}")
    return text


def write_manifest(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    data = {
        "format": ARCHIVE_FORMAT,
        "format_version": ARCHIVE_VERSION,
        "kind": kind,
    }
    data.update(payload)
    return data


def archive_meta_name(names: list[str] | tuple[str, ...]) -> str | None:
    present = {str(name).replace("\\", "/").rstrip("/") for name in names}
    for candidate in ARCHIVE_META_NAMES:
        if candidate in present:
            return candidate
    return None


def archive_meta_path(root: Path) -> Path | None:
    for candidate in ARCHIVE_META_NAMES:
        path = Path(root) / candidate
        if path.is_file():
            return path
    return None


def read_archive_kind(source_zip: Path) -> str | None:
    inspect_zip(source_zip)
    with zipfile.ZipFile(source_zip) as zf:
        meta_name = archive_meta_name(zf.namelist())
        if not meta_name:
            return None
        raw = zf.read(meta_name)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Malformed JSON: {meta_name}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Malformed JSON object: {meta_name}")
    kind = data.get("kind")
    return str(kind) if kind else None


def read_manifest(data: dict[str, Any], *, expected_kind: str) -> dict[str, Any]:
    if data.get("format") not in {ARCHIVE_FORMAT, LEGACY_ARCHIVE_FORMAT}:
        raise ValueError("Archive is not an RF Atlas portable archive")
    if int(data.get("format_version") or 0) != ARCHIVE_VERSION:
        raise ValueError("Unsupported RF Atlas archive version")
    if data.get("kind") != expected_kind:
        raise ValueError(f"Archive kind is {data.get('kind')!r}, expected {expected_kind!r}")
    return data


def zip_member_is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0xFFFF
    return (mode & 0o170000) == 0o120000


def safe_zip_member(info: zipfile.ZipInfo) -> tuple[str, bool]:
    if zip_member_is_symlink(info):
        raise ValueError(f"Archive contains a symlink: {info.filename}")
    name = info.filename.replace("\\", "/")
    if not name or name.startswith("/") or name.startswith("../") or "/../" in f"/{name}/":
        raise ValueError(f"Unsafe archive path: {info.filename}")
    if re.match(r"^[A-Za-z]:", name):
        raise ValueError(f"Unsafe archive path: {info.filename}")
    parts = [part for part in name.split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        raise ValueError(f"Unsafe archive path: {info.filename}")
    normalised = "/".join(parts)
    is_dir = name.endswith("/") or info.is_dir()
    if is_dir and normalised:
        normalised += "/"
    return normalised, is_dir


def confined_path(root: Path, *parts: str) -> Path:
    root_resolved = Path(root).resolve()
    target = root_resolved.joinpath(*parts).resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise ValueError("Archive path escaped the import directory")
    return target


def inspect_zip(source_zip: Path) -> list[tuple[zipfile.ZipInfo, str, bool]]:
    source_zip = Path(source_zip)
    if not source_zip.is_file():
        raise FileNotFoundError(f"Archive not found: {source_zip}")
    if source_zip.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Archive is larger than 512 MB")
    try:
        zf = zipfile.ZipFile(source_zip)
    except zipfile.BadZipFile as exc:
        raise ValueError("Archive is not a valid ZIP file") from exc
    with zf:
        members = []
        seen: set[str] = set()
        total = 0
        for info in zf.infolist():
            name, is_dir = safe_zip_member(info)
            key = name.rstrip("/")
            if key:
                if key in seen:
                    raise ValueError(f"Archive contains a duplicate member: {info.filename}")
                seen.add(key)
            if not is_dir:
                total += int(info.file_size or 0)
                if total > MAX_EXTRACT_BYTES:
                    raise ValueError("Archive expands beyond 1 GB")
            members.append((info, name, is_dir))
        return members


def extract_zip(source_zip: Path, dest: Path) -> list[str]:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    extracted = 0
    seen: set[str] = set()
    with zipfile.ZipFile(source_zip) as zf:
        for info in zf.infolist():
            name, is_dir = safe_zip_member(info)
            if not name:
                continue
            key = name.rstrip("/")
            if key in seen:
                raise ValueError(f"Archive contains a duplicate member: {info.filename}")
            seen.add(key)
            target = confined_path(dest, *Path(name.rstrip("/")).parts) if name.rstrip("/") else dest.resolve()
            dest_resolved = dest.resolve()
            if target != dest_resolved and not str(target).startswith(str(dest_resolved) + os.sep):
                raise ValueError(f"Archive member escaped the import directory: {info.filename}")
            if is_dir:
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as out:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    extracted += len(chunk)
                    if extracted > MAX_EXTRACT_BYTES:
                        raise ValueError("Archive expands beyond 1 GB")
                    out.write(chunk)
            names.append(name.rstrip("/"))
    return names


def add_tree(zf: zipfile.ZipFile, root: Path, prefix: str) -> None:
    root = Path(root)
    for path in sorted(root.rglob("*")):
        if path.is_file():
            zf.write(path, f"{prefix.rstrip('/')}/{path.relative_to(root).as_posix()}")


def write_zip(dest_zip: Path, files: dict[str, bytes | Path], trees: Iterable[tuple[Path, str]] = ()) -> Path:
    dest_zip = Path(dest_zip)
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, value in files.items():
            if isinstance(value, Path):
                zf.write(value, name)
            else:
                zf.writestr(name, value)
        for root, prefix in trees:
            add_tree(zf, root, prefix)
    return dest_zip


def load_json_file(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"Malformed JSON: {path.name}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Malformed JSON object: {path.name}")
    return data


def temporary_extract(source_zip: Path) -> tuple[Path, list[str]]:
    inspect_zip(source_zip)
    tmp = Path(tempfile.mkdtemp(prefix="rfatlas_archive_"))
    try:
        names = extract_zip(source_zip, tmp)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return tmp, names
