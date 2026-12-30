#!/usr/bin/env python3
"""Restricted RF Atlas hardware helper. Allows only validated RF adapter operations."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

HELPER_DIR = Path("/usr/local/lib/rfatlas")
ROOT_FILE = HELPER_DIR / "rfatlas_root"
PROC_ROOT = Path("/proc/net/rtl8852cu")
MODULE_ROOT = HELPER_DIR / "modules"
ALLOWED_BUILDS = {"Baseline", "Phase037", "Phase038"}
PINNED_HASHES = {
    "Baseline": "b6dd3596feab4b2347986ae2c0c4591dd98945dbf6963fd64ec1146a49cedace",
    "Phase037": "2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78",
    "Phase038": "d4d77c7784721d91109c446e27c3d3c107925031f3a859e6dd795597312b56eb",
}


def fail(message: str, code: int = 2) -> None:
    sys.stderr.write(message + "\n")
    raise SystemExit(code)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def reject_symlink(path: Path, label: str) -> None:
    if path.is_symlink():
        fail(f"{label} must not be a symlink")


def require_root_owned(path: Path, label: str, *, writable_ok: bool = False) -> os.stat_result:
    reject_symlink(path, label)
    try:
        info = path.lstat()
    except OSError:
        fail(f"{label} is missing")
    if info.st_uid != 0 or info.st_gid != 0:
        fail(f"{label} must be owned by root")
    if not writable_ok and info.st_mode & (stat.S_IWGRP | stat.S_IWOTH | stat.S_IWUSR):
        fail(f"{label} must not be writable")
    return info


def rfatlas_root() -> Path:
    require_root_owned(ROOT_FILE, "RF Atlas root marker", writable_ok=True)
    root = Path(ROOT_FILE.read_text(encoding="utf-8").strip())
    if not root.is_absolute():
        fail("Configured RF Atlas root must be an absolute path")
    reject_symlink(root, "Configured RF Atlas root")
    if not root.is_dir():
        fail("Configured RF Atlas root is missing")
    return root.resolve()


def resolved(path: str) -> Path:
    raw = Path(path)
    if raw.is_symlink():
        fail("Refusing symlink path")
    return raw.resolve()


def allow_proc(path: str) -> Path:
    target = resolved(path)
    root = PROC_ROOT.resolve()
    if target != root and root not in target.parents:
        fail("Refusing access outside the RTL8852CU proc tree")
    if target == root or target.is_dir():
        fail("Refusing directory access in the RTL8852CU proc tree")
    return target


def allow_iface(name: str) -> str:
    if not name or "/" in name or name in {".", ".."}:
        fail("Invalid interface name")
    iface = PROC_ROOT / name
    if iface.is_symlink():
        fail("Refusing symlink interface path")
    if iface.is_dir():
        return name
    fail("Interface is not an RTL8852CU device")
    return name


def module_hash_ok(path: Path, profile: str) -> bool:
    digest = file_sha256(path)
    if digest == PINNED_HASHES.get(profile):
        return True
    sidecar = path.with_name(path.name + ".sha256")
    if sidecar.is_symlink() or not sidecar.is_file():
        return False
    info = sidecar.lstat()
    if info.st_uid != 0 or info.st_gid != 0 or info.st_mode & 0o022:
        return False
    expected = sidecar.read_text(encoding="utf-8").strip().split()[0]
    return bool(expected) and digest == expected


def allow_module(path: str) -> Path:
    raw = Path(path)
    if not raw.is_absolute():
        fail("Trusted driver module path must be absolute")
    reject_symlink(HELPER_DIR, "RF Atlas helper directory")
    reject_symlink(MODULE_ROOT, "Trusted module directory")
    reject_symlink(raw, "Trusted driver module")
    if raw.parent.is_symlink() or raw.parent.parent.is_symlink():
        fail("Trusted driver directory must not be a symlink")
    target = raw.resolve()
    root = MODULE_ROOT.resolve()
    if (
        target.name != "8852cu.ko"
        or target.parent.parent != root
        or target.parent.name not in ALLOWED_BUILDS
    ):
        fail("Refusing to load a module outside the trusted RF Atlas driver directory")
    if not target.is_file() or target.is_symlink():
        fail("Trusted driver module is missing")
    require_root_owned(target.parent, "Trusted driver profile directory", writable_ok=True)
    require_root_owned(target, "Trusted driver module")
    if not module_hash_ok(target, target.parent.name):
        fail("Trusted driver module hash is not recognised")
    return target


def run(argv: list[str]) -> None:
    os.execv(argv[0], argv)


UDEV_RULE = Path("/etc/udev/rules.d/50-firmware.rules")
UDEV_RULE_TEXT = """# RF Atlas: keep Ubuntu firmware-load abort for unrelated firmware.
# WSL direct firmware lookup uses the init mount namespace and cannot see
# distribution regulatory.db files, so those two names must use sysfs fallback.
SUBSYSTEM=="firmware", ACTION=="add", ENV{FIRMWARE}=="regulatory.db", GOTO="rfatlas_firmware_end"
SUBSYSTEM=="firmware", ACTION=="add", ENV{FIRMWARE}=="regulatory.db.p7s", GOTO="rfatlas_firmware_end"
SUBSYSTEM=="firmware", ACTION=="add", ATTR{loading}="-1"
LABEL="rfatlas_firmware_end"
"""
REGDB_NAMES = ("regulatory.db", "regulatory.db.p7s")


def iw_reg_get() -> str:
    result = subprocess.run(
        ["/usr/sbin/iw", "reg", "get"],
        check=False,
        capture_output=True,
        text=True,
        timeout=8,
    )
    if result.returncode != 0:
        fail(result.stderr.strip() or "iw reg get failed")
    return result.stdout


def regulatory_files() -> dict[str, Path]:
    found: dict[str, Path] = {}
    for name in REGDB_NAMES:
        for base in (Path("/lib/firmware"), Path("/usr/lib/firmware")):
            candidate = base / name
            if candidate.is_file() and not candidate.is_symlink():
                found[name] = candidate
                break
        if name not in found:
            fail("Wireless regulatory database is missing")
    return found


def install_regulatory_udev_rule() -> None:
    UDEV_RULE.parent.mkdir(parents=True, exist_ok=True)
    current = UDEV_RULE.read_text(encoding="utf-8") if UDEV_RULE.is_file() else ""
    if current != UDEV_RULE_TEXT:
        UDEV_RULE.write_text(UDEV_RULE_TEXT, encoding="utf-8")
        os.chown(UDEV_RULE, 0, 0)
        os.chmod(UDEV_RULE, 0o644)
        subprocess.run(["/usr/bin/udevadm", "control", "--reload"], check=False, timeout=8)


def enable_firmware_fallback() -> None:
    path = Path("/proc/sys/kernel/firmware_config/force_sysfs_fallback")
    if not path.is_file():
        fail("Kernel firmware sysfs fallback is unavailable")
    path.write_text("1\n", encoding="utf-8")


def feed_regulatory_firmware(files: dict[str, Path], stop: threading.Event) -> None:
    fed: set[str] = set()
    while not stop.is_set():
        for name, source in files.items():
            if name in fed:
                continue
            for base in (
                Path("/sys/class/firmware") / name,
                Path("/sys/devices/faux/regulatory/firmware") / name,
            ):
                loading = base / "loading"
                data = base / "data"
                if not loading.is_file() or not data.is_file():
                    continue
                try:
                    loading.write_text("1\n", encoding="utf-8")
                    data.write_bytes(source.read_bytes())
                    loading.write_text("0\n", encoding="utf-8")
                    fed.add(name)
                except OSError:
                    continue
        time.sleep(0.02)


def ensure_regulatory_au() -> None:
    if "country AU:" in iw_reg_get():
        sys.stdout.write("regulatory=AU\n")
        return
    files = regulatory_files()
    install_regulatory_udev_rule()
    enable_firmware_fallback()
    stop = threading.Event()
    feeder = threading.Thread(target=feed_regulatory_firmware, args=(files, stop), daemon=True)
    feeder.start()
    try:
        reload = subprocess.run(
            ["/usr/sbin/iw", "reg", "reload"],
            check=False,
            capture_output=True,
            text=True,
            timeout=15,
        )
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            if "country AU:" in iw_reg_get():
                break
            set_au = subprocess.run(
                ["/usr/sbin/iw", "reg", "set", "AU"],
                check=False,
                capture_output=True,
                text=True,
                timeout=8,
            )
            if set_au.returncode != 0 and reload.returncode != 0:
                time.sleep(0.2)
                continue
            time.sleep(0.2)
    finally:
        stop.set()
        feeder.join(timeout=1.0)
    if "country AU:" not in iw_reg_get():
        fail("Australian regulatory configuration missing")
    sys.stdout.write("regulatory=AU\n")


def main(argv: list[str]) -> None:
    if os.geteuid() != 0:
        fail("Hardware helper must run as root")
    if not argv:
        fail("Missing helper command")
    cmd = argv[0]
    args = argv[1:]
    if cmd == "ping":
        sys.stdout.write("ok\n")
        return
    if cmd == "cat" and len(args) == 1:
        run(["/usr/bin/cat", str(allow_proc(args[0]))])
    if cmd == "tee" and len(args) == 1:
        run(["/usr/bin/tee", str(allow_proc(args[0]))])
    if cmd == "iw" and args == ["list"]:
        run(["/usr/sbin/iw", "list"])
    if cmd == "iw" and args == ["reg", "get"]:
        run(["/usr/sbin/iw", "reg", "get"])
    if cmd == "regulatory-au" and args == []:
        ensure_regulatory_au()
        return
    if cmd == "iw" and len(args) == 3 and args[0] == "dev" and args[2] in {"info", "link"}:
        allow_iface(args[1])
        run(["/usr/sbin/iw", "dev", args[1], args[2]])
    if cmd == "ip" and len(args) == 4 and args[0] == "link" and args[1] == "set" and args[3] in {"up", "down"}:
        allow_iface(args[2])
        run(["/usr/sbin/ip", "link", "set", args[2], args[3]])
    if cmd == "insmod" and len(args) == 1:
        run(["/usr/sbin/insmod", str(allow_module(args[0]))])
    if cmd == "rmmod" and args == ["8852cu"]:
        run(["/usr/sbin/rmmod", "8852cu"])
    if cmd == "udevadm" and args == ["settle"]:
        run(["/usr/bin/udevadm", "settle"])
    if cmd == "dmesg" and args == []:
        run(["/usr/bin/dmesg"])
    if cmd == "dmesg" and args == ["-C"]:
        run(["/usr/bin/dmesg", "-C"])
    if cmd == "dmesg" and args == ["-W"]:
        run(["/usr/bin/stdbuf", "-oL", "/usr/bin/dmesg", "-W"])
    fail("Unsupported hardware helper command")


if __name__ == "__main__":
    main(sys.argv[1:])
