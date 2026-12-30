#!/usr/bin/env python3
"""Licensing-only RF Atlas installer rebuild. Does not change functional payload files."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import zipfile
from pathlib import Path

from pack_bundle import MAGIC, TRAILER_SIZE, append_overlay, read_overlay, sha256_bytes, sha256_file

ROOT = Path(__file__).resolve().parents[2]
RELEASE = ROOT / "Release"
SETUP = RELEASE / "RFAtlas-Setup.exe"
NOTICES = Path(__file__).resolve().parent / "THIRD_PARTY.md"
CHECKPOINT = ROOT / "Application" / "backup" / "phase045_v0.45.4_release_candidate" / "Release" / "RFAtlas-Setup.exe"
WORK = RELEASE / "build" / "licensing-rebuild"


def write_zip(path: Path, members: dict[str, bytes], payload: bool = False) -> None:
    if path.exists():
        path.unlink()
    with zipfile.ZipFile(path, "w") as archive:
        for name in sorted(members):
            data = members[name]
            if payload:
                compress = zipfile.ZIP_DEFLATED
            else:
                suffix = Path(name).suffix.lower()
                compress = zipfile.ZIP_DEFLATED if suffix in {".txt", ".json", ".md", ".sha256"} else zipfile.ZIP_STORED
            archive.writestr(name, data, compress_type=compress)


def main() -> int:
    if not CHECKPOINT.is_file():
        raise SystemExit("Phase045 checkpoint installer is missing")
    if sha256_file(CHECKPOINT) != "496baa648c35ebb48ac80717b73f9b4f781323ac969d60fafaeedda2ded7b8e1":
        raise SystemExit("Phase045 checkpoint installer hash mismatch")
    if not SETUP.is_file():
        raise SystemExit("Release installer is missing")

    WORK.mkdir(parents=True, exist_ok=True)
    # Always rebuild from the preserved Phase045 checkpoint installer.
    original = CHECKPOINT.read_bytes()
    bundle = read_overlay(CHECKPOINT)
    stub = original[: len(original) - TRAILER_SIZE - len(bundle)]
    notices = NOTICES.read_bytes()

    with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
        bundle_members = {info.filename: archive.read(info) for info in archive.infolist()}

    payload_members: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(bundle_members["payload.zip"])) as archive:
        for info in archive.infolist():
            payload_members[info.filename] = archive.read(info)

    if "payload/THIRD_PARTY.md" not in payload_members:
        raise SystemExit("payload THIRD_PARTY.md missing")
    payload_members["payload/THIRD_PARTY.md"] = notices

    payload_zip = WORK / "payload.zip"
    write_zip(payload_zip, payload_members, payload=True)
    payload_hash = sha256_file(payload_zip)
    (WORK / "payload.sha256").write_text(payload_hash + "\n", encoding="utf-8")

    files = {
        "payload.zip": payload_zip.read_bytes(),
        "payload.sha256": (payload_hash + "\n").encode("utf-8"),
        "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz": bundle_members["ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"],
        "usbipd-win_5.3.0_x64.msi": bundle_members["usbipd-win_5.3.0_x64.msi"],
        "THIRD_PARTY.md": notices,
    }
    hashes = {name: sha256_bytes(data) for name, data in files.items()}
    manifest = {
        "product": "RF Atlas — Wireless & RF Diagnostics",
        "version": "0.45.4",
        "phase037_sha256": "2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78",
        "helper_sha256": "3fb2fccb1f47c77301eceac98307a68244a4b873ee7185c79ab94b0b32fe6569",
        "usbipd_sha256": "1c984914aec944de19b64eff232421439629699f8138e3ddc29301175bc6d938",
        "files": hashes,
    }
    files["BUNDLE_MANIFEST.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    lines = ["# RF Atlas bundle integrity"]
    for name, digest in hashes.items():
        lines.append(f"{name} {digest}")
    files["BUNDLE_MANIFEST.txt"] = ("\n".join(lines) + "\n").encode("utf-8")

    bundle_zip = WORK / "bundle.zip"
    write_zip(bundle_zip, files)
    stub_path = WORK / "RFAtlas-Setup.stub.exe"
    stub_path.write_bytes(stub)
    digest = append_overlay(stub_path, bundle_zip, SETUP)
    (RELEASE / "THIRD_PARTY.md").write_bytes(notices)
    print(f"setup_sha256={digest}")
    print(f"setup_size={SETUP.stat().st_size}")
    print(f"payload_sha256={payload_hash}")
    print(f"stub_sha256={sha256_bytes(stub)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
