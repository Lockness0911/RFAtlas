#!/usr/bin/env bash
# Create a clean RF Atlas release staging directory from an explicit allowlist.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
STAGE="$ROOT/Release/stage"
PAYLOAD="$STAGE/payload"
CACHE="$ROOT/Release/cache"

rm -rf "$STAGE"
mkdir -p "$PAYLOAD/Application/rfatlas" \
  "$PAYLOAD/Application/launcher" \
  "$PAYLOAD/Application/installer" \
  "$PAYLOAD/Application/branding" \
  "$PAYLOAD/Builds/Phase037" \
  "$STAGE/installer" \
  "$STAGE/prereqs"

copy_file() {
  local src="$1"
  local dest="$2"
  if [[ ! -f "$src" ]]; then
    echo "Allowlisted file is missing: $src" >&2
    exit 1
  fi
  mkdir -p "$(dirname "$dest")"
  cp -a "$src" "$dest"
}

# Application Python sources and the Windows WLAN helper only.
while IFS= read -r -d '' file; do
  rel="${file#$ROOT/Application/rfatlas/}"
  mkdir -p "$PAYLOAD/Application/rfatlas/$(dirname "$rel")"
  cp -a "$file" "$PAYLOAD/Application/rfatlas/$rel"
done < <(find "$ROOT/Application/rfatlas" -type f \( -name '*.py' -o -name '*.ps1' \) ! -path '*__pycache__*' ! -path '*/testing/*' -print0)

copy_file "$ROOT/Application/requirements.txt" "$PAYLOAD/Application/requirements.txt"
copy_file "$ROOT/Application/branding/rfatlas.ico" "$PAYLOAD/Application/branding/rfatlas.ico"
copy_file "$ROOT/Application/branding/rfatlas.png" "$PAYLOAD/Application/branding/rfatlas.png"
copy_file "$ROOT/Application/branding/rfatlas-16.png" "$PAYLOAD/Application/branding/rfatlas-16.png"
copy_file "$ROOT/Application/branding/rfatlas-24.png" "$PAYLOAD/Application/branding/rfatlas-24.png"
copy_file "$ROOT/Application/branding/rfatlas-32.png" "$PAYLOAD/Application/branding/rfatlas-32.png"
copy_file "$ROOT/Application/branding/rfatlas-48.png" "$PAYLOAD/Application/branding/rfatlas-48.png"
copy_file "$ROOT/Application/branding/rfatlas-64.png" "$PAYLOAD/Application/branding/rfatlas-64.png"
copy_file "$ROOT/Application/branding/rfatlas-128.png" "$PAYLOAD/Application/branding/rfatlas-128.png"
copy_file "$ROOT/Application/branding/rfatlas-256.png" "$PAYLOAD/Application/branding/rfatlas-256.png"
copy_file "$ROOT/Application/branding/PRODUCT.txt" "$PAYLOAD/Application/branding/PRODUCT.txt"
copy_file "$ROOT/Application/launcher/RFAtlas.exe" "$PAYLOAD/Application/launcher/RFAtlas.exe"
copy_file "$ROOT/Application/launcher/wsl_prepare.sh" "$PAYLOAD/Application/launcher/wsl_prepare.sh"
copy_file "$ROOT/Application/launcher/install_hw_permissions.sh" "$PAYLOAD/Application/launcher/install_hw_permissions.sh"
copy_file "$ROOT/Application/launcher/rfatlas_hw_helper.py" "$PAYLOAD/Application/launcher/rfatlas_hw_helper.py"
copy_file "$ROOT/Application/launcher/hardware_compatibility.json" "$PAYLOAD/Application/launcher/hardware_compatibility.json"
copy_file "$ROOT/Application/launcher/rfatlas_launcher.json" "$PAYLOAD/Application/launcher/rfatlas_launcher.json"
copy_file "$ROOT/Application/installer/provision_wsl.sh" "$PAYLOAD/Application/installer/provision_wsl.sh"
copy_file "$ROOT/Application/installer/configure_wsl.sh" "$PAYLOAD/Application/installer/configure_wsl.sh"
copy_file "$ROOT/Application/installer/THIRD_PARTY.md" "$PAYLOAD/THIRD_PARTY.md"
copy_file "$ROOT/Builds/Phase037/8852cu.ko" "$PAYLOAD/Builds/Phase037/8852cu.ko"
copy_file "$ROOT/Builds/Phase037/kernel_release.txt" "$PAYLOAD/Builds/Phase037/kernel_release.txt"
copy_file "$ROOT/Application/launcher/RFAtlas.exe" "$PAYLOAD/RFAtlas.exe"
copy_file "$ROOT/Application/launcher/hardware_compatibility.json" "$PAYLOAD/hardware_compatibility.json"
copy_file "$ROOT/Application/launcher/rfatlas_launcher.json" "$PAYLOAD/rfatlas_launcher.json"

# Installer source is staged separately from the runtime payload.
copy_file "$ROOT/Application/installer/RFAtlasSetup.cs" "$STAGE/installer/RFAtlasSetup.cs"
copy_file "$ROOT/Application/installer/AssemblyInfo.cs" "$STAGE/installer/AssemblyInfo.cs"
copy_file "$ROOT/Application/installer/app.manifest" "$STAGE/installer/app.manifest"
copy_file "$ROOT/Application/installer/pack_bundle.py" "$STAGE/installer/pack_bundle.py"
copy_file "$ROOT/Application/installer/validate_package.py" "$STAGE/installer/validate_package.py"
copy_file "$ROOT/Application/installer/provision_wsl.sh" "$STAGE/installer/provision_wsl.sh"
copy_file "$ROOT/Application/installer/configure_wsl.sh" "$STAGE/installer/configure_wsl.sh"
copy_file "$ROOT/Application/installer/allowlist.txt" "$STAGE/installer/allowlist.txt"
copy_file "$ROOT/Application/installer/stage_release.sh" "$STAGE/installer/stage_release.sh"
copy_file "$ROOT/Application/installer/build_installer.sh" "$STAGE/installer/build_installer.sh"
copy_file "$ROOT/Application/installer/privacy_audit.py" "$STAGE/installer/privacy_audit.py"
copy_file "$ROOT/Application/installer/THIRD_PARTY.md" "$STAGE/installer/THIRD_PARTY.md"
copy_file "$ROOT/Application/installer/README.md" "$STAGE/installer/README.md"
copy_file "$ROOT/Application/launcher/RFAtlasLauncher.cs" "$STAGE/installer/RFAtlasLauncher.cs"
copy_file "$ROOT/Application/launcher/AssemblyInfo.cs" "$STAGE/installer/AssemblyInfo.cs"
copy_file "$ROOT/Application/launcher/build_launcher.sh" "$STAGE/installer/build_launcher.sh"
copy_file "$ROOT/Application/launcher/build_launcher.ps1" "$STAGE/installer/build_launcher.ps1"

if [[ -f "$CACHE/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz" ]]; then
  copy_file "$CACHE/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz" "$STAGE/prereqs/ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz"
fi
if [[ -f "$CACHE/usbipd-win_5.3.0_x64.msi" ]]; then
  copy_file "$CACHE/usbipd-win_5.3.0_x64.msi" "$STAGE/prereqs/usbipd-win_5.3.0_x64.msi"
fi

# Empty user-data template documents the installed layout. No personal files.
mkdir -p "$STAGE/empty_user_data"/{FloorPlans,Surveys,Sessions,ConnectionDiagnostics,Exports,Reports}

# Refuse accidental development artifacts in the payload.
if find "$PAYLOAD" \( -name '.venv' -o -name '__pycache__' -o -name '*.pyc' -o -name 'Data' -o -name 'Logs' -o -name 'rfatlas_launcher.local.json' \) | grep -q .; then
  echo "Staging payload contains a forbidden development artifact." >&2
  exit 1
fi
if grep -q 'Ubuntu-24.04' "$PAYLOAD/rfatlas_launcher.json" "$PAYLOAD/Application/launcher/rfatlas_launcher.json"; then
  echo "Installed launcher configuration must target the dedicated RFAtlas distribution." >&2
  exit 1
fi

echo "Staged payload at $PAYLOAD"
