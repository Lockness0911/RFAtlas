"""Root-owned RTL8852CU modules used for privileged loading."""

from __future__ import annotations

import hashlib
from pathlib import Path

from rfatlas.data_paths import installed_rf_atlas

TRUSTED_MODULE_ROOT = Path("/usr/local/lib/rfatlas/modules")
LEGACY_TRUSTED_MODULE_ROOT = Path("/usr/local/lib/wrdt/modules")
PHASE037_MODULE = TRUSTED_MODULE_ROOT / "Phase037" / "8852cu.ko"
LEGACY_PHASE037_MODULE = LEGACY_TRUSTED_MODULE_ROOT / "Phase037" / "8852cu.ko"
PHASE037_SHA256 = "2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78"


def trusted_module_path(profile: str = "Phase037") -> Path:
    current = TRUSTED_MODULE_ROOT / profile / "8852cu.ko"
    if current.is_file():
        return current
    if installed_rf_atlas():
        return current
    legacy = LEGACY_TRUSTED_MODULE_ROOT / profile / "8852cu.ko"
    if legacy.is_file() and trusted_phase037_hash_ok(legacy):
        info = legacy.lstat()
        if (
            not legacy.is_symlink()
            and info.st_uid == 0
            and info.st_gid == 0
            and not (info.st_mode & 0o022)
        ):
            return legacy
    return current


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def trusted_phase037_hash_ok(path: Path) -> bool:
    digest = _file_sha256(path)
    if digest == PHASE037_SHA256:
        return True
    sidecar = path.with_name(path.name + ".sha256")
    if sidecar.is_symlink() or not sidecar.is_file():
        return False
    info = sidecar.lstat()
    if info.st_uid != 0 or info.st_gid != 0 or info.st_mode & 0o022:
        return False
    expected = sidecar.read_text(encoding="utf-8").strip().split()[0]
    return bool(expected) and digest == expected


def require_trusted_phase037() -> Path:
    path = trusted_module_path("Phase037")
    if path.is_symlink() or not path.is_file():
        raise FileNotFoundError(
            "Trusted Phase037 driver module is not installed. "
            "Start RF Atlas from the installed launcher or install hardware permissions."
        )
    info = path.lstat()
    if info.st_uid != 0 or info.st_mode & 0o022:
        raise PermissionError("Trusted Phase037 driver module must be root-owned and not writable")
    if not trusted_phase037_hash_ok(path):
        raise PermissionError("Trusted Phase037 driver module hash is not recognised")
    return path
