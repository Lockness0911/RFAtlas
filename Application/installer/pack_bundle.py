#!/usr/bin/env python3
"""Pack the RF Atlas single-file installer overlay. Does not install RF Atlas."""

from __future__ import annotations

import hashlib
import json
import os
import struct
import zipfile
from pathlib import Path

MAGIC = b"RFATLAS1"
TRAILER_SIZE = 48
USBIPD_SHA256 = "1c984914aec944de19b64eff232421439629699f8138e3ddc29301175bc6d938"
PHASE037_SHA256 = "2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78"
HELPER_SHA256 = "3fb2fccb1f47c77301eceac98307a68244a4b873ee7185c79ab94b0b32fe6569"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_payload_zip(stage_payload: Path, payload_zip: Path) -> None:
    if payload_zip.exists():
        payload_zip.unlink()
    with zipfile.ZipFile(payload_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for dirpath, dirnames, filenames in os.walk(stage_payload):
            dirnames.sort()
            for name in sorted(filenames):
                path = Path(dirpath) / name
                archive.write(path, Path("payload") / path.relative_to(stage_payload))


def write_bundle_zip(build_dir: Path, cache_dir: Path, notices: Path) -> Path:
    payload_zip = build_dir / "payload.zip"
    payload_hash = sha256_file(payload_zip)
    (build_dir / "payload.sha256").write_text(payload_hash + "\n", encoding="utf-8")
    rootfs = cache_dir / "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"
    usbipd = cache_dir / "usbipd-win_5.3.0_x64.msi"
    files = {
        "payload.zip": payload_zip,
        "payload.sha256": build_dir / "payload.sha256",
        "ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz": rootfs,
        "usbipd-win_5.3.0_x64.msi": usbipd,
        "THIRD_PARTY.md": notices,
    }
    hashes = {name: sha256_file(path) for name, path in files.items()}
    if hashes["usbipd-win_5.3.0_x64.msi"] != USBIPD_SHA256:
        raise SystemExit("usbipd MSI hash mismatch")
    manifest = {
        "product": "RF Atlas — Wireless & RF Diagnostics",
        "version": "0.45.4",
        "phase037_sha256": PHASE037_SHA256,
        "helper_sha256": HELPER_SHA256,
        "usbipd_sha256": USBIPD_SHA256,
        "files": hashes,
    }
    manifest_json = build_dir / "BUNDLE_MANIFEST.json"
    manifest_txt = build_dir / "BUNDLE_MANIFEST.txt"
    manifest_json.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    lines = ["# RF Atlas bundle integrity"]
    for name, digest in hashes.items():
        lines.append(f"{name} {digest}")
    manifest_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")
    files["BUNDLE_MANIFEST.json"] = manifest_json
    files["BUNDLE_MANIFEST.txt"] = manifest_txt

    bundle_zip = build_dir / "bundle.zip"
    if bundle_zip.exists():
        bundle_zip.unlink()
    with zipfile.ZipFile(bundle_zip, "w") as archive:
        for name, path in files.items():
            compress = zipfile.ZIP_DEFLATED if path.suffix.lower() in {".txt", ".json", ".md", ".sha256"} else zipfile.ZIP_STORED
            archive.write(path, name, compress_type=compress)
    return bundle_zip


def append_overlay(stub_exe: Path, bundle_zip: Path, output_exe: Path) -> str:
    stub = stub_exe.read_bytes()
    bundle = bundle_zip.read_bytes()
    digest = hashlib.sha256(bundle).digest()
    trailer = struct.pack("<Q", len(bundle)) + digest + MAGIC
    output_exe.write_bytes(stub + bundle + trailer)
    return hashlib.sha256(output_exe.read_bytes()).hexdigest()


def read_overlay(setup_exe: Path) -> bytes:
    data = setup_exe.read_bytes()
    if len(data) < TRAILER_SIZE or data[-8:] != MAGIC:
        raise ValueError("RFAtlas-Setup.exe does not contain an RF Atlas payload overlay")
    length = struct.unpack_from("<Q", data, len(data) - TRAILER_SIZE)[0]
    expected = data[len(data) - 40 : len(data) - 8]
    start = len(data) - TRAILER_SIZE - length
    if start < 0 or length <= 0:
        raise ValueError("RF Atlas payload overlay length is invalid")
    bundle = data[start : start + length]
    if hashlib.sha256(bundle).digest() != expected:
        raise ValueError("RF Atlas payload overlay hash mismatch")
    return bundle


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--build", required=True)
    parser.add_argument("--notices", required=True)
    parser.add_argument("--stub", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    build_dir = Path(args.build)
    build_dir.mkdir(parents=True, exist_ok=True)
    write_payload_zip(Path(args.stage), build_dir / "payload.zip")
    bundle = write_bundle_zip(build_dir, Path(args.cache), Path(args.notices))
    digest = append_overlay(Path(args.stub), bundle, Path(args.out))
    print(f"bundle_sha256={sha256_file(bundle)}")
    print(f"setup_sha256={digest}")
    print(f"setup_size={Path(args.out).stat().st_size}")


if __name__ == "__main__":
    main()
