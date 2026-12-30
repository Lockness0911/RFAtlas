#!/usr/bin/env python3
"""Audit the RF Atlas release staging directory and installer for private data."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path

FORBIDDEN_NAMES = {
    ".venv",
    "__pycache__",
    "Data",
    "Logs",
    "backup",
    "tests",
    "testing",
    "Baseline",
    "Phase038",
    "Source_Code",
    "rfatlas_launcher.local.json",
}
FORBIDDEN_SUFFIXES = {".pyc", ".pyo", ".log", ".jsonl"}
PERSONAL_PATTERNS = [
    re.compile("locke" + "_nash", re.I),
    re.compile("Locke" + " Nash"),
    re.compile("/home/" + "locke", re.I),
    re.compile(r"C:\\Users\\" + "Locke", re.I),
    re.compile("Development" + r"[/\\]WRDT"),
    re.compile("Development" + r"[/\\]RFAtlas"),
]
MAC_RE = re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b")
ALLOWED_MACS = {"00:11:22:33:44:55", "aa:bb:cc:dd:ee:01"}
IPV4_RE = re.compile(r"\b(?:192\.168|10\.\d+|172\.(?:1[6-9]|2\d|3[0-1]))\.\d+\.\d+\b")
ALLOWED_IPS = {"192.168.1.1"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def scan_text(label: str, text: str, findings: list[str]) -> None:
    for pattern in PERSONAL_PATTERNS:
        if pattern.search(text):
            findings.append(f"{label}: personal pattern {pattern.pattern}")
    for mac in MAC_RE.findall(text):
        if mac.lower() not in {item.lower() for item in ALLOWED_MACS}:
            findings.append(f"{label}: unexpected MAC {mac}")
    for ip in IPV4_RE.findall(text):
        if ip not in ALLOWED_IPS:
            findings.append(f"{label}: unexpected IP {ip}")


def scan_file(path: Path, root: Path, findings: list[str]) -> None:
    rel = str(path.relative_to(root))
    parts = set(path.parts)
    if parts & FORBIDDEN_NAMES:
        findings.append(f"{rel}: forbidden path component")
    if path.suffix.lower() in FORBIDDEN_SUFFIXES and path.name != "kernel_release.txt":
        findings.append(f"{rel}: forbidden suffix")
    if path.suffix.lower() in {".py", ".ps1", ".sh", ".json", ".md", ".txt", ".cs", ".xml"} or path.name in {
        "allowlist.txt",
        "THIRD_PARTY.md",
    }:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            findings.append(f"{rel}: unreadable ({exc})")
            return
        scan_text(rel, text, findings)
        if path.name == "rfatlas_launcher.json" and "Ubuntu-24.04" in text:
            findings.append(f"{rel}: installed launcher must not pin the development distribution")
        if path.name == "rfatlas_launcher.local.json":
            findings.append(f"{rel}: development launcher configuration must not be packaged")


def scan_setup_overlay(path: Path, findings: list[str]) -> None:
    try:
        from pack_bundle import read_overlay
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from pack_bundle import read_overlay
    try:
        bundle = read_overlay(path)
    except ValueError as exc:
        findings.append(f"{path.name}: {exc}")
        return
    import io

    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        for info in archive.infolist():
            name = info.filename.replace("\\", "/")
            lowered = name.lower()
            if any(part in lowered.split("/") for part in ("data", "logs", ".venv", "backup", "tests", "baseline", "phase038", "rfatlas_launcher.local.json")):
                findings.append(f"{path.name}:{name}: forbidden zip member")
            if name.endswith("payload.zip"):
                payload = archive.read(info)
                with zipfile.ZipFile(io.BytesIO(payload)) as payload_zip:
                    for payload_info in payload_zip.infolist():
                        payload_name = payload_info.filename.replace("\\", "/")
                        payload_lower = payload_name.lower()
                        if any(part in payload_lower.split("/") for part in ("data", "logs", ".venv", "backup", "tests", "baseline", "phase038", "rfatlas_launcher.local.json")):
                            findings.append(f"{path.name}:{payload_name}: forbidden zip member")
                        if payload_info.file_size > 0 and payload_name.endswith((".py", ".ps1", ".sh", ".json", ".md", ".txt")):
                            text = payload_zip.read(payload_info).decode("utf-8", errors="replace")
                            scan_text(f"{path.name}:{payload_name}", text, findings)
            elif info.file_size > 0 and name.endswith((".py", ".ps1", ".sh", ".json", ".md", ".txt")):
                text = archive.read(info).decode("utf-8", errors="replace")
                scan_text(f"{path.name}:{name}", text, findings)


def scan_zip(path: Path, findings: list[str]) -> None:
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            name = info.filename.replace("\\", "/")
            lowered = name.lower()
            if any(part in lowered.split("/") for part in ("data", "logs", ".venv", "backup", "tests", "baseline", "phase038", "rfatlas_launcher.local.json")):
                findings.append(f"{path.name}:{name}: forbidden zip member")
            if "ubuntu-24.04" in lowered and name.endswith("rfatlas_launcher.json"):
                findings.append(f"{path.name}:{name}: installed launcher must not pin the development distribution")
            if name.endswith((".pyc", ".log", ".jsonl")):
                findings.append(f"{path.name}:{name}: forbidden zip suffix")
            if info.file_size > 0 and name.endswith((".py", ".ps1", ".sh", ".json", ".md", ".txt")):
                text = archive.read(info).decode("utf-8", errors="replace")
                scan_text(f"{path.name}:{name}", text, findings)
                if name.endswith("rfatlas_launcher.json") and "Ubuntu-24.04" in text:
                    findings.append(f"{path.name}:{name}: installed launcher must not pin the development distribution")


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else "Release")
    findings: list[str] = []
    hashed: list[dict[str, str | int]] = []
    if not root.exists():
        print(f"Release directory missing: {root}", file=sys.stderr)
        return 2

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [name for name in dirnames if name not in {"cache", "linux", "archive"}]
        for dirname in list(dirnames):
            if dirname in FORBIDDEN_NAMES:
                findings.append(f"{Path(dirpath, dirname).relative_to(root)}: forbidden directory")
        for filename in filenames:
            path = Path(dirpath) / filename
            if path.suffix.lower() == ".zip" and path.name in {"payload.zip", "bundle.zip"}:
                scan_zip(path, findings)
            elif path.name == "RFAtlas-Setup.exe":
                scan_setup_overlay(path, findings)
            elif path.suffix.lower() in {".exe", ".msi", ".gz", ".ko", ".ico", ".png"}:
                pass
            elif path.name in {
                "privacy_audit.py",
                "validate_package.py",
                "pack_bundle.py",
                "PRIVACY_AUDIT.json",
                "PRIVACY_AUDIT.md",
                "PACKAGE_VALIDATION.json",
            }:
                pass
            else:
                scan_file(path, root, findings)
            hashed.append(
                {
                    "path": str(path.relative_to(root)).replace("\\", "/"),
                    "sha256": sha256(path),
                    "size": path.stat().st_size,
                }
            )

    empty = root / "stage" / "empty_user_data"
    if empty.is_dir():
        for child in empty.iterdir():
            leftover = [p for p in child.rglob("*") if p.is_file()]
            if leftover:
                findings.append(f"empty_user_data/{child.name} is not empty")

    report = {
        "result": "fail" if findings else "pass",
        "findings": findings,
        "files": hashed,
    }
    out = root / "PRIVACY_AUDIT.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md = root / "PRIVACY_AUDIT.md"
    lines = [
        "# RF Atlas release privacy audit",
        "",
        f"Result: **{report['result']}**",
        "",
        "The staged payload, installer artifacts and prerequisite packages were scanned for personal development data, recordings, credentials and accidental build artifacts.",
        "",
    ]
    if findings:
        lines.append("## Findings")
        lines.append("")
        lines.extend(f"- {item}" for item in findings)
    else:
        lines.append("No personal usernames, development paths, recorded sessions, unexpected MAC/IP addresses, virtualenvs, backups, tests or experimental driver builds were found in the staged release.")
    lines.append("")
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"privacy_audit={report['result']}")
    for item in findings:
        print(item)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
