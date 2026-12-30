#!/usr/bin/env bash
# Install the restricted RF Atlas hardware helper, trusted driver modules and a
# sudoers rule for one user. Does not grant unrestricted passwordless sudo.
# Ordinary startup must not promote modified user-writable files.
set -euo pipefail

if [[ "$(id -u)" -ne 0 ]]; then
  echo "install_hw_permissions.sh must run as root" >&2
  exit 1
fi

TARGET_USER="${1:?usage: install_hw_permissions.sh <linux-user> <rfatlas-root>}"
RFATLAS_ROOT="${2:?usage: install_hw_permissions.sh <linux-user> <rfatlas-root>}"
SRC="$RFATLAS_ROOT/Application/launcher/rfatlas_hw_helper.py"
DEST_DIR="/usr/local/lib/rfatlas"
DEST="$DEST_DIR/rfatlas-hw-helper"
MODULE_DIR="$DEST_DIR/modules"
SUDOERS="/etc/sudoers.d/rfatlas-hardware"
INSTALLER_DEST="$DEST_DIR/install_hw_permissions.sh"

HELPER_SHA256="3fb2fccb1f47c77301eceac98307a68244a4b873ee7185c79ab94b0b32fe6569"
PHASE037_SHA256="2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78"
BASELINE_SHA256="b6dd3596feab4b2347986ae2c0c4591dd98945dbf6963fd64ec1146a49cedace"
PHASE038_SHA256="d4d77c7784721d91109c446e27c3d3c107925031f3a859e6dd795597312b56eb"

file_hash() {
  sha256sum "$1" | awk '{print $1}'
}

require_hash() {
  local path="$1"
  local expected="$2"
  local label="$3"
  if [[ ! -f "$path" ]]; then
    echo "Missing $label: $path" >&2
    exit 1
  fi
  local actual
  actual="$(file_hash "$path")"
  if [[ "$actual" != "$expected" ]]; then
    echo "Refusing to promote modified $label: $path" >&2
    echo "expected=$expected" >&2
    echo "actual=$actual" >&2
    exit 1
  fi
}

if [[ ! "$TARGET_USER" =~ ^[a-z_][a-z0-9_-]*$ ]]; then
  echo "Invalid Linux user name: $TARGET_USER" >&2
  exit 1
fi
if ! id "$TARGET_USER" >/dev/null 2>&1; then
  echo "Unknown Linux user: $TARGET_USER" >&2
  exit 1
fi
if [[ ! -d "$RFATLAS_ROOT" ]]; then
  echo "RF Atlas root is missing: $RFATLAS_ROOT" >&2
  exit 1
fi

install -d -o root -g root -m 0755 "$DEST_DIR"

# Keep an already trusted helper. Never replace it with a modified user file.
if [[ -f "$DEST" ]] && [[ "$(file_hash "$DEST")" == "$HELPER_SHA256" ]]; then
  chown root:root "$DEST"
  chmod 0755 "$DEST"
  echo "kept_helper=$DEST"
else
  require_hash "$SRC" "$HELPER_SHA256" "hardware helper"
  install -o root -g root -m 0755 "$SRC" "$DEST"
  echo "installed_helper=$DEST"
fi

printf '%s\n' "$RFATLAS_ROOT" > "$DEST_DIR/rfatlas_root"
chown root:root "$DEST_DIR/rfatlas_root"
chmod 0644 "$DEST_DIR/rfatlas_root"

install_module() {
  local profile="$1"
  local expected="$2"
  local required="${3:-required}"
  local src="$RFATLAS_ROOT/Builds/$profile/8852cu.ko"
  local dest_dir="$MODULE_DIR/$profile"
  local dest="$dest_dir/8852cu.ko"
  install -d -o root -g root -m 0755 "$MODULE_DIR" "$dest_dir"
  if [[ -f "$dest" ]] && [[ "$(file_hash "$dest")" == "$expected" ]]; then
    chown root:root "$dest"
    chmod 0444 "$dest"
    echo "kept_module=$dest"
    return 0
  fi
  if [[ ! -f "$src" ]]; then
    if [[ "$required" == "optional" ]]; then
      echo "skipped_optional_module=$profile"
      return 0
    fi
    echo "Trusted $profile module is missing and no validated source is available" >&2
    exit 1
  fi
  require_hash "$src" "$expected" "$profile module"
  install -o root -g root -m 0444 "$src" "$dest"
  echo "installed_module=$dest"
}

install_module Baseline "$BASELINE_SHA256" optional
install_module Phase037 "$PHASE037_SHA256" required
install_module Phase038 "$PHASE038_SHA256" optional

install -o root -g root -m 0755 "$0" "$INSTALLER_DEST"

UDEV_RULE="/etc/udev/rules.d/50-firmware.rules"
cat > "$UDEV_RULE" <<'EOF'
# RF Atlas: keep Ubuntu firmware-load abort for unrelated firmware.
# WSL direct firmware lookup uses the init mount namespace and cannot see
# distribution regulatory.db files, so those two names must use sysfs fallback.
SUBSYSTEM=="firmware", ACTION=="add", ENV{FIRMWARE}=="regulatory.db", GOTO="rfatlas_firmware_end"
SUBSYSTEM=="firmware", ACTION=="add", ENV{FIRMWARE}=="regulatory.db.p7s", GOTO="rfatlas_firmware_end"
SUBSYSTEM=="firmware", ACTION=="add", ATTR{loading}="-1"
LABEL="rfatlas_firmware_end"
EOF
chown root:root "$UDEV_RULE"
chmod 0644 "$UDEV_RULE"
udevadm control --reload || true
echo "installed_regulatory_udev=$UDEV_RULE"

tmp="$(mktemp)"
cat > "$tmp" <<EOF
# RF Atlas restricted hardware helper. Do not grant broader passwordless sudo.
$TARGET_USER ALL=(root) NOPASSWD: $DEST
EOF
chmod 0440 "$tmp"
visudo -cf "$tmp"
install -o root -g root -m 0440 "$tmp" "$SUDOERS"
rm -f "$tmp"
echo "installed_sudoers=$SUDOERS"
echo "target_user=$TARGET_USER"
