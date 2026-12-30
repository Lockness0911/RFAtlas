#!/usr/bin/env bash
# Reproducible RF Atlas Windows x64 single-file installer build. Does not install RF Atlas.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
CACHE="$ROOT/Release/cache"
STAGE="$ROOT/Release/stage"
BUILD="$ROOT/Release/build"
CSC="${CSC:-/mnt/c/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe}"
UBUNTU_URL="https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"
USBIPD_URL="https://github.com/dorssel/usbipd-win/releases/download/v5.3.0/usbipd-win_5.3.0_x64.msi"
USBIPD_SHA256="1c984914aec944de19b64eff232421439629699f8138e3ddc29301175bc6d938"
PHASE037_SHA256="2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78"
HELPER_SHA256="3fb2fccb1f47c77301eceac98307a68244a4b873ee7185c79ab94b0b32fe6569"

if [[ ! -f "$CSC" ]]; then
  echo "csc.exe not found at $CSC" >&2
  exit 1
fi

actual_ko="$(sha256sum "$ROOT/Builds/Phase037/8852cu.ko" | awk '{print $1}')"
actual_helper="$(sha256sum "$ROOT/Application/launcher/rfatlas_hw_helper.py" | awk '{print $1}')"
if [[ "$actual_ko" != "$PHASE037_SHA256" ]]; then
  echo "Phase037 module hash mismatch" >&2
  exit 1
fi
if [[ "$actual_helper" != "$HELPER_SHA256" ]]; then
  echo "Hardware helper hash mismatch" >&2
  exit 1
fi

mkdir -p "$CACHE" "$ROOT/Release" "$BUILD"
if [[ ! -f "$CACHE/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz" ]]; then
  echo "Downloading Ubuntu 24.04 WSL root filesystem"
  curl -L --fail --retry 3 -o "$CACHE/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz.partial" "$UBUNTU_URL"
  mv "$CACHE/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz.partial" "$CACHE/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"
fi
if [[ ! -f "$CACHE/usbipd-win_5.3.0_x64.msi" ]]; then
  echo "Downloading usbipd-win 5.3.0 x64"
  curl -L --fail --retry 3 -o "$CACHE/usbipd-win_5.3.0_x64.msi.partial" "$USBIPD_URL"
  mv "$CACHE/usbipd-win_5.3.0_x64.msi.partial" "$CACHE/usbipd-win_5.3.0_x64.msi"
fi
actual_usbipd="$(sha256sum "$CACHE/usbipd-win_5.3.0_x64.msi" | awk '{print $1}')"
if [[ "$actual_usbipd" != "$USBIPD_SHA256" ]]; then
  echo "usbipd MSI hash mismatch" >&2
  exit 1
fi

python3 "$ROOT/Application/branding/generate_branding.py"
chmod +x "$ROOT/Application/launcher/build_launcher.sh" "$HERE/stage_release.sh" "$HERE/provision_wsl.sh" "$HERE/configure_wsl.sh"
"$ROOT/Application/launcher/build_launcher.sh"
"$HERE/stage_release.sh"

OUT_STUB_WIN="$(wslpath -w "$BUILD/RFAtlas-Setup.stub.exe")"
SRC_WIN="$(wslpath -w "$HERE/RFAtlasSetup.cs")"
INFO_WIN="$(wslpath -w "$HERE/AssemblyInfo.cs")"
MANIFEST_WIN="$(wslpath -w "$HERE/app.manifest")"
ICON_WIN="$(wslpath -w "$ROOT/Application/branding/rfatlas.ico")"
PNG_WIN="$(wslpath -w "$ROOT/Application/branding/rfatlas.png")"
"$CSC" /nologo /target:winexe /platform:x64 /optimize+ /utf8output \
  /win32manifest:"$MANIFEST_WIN" \
  /win32icon:"$ICON_WIN" \
  /resource:"$ICON_WIN",RFAtlas.SetupIcon \
  /resource:"$PNG_WIN",RFAtlas.SetupLogo \
  /r:System.Windows.Forms.dll /r:System.Drawing.dll \
  /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll \
  /out:"$OUT_STUB_WIN" "$SRC_WIN" "$INFO_WIN"

if [[ ! -f "$BUILD/RFAtlas-Setup.stub.exe" ]]; then
  echo "RFAtlas-Setup stub was not produced" >&2
  exit 1
fi

python3 "$HERE/pack_bundle.py" \
  --stage "$STAGE/payload" \
  --cache "$CACHE" \
  --build "$BUILD" \
  --notices "$HERE/THIRD_PARTY.md" \
  --stub "$BUILD/RFAtlas-Setup.stub.exe" \
  --out "$ROOT/Release/RFAtlas-Setup.exe"

if [[ ! -f "$ROOT/Release/RFAtlas-Setup.exe" ]]; then
  echo "RFAtlas-Setup.exe was not produced" >&2
  exit 1
fi

# Sidecar files are private intermediates only. The distributable is the single setup executable.
rm -f "$ROOT/Release/payload.zip" \
  "$ROOT/Release/payload.sha256" \
  "$ROOT/Release/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz" \
  "$ROOT/Release/usbipd-win_5.3.0_x64.msi" \
  "$BUILD/RFAtlas-Setup.packed.exe"
cp -a "$HERE/THIRD_PARTY.md" "$ROOT/Release/THIRD_PARTY.md"

python3 "$HERE/privacy_audit.py" "$ROOT/Release"
python3 "$HERE/validate_package.py" "$ROOT/Release"

cat > "$ROOT/Release/DISTRIBUTABLE.txt" <<'EOF'
Final RF Atlas Windows distributable

Release/RFAtlas-Setup.exe

This single file contains the application payload, launcher, Ubuntu WSL root
filesystem, usbipd installer, trusted hardware helper, Phase037 driver,
provisioning scripts, integrity manifests and third-party notices.

Internet access is required during installation to provision Linux packages.

Do not distribute Release/stage, Release/cache, Release/build or other
intermediate files.
EOF

if [[ -f "$ROOT/Release/STALE_DO_NOT_DISTRIBUTE.txt" ]]; then
  rm -f "$ROOT/Release/STALE_DO_NOT_DISTRIBUTE.txt"
fi

python3 - <<PY
import hashlib, json
from pathlib import Path
root = Path("$ROOT/Release")
files = []
for path in sorted(root.iterdir()):
    if not path.is_file() or path.name == "RELEASE_MANIFEST.json":
        continue
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    files.append({
        "path": path.name,
        "sha256": digest,
        "size": path.stat().st_size,
    })
setup = root / "RFAtlas-Setup.exe"
manifest = {
    "product": "RF Atlas — Wireless & RF Diagnostics",
    "version": "0.45.4",
    "phase": "045.4e",
    "platform": "windows-x64",
    "distribution": "single-file",
    "distributable": "RFAtlas-Setup.exe",
    "published": False,
    "internet_required_for_package_provisioning": True,
    "kernel_vermagic": "6.18.58.1-microsoft-standard-WSL2",
    "phase037_sha256": "$PHASE037_SHA256",
    "helper_sha256": "$HELPER_SHA256",
    "usbipd_sha256": "$USBIPD_SHA256",
    "setup_sha256": hashlib.sha256(setup.read_bytes()).hexdigest(),
    "setup_size": setup.stat().st_size,
    "third_party": "THIRD_PARTY.md",
    "files": files,
}
(root / "RELEASE_MANIFEST.json").write_text(json.dumps(manifest, indent=2) + "\\n", encoding="utf-8")
print("wrote RELEASE_MANIFEST.json")
print("setup_size=" + str(setup.stat().st_size))
print("setup_sha256=" + manifest["setup_sha256"])
PY

echo "Built $ROOT/Release/RFAtlas-Setup.exe"
