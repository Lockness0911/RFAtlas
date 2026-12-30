"""Invoke the restricted RF Atlas hardware helper instead of unrestricted sudo."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

from rfatlas.data_paths import installed_rf_atlas

HELPER = Path("/usr/local/lib/rfatlas/rfatlas-hw-helper")
LEGACY_HELPER = Path("/usr/local/lib/wrdt/wrdt-hw-helper")
HELPER_SHA256 = "3fb2fccb1f47c77301eceac98307a68244a4b873ee7185c79ab94b0b32fe6569"
LEGACY_HELPER_SHA256 = "7139190fc9442c428ba9b916b4f748799e8382b4d2c71d7eb59a98cd795c7065"


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def helper_trusted(path: Path, expected_sha256: str) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    info = path.lstat()
    if info.st_uid != 0 or info.st_gid != 0:
        return False
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return False
    if not os.access(path, os.X_OK):
        return False
    return _file_sha256(path) == expected_sha256


def helper_path() -> Path:
    if helper_trusted(HELPER, HELPER_SHA256):
        return HELPER
    if installed_rf_atlas():
        return HELPER
    if helper_trusted(LEGACY_HELPER, LEGACY_HELPER_SHA256):
        return LEGACY_HELPER
    return HELPER


def privileged_argv(*args: str) -> list[str]:
    return ["sudo", "-n", str(helper_path()), *[str(arg) for arg in args]]
