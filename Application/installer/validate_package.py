#!/usr/bin/env python3
"""Focused RF Atlas single-file installer validation. Does not install RF Atlas."""

from __future__ import annotations

import hashlib
import json
import os
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

from pack_bundle import (
    HELPER_SHA256,
    MAGIC,
    PHASE037_SHA256,
    USBIPD_SHA256,
    read_overlay,
    sha256_bytes,
    sha256_file,
)

REQUIRED_PAYLOAD = [
    "payload/RFAtlas.exe",
    "payload/Application/launcher/RFAtlas.exe",
    "payload/Application/launcher/rfatlas_hw_helper.py",
    "payload/Application/launcher/install_hw_permissions.sh",
    "payload/Application/launcher/wsl_prepare.sh",
    "payload/Application/installer/provision_wsl.sh",
    "payload/Application/installer/configure_wsl.sh",
    "payload/Application/branding/rfatlas.ico",
    "payload/Application/branding/rfatlas.png",
    "payload/Builds/Phase037/8852cu.ko",
    "payload/Builds/Phase037/kernel_release.txt",
    "payload/THIRD_PARTY.md",
    "payload/Application/rfatlas/__main__.py",
    "payload/Application/rfatlas/ui/main_window.py",
    "payload/Application/rfatlas/ui/popup_guard.py",
    "payload/Application/rfatlas/acquisition/la_capture_engine.py",
    "payload/Application/rfatlas/hardware/privilege.py",
    "payload/Application/rfatlas/hardware/radio.py",
]
FORBIDDEN_PARTS = {
    "data",
    "logs",
    "backup",
    "tests",
    "testing",
    ".venv",
    "baseline",
    "phase038",
    "rfatlas_launcher.local.json",
}
PERSONAL = (
    "locke" + "_nash",
    "Locke" + " Nash",
    "/home/" + "locke",
    "Development/" + "RFAtlas",
    "Development/" + "WRDT",
)


def pe_has_icon(path: Path) -> bool:
    data = path.read_bytes()
    if data[:2] != b"MZ":
        return False
    # PNG-compressed ICO images and the RF Atlas PNG signature are embedded by /win32icon.
    return b"\x89PNG\r\n\x1a\n" in data[: min(len(data), 2_000_000)] or b"RFATLAS1" in data[-8:]


def utf16_contains(data: bytes, text: str) -> bool:
    return text.encode("utf-16le") in data or text.encode("utf-8") in data


def extract_payload_zip(bundle_dir: Path) -> Path:
    payload_zip = bundle_dir / "payload.zip"
    expected = (bundle_dir / "payload.sha256").read_text(encoding="utf-8").strip().split()[0]
    actual = sha256_file(payload_zip)
    if actual != expected:
        raise SystemExit("payload.zip hash does not match payload.sha256")
    extract_dir = bundle_dir / "payload_extract"
    extract_dir.mkdir()
    with zipfile.ZipFile(payload_zip) as archive:
        for info in archive.infolist():
            name = info.filename.replace("\\", "/")
            if ".." in name.split("/") or name.startswith("/") or Path(name).is_absolute():
                raise SystemExit(f"unsafe payload path: {name}")
            archive.extract(info, extract_dir)
    return extract_dir


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "Release")
    setup = root / "RFAtlas-Setup.exe"
    launcher = Path(__file__).resolve().parents[1] / "launcher" / "RFAtlas.exe"
    findings: list[str] = []
    if not setup.is_file():
        print("RFAtlas-Setup.exe missing", file=sys.stderr)
        return 2

    data = setup.read_bytes()
    if data[-8:] != MAGIC:
        findings.append("setup overlay magic missing")
    try:
        bundle = read_overlay(setup)
    except ValueError as exc:
        findings.append(str(exc))
        bundle = b""

    stub_end = len(data) - 48 - len(bundle) if bundle else len(data)
    stub = data[:stub_end]
    if b"\x89PNG\r\n\x1a\n" not in stub:
        findings.append("RFAtlas-Setup.exe is missing an embedded PNG icon resource")
    if not utf16_contains(stub, "RF Atlas — Wireless & RF Diagnostics"):
        findings.append("RFAtlas-Setup.exe is missing product metadata")
    if not utf16_contains(stub, "0.45.4"):
        findings.append("RFAtlas-Setup.exe is missing version 0.45.4")
    if launcher.is_file():
        launcher_bytes = launcher.read_bytes()
        if b"\x89PNG\r\n\x1a\n" not in launcher_bytes:
            findings.append("RFAtlas.exe is missing an embedded PNG icon resource")
        if not utf16_contains(launcher_bytes, "RF Atlas — Wireless & RF Diagnostics"):
            findings.append("RFAtlas.exe is missing product metadata")
        if not utf16_contains(launcher_bytes, "0.45.4"):
            findings.append("RFAtlas.exe is missing version 0.45.4")
    else:
        findings.append("Application/launcher/RFAtlas.exe is missing")

    with tempfile.TemporaryDirectory(prefix="rfatlas-validate-") as tmp:
        tmp_path = Path(tmp)
        bundle_zip = tmp_path / "bundle.zip"
        bundle_zip.write_bytes(bundle)
        extract_dir = tmp_path / "bundle"
        extract_dir.mkdir()
        with zipfile.ZipFile(bundle_zip) as archive:
            names = archive.namelist()
            required_bundle = [
                "payload.zip",
                "payload.sha256",
                "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz",
                "usbipd-win_5.3.0_x64.msi",
                "THIRD_PARTY.md",
                "BUNDLE_MANIFEST.json",
                "BUNDLE_MANIFEST.txt",
            ]
            for name in required_bundle:
                if name not in names:
                    findings.append(f"bundle missing {name}")
            for info in archive.infolist():
                member = info.filename.replace("\\", "/")
                if ".." in member.split("/") or member.startswith("/"):
                    findings.append(f"unsafe bundle path {member}")
                archive.extract(info, extract_dir)

        manifest = json.loads((extract_dir / "BUNDLE_MANIFEST.json").read_text(encoding="utf-8"))
        for name, expected in manifest.get("files", {}).items():
            path = extract_dir / name
            if not path.is_file():
                findings.append(f"extracted bundle missing {name}")
                continue
            actual = sha256_file(path)
            if actual != expected:
                findings.append(f"hash mismatch for {name}")
        if sha256_file(extract_dir / "usbipd-win_5.3.0_x64.msi") != USBIPD_SHA256:
            findings.append("usbipd MSI hash mismatch")
        if manifest.get("phase037_sha256") != PHASE037_SHA256:
            findings.append("bundle Phase037 hash pin mismatch")
        if manifest.get("helper_sha256") != HELPER_SHA256:
            findings.append("bundle helper hash pin mismatch")
        if manifest.get("version") != "0.45.4":
            findings.append("bundle version mismatch")

        payload_root = extract_payload_zip(extract_dir)
        with zipfile.ZipFile(extract_dir / "payload.zip") as archive:
            payload_names = set(archive.namelist())
        for name in REQUIRED_PAYLOAD:
            if name not in payload_names:
                findings.append(f"payload missing {name}")
        for name in payload_names:
            parts = {part.lower() for part in name.replace("\\", "/").split("/")}
            if parts & FORBIDDEN_PARTS:
                findings.append(f"payload contains forbidden path {name}")
            lowered = name.lower()
            if lowered.endswith((".tar.gz", ".zip")) and "linux" in lowered:
                findings.append(f"payload contains a Linux distribution archive {name}")

        helper = payload_root / "payload" / "Application" / "launcher" / "rfatlas_hw_helper.py"
        module = payload_root / "payload" / "Builds" / "Phase037" / "8852cu.ko"
        if helper.is_file() and sha256_file(helper) != HELPER_SHA256:
            findings.append("staged helper hash mismatch")
        if module.is_file() and sha256_file(module) != PHASE037_SHA256:
            findings.append("staged Phase037 hash mismatch")

        checks = {
            payload_root / "payload" / "Application" / "rfatlas" / "hardware" / "radio.py": "country AU:",
            payload_root / "payload" / "Application" / "rfatlas" / "acquisition" / "la_capture_engine.py": 'LA_BB_TRIGGER_CMD = "bb lamode 1 0 0 1 400 0 0 0 7 0"',
            payload_root / "payload" / "Application" / "rfatlas" / "ui" / "main_window.py": "clear_cancel()",
            payload_root / "payload" / "Application" / "rfatlas" / "ui" / "popup_guard.py": "def detach(self)",
            payload_root / "payload" / "Application" / "rfatlas" / "hardware" / "privilege.py": "if installed_rf_atlas():",
            payload_root / "payload" / "Application" / "installer" / "provision_wsl.sh": "wireless-regdb",
        }
        for path, needle in checks.items():
            if not path.is_file() or needle not in path.read_text(encoding="utf-8", errors="replace"):
                findings.append(f"missing correction marker in {path.name}: {needle}")

        ico = payload_root / "payload" / "Application" / "branding" / "rfatlas.ico"
        if ico.is_file():
            header = ico.read_bytes()[:6]
            if header != b"\x00\x00\x01\x00\x07\x00":
                findings.append("branding ICO does not contain 7 sizes")

        for dirpath, _, filenames in os.walk(payload_root):
            for filename in filenames:
                path = Path(dirpath) / filename
                if path.suffix.lower() in {".py", ".ps1", ".sh", ".json", ".md", ".txt", ".cs"}:
                    text = path.read_text(encoding="utf-8", errors="replace")
                    for token in PERSONAL:
                        if token in text:
                            findings.append(f"{path.relative_to(payload_root)}: personal identifier")

        staged_main = payload_root / "payload" / "Application" / "rfatlas" / "ui" / "main_window.py"
        live_main = Path(__file__).resolve().parents[1] / "rfatlas" / "ui" / "main_window.py"
        if staged_main.is_file() and live_main.is_file() and sha256_file(staged_main) != sha256_file(live_main):
            findings.append("staged main_window.py does not match current source")
        staged_launcher = payload_root / "payload" / "Application" / "launcher" / "RFAtlas.exe"
        if staged_launcher.is_file() and launcher.is_file() and sha256_file(staged_launcher) != sha256_file(launcher):
            findings.append("staged RFAtlas.exe does not match the rebuilt launcher")

    sidecar = [
        root / "payload.zip",
        root / "payload.sha256",
        root / "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz",
        root / "usbipd-win_5.3.0_x64.msi",
    ]
    for path in sidecar:
        if path.exists():
            findings.append(f"sidecar distribution file remains at Release/{path.name}")

    report = {
        "result": "fail" if findings else "pass",
        "setup": str(setup),
        "setup_size": setup.stat().st_size,
        "setup_sha256": sha256_file(setup),
        "findings": findings,
    }
    (root / "PACKAGE_VALIDATION.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"package_validation={report['result']}")
    print(f"setup_size={report['setup_size']}")
    print(f"setup_sha256={report['setup_sha256']}")
    for item in findings:
        print(item)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
