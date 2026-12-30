#!/usr/bin/env bash
# Provision the dedicated RF Atlas WSL distribution. Does not modify other distros.
set -euo pipefail

RFATLAS_ROOT="${1:?usage: provision_wsl.sh <wsl-rfatlas-root> <linux-user>}"
TARGET_USER="${2:?usage: provision_wsl.sh <wsl-rfatlas-root> <linux-user>}"
REQ="$RFATLAS_ROOT/Application/requirements.txt"
INSTALLER="$RFATLAS_ROOT/Application/launcher/install_hw_permissions.sh"
CONFIGURE="$RFATLAS_ROOT/Application/installer/configure_wsl.sh"
MODULE="$RFATLAS_ROOT/Builds/Phase037/8852cu.ko"
VENV="/opt/rfatlas/venv"
STATE_DIR="/var/lib/rfatlas"
STATE_FILE="$STATE_DIR/provision_state"
PHASE037_SHA256="2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78"

write_state() {
  install -d -o root -g root -m 0755 "$STATE_DIR"
  printf '%s\n' "$1" > "$STATE_FILE"
  echo "provision_state=$1"
}

fail_state() {
  write_state "$1"
  echo "provision_ok=0"
  exit 1
}

if [[ "$(id -u)" -ne 0 ]]; then
  echo "provision_wsl.sh must run as root" >&2
  exit 1
fi
if [[ ! -d "$RFATLAS_ROOT/Application/rfatlas" ]]; then
  echo "RF Atlas application files are missing: $RFATLAS_ROOT" >&2
  exit 1
fi
if [[ ! -f "$MODULE" ]]; then
  echo "Phase037 module is missing: $MODULE" >&2
  exit 1
fi
actual="$(sha256sum "$MODULE" | awk '{print $1}')"
if [[ "$actual" != "$PHASE037_SHA256" ]]; then
  echo "Refusing to install a modified Phase037 module" >&2
  echo "expected=$PHASE037_SHA256" >&2
  echo "actual=$actual" >&2
  exit 1
fi
if [[ ! "$TARGET_USER" =~ ^[a-z_][a-z0-9_-]*$ ]]; then
  echo "Invalid Linux user name: $TARGET_USER" >&2
  exit 1
fi

write_state "started"

if ! id "$TARGET_USER" >/dev/null 2>&1; then
  if ! useradd -m -s /bin/bash "$TARGET_USER"; then
    fail_state "failed_user"
  fi
fi
if ! id "$TARGET_USER" >/dev/null 2>&1; then
  fail_state "failed_user"
fi
if [[ "$(id -u "$TARGET_USER")" == "0" ]]; then
  fail_state "failed_user_root"
fi
echo "linux_user=$TARGET_USER"
echo "linux_uid=$(id -u "$TARGET_USER")"
write_state "user_ready"

if [[ ! -f "$CONFIGURE" ]]; then
  fail_state "failed_wsl_conf_missing_script"
fi
bash "$CONFIGURE" /etc/wsl.conf "$TARGET_USER"
if ! grep -q "^default=${TARGET_USER}$" /etc/wsl.conf; then
  fail_state "failed_wsl_conf"
fi
if grep -q '^systemd=true$' /etc/wsl.conf; then
  echo "systemd_preserved=1"
fi
write_state "wsl_conf_ready"

export DEBIAN_FRONTEND=noninteractive
export PIP_PROGRESS_BAR=off
export PYTHONUNBUFFERED=1
if ! apt-get update; then
  fail_state "failed_apt_update"
fi
if ! apt-get install -y --no-install-recommends \
  python3 python3-venv python3-pip python3-dev \
  usbutils iw rfkill iproute2 kmod sudo ca-certificates wireless-regdb \
  libgl1 libegl1 libxkbcommon0 libdbus-1-3 libxcb-cursor0 \
  libxcb-xinerama0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 \
  libxcb-randr0 libxcb-render-util0 libxcb-shape0 libfontconfig1 \
  libglib2.0-0; then
  fail_state "failed_apt_install"
fi
for tool in /usr/bin/lsusb /usr/sbin/iw /usr/sbin/ip /usr/sbin/modinfo; do
  if [[ ! -x "$tool" ]]; then
    echo "missing_runtime_tool=$tool"
    fail_state "failed_runtime_tools"
  fi
  echo "runtime_tool=$tool"
done
if [[ ! -f /lib/firmware/regulatory.db && ! -f /usr/lib/firmware/regulatory.db ]]; then
  echo "missing_runtime_tool=regulatory.db"
  fail_state "failed_regulatory_db"
fi
if [[ ! -f /lib/firmware/regulatory.db.p7s && ! -f /usr/lib/firmware/regulatory.db.p7s ]]; then
  echo "missing_runtime_tool=regulatory.db.p7s"
  fail_state "failed_regulatory_db"
fi
echo "runtime_tool=regulatory.db"
if ! sudo -u "$TARGET_USER" -H bash -lc 'command -v iw >/dev/null && command -v lsusb >/dev/null && command -v ip >/dev/null'; then
  fail_state "failed_user_runtime_path"
fi
echo "iw_user_path=$(sudo -u "$TARGET_USER" -H bash -lc 'command -v iw')"
write_state "packages_ready"

install -d -o root -g root -m 0755 /opt/rfatlas
if [[ ! -x "$VENV/bin/python" ]]; then
  if ! python3 -m venv "$VENV"; then
    fail_state "failed_venv"
  fi
fi
if ! "$VENV/bin/pip" install --upgrade pip; then
  fail_state "failed_pip_upgrade"
fi
if ! "$VENV/bin/pip" install -r "$REQ"; then
  fail_state "failed_pip_install"
fi
if ! "$VENV/bin/python" -c "import PySide6, numpy, pyqtgraph, colorama"; then
  fail_state "failed_python_imports"
fi
write_state "venv_ready"

install -d -o root -g root -m 0755 /usr/share/applications /usr/share/pixmaps /usr/share/icons/hicolor/256x256/apps
if [[ -f "$RFATLAS_ROOT/Application/branding/rfatlas.png" ]]; then
  install -m 0644 "$RFATLAS_ROOT/Application/branding/rfatlas.png" /usr/share/pixmaps/rfatlas.png
fi
for size in 16 24 32 48 64 128 256; do
  src="$RFATLAS_ROOT/Application/branding/rfatlas-${size}.png"
  if [[ -f "$src" ]]; then
    install -d -o root -g root -m 0755 "/usr/share/icons/hicolor/${size}x${size}/apps"
    install -m 0644 "$src" "/usr/share/icons/hicolor/${size}x${size}/apps/rfatlas.png"
  fi
done
cat > /usr/share/applications/rfatlas.desktop <<'EOF'
[Desktop Entry]
Type=Application
Name=RF Atlas
Comment=Wireless and RF Diagnostics
Exec=/opt/rfatlas/venv/bin/python -m rfatlas
Icon=rfatlas
Terminal=false
Categories=Utility;
StartupWMClass=rfatlas
StartupNotify=true
EOF
chmod 0644 /usr/share/applications/rfatlas.desktop
echo "desktop_identity=rfatlas"

if ! bash "$INSTALLER" "$TARGET_USER" "$RFATLAS_ROOT"; then
  fail_state "failed_hardware_permissions"
fi
if ! sudo -u "$TARGET_USER" -H bash -lc 'sudo -n /usr/local/lib/rfatlas/rfatlas-hw-helper ping' | grep -q '^ok$'; then
  fail_state "failed_helper_ping"
fi
if ! /usr/local/lib/rfatlas/rfatlas-hw-helper iw list >/dev/null; then
  fail_state "failed_helper_iw"
fi
echo "helper_iw=ok"
write_state "hardware_ready"

release="$(uname -r)"
vermagic="$(/usr/sbin/modinfo -F vermagic /usr/local/lib/rfatlas/modules/Phase037/8852cu.ko 2>/dev/null | awk '{print $1}')"
echo "kernel_release=$release"
echo "module_vermagic=${vermagic:-unknown}"
if [[ -n "$vermagic" && "$vermagic" == "$release" ]]; then
  echo "kernel_compatible=1"
else
  echo "kernel_compatible=0"
  echo "kernel_reason=vermagic_mismatch"
  echo "RF Atlas will start in connection-only mode until a matching kernel module is available."
fi

if [[ "$(id -u "$TARGET_USER")" == "0" ]]; then
  fail_state "failed_user_root"
fi
write_state "complete"
echo "provision_ok=1"
echo "venv=$VENV"
echo "user=$TARGET_USER"
