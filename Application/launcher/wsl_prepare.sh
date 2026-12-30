#!/usr/bin/env bash
# Prepare the WSL RTL8852CU environment for RF Atlas. Does not rebuild Phase037.
set -euo pipefail

MODE="${1:-init}"
if [[ -z "${RFATLAS_ROOT:-}" && -n "${WRDT_ROOT:-}" ]]; then
  RFATLAS_ROOT="$WRDT_ROOT"
fi
RFATLAS_ROOT="${RFATLAS_ROOT:?RFATLAS_ROOT is required}"
TABLE="${RFATLAS_COMPAT_TABLE:-${WRDT_COMPAT_TABLE:-$RFATLAS_ROOT/Application/launcher/hardware_compatibility.json}}"
PROFILE="${RFATLAS_DRIVER_PROFILE:-${WRDT_DRIVER_PROFILE:-phase037}}"
MODULE="/usr/local/lib/rfatlas/modules/Phase037/8852cu.ko"
HELPER="/usr/local/lib/rfatlas/rfatlas-hw-helper"
SOURCE_MODULE="$RFATLAS_ROOT/Builds/Phase037/8852cu.ko"
HELPER_SHA256="3fb2fccb1f47c77301eceac98307a68244a4b873ee7185c79ab94b0b32fe6569"
LEGACY_HELPER_SHA256="7139190fc9442c428ba9b916b4f748799e8382b4d2c71d7eb59a98cd795c7065"
PHASE037_SHA256="2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78"
INSTALLED_MODE=0
if [[ -f "$RFATLAS_ROOT/rfatlas_install.json" ]]; then
  INSTALLED_MODE=1
fi

root_owned_helper() {
  local path="$1"
  local expected="$2"
  [[ -f "$path" && ! -L "$path" && -x "$path" ]] || return 1
  [[ "$(stat -c '%u:%g' "$path")" == "0:0" ]] || return 1
  local perm
  perm="$(stat -c '%a' "$path")"
  [[ "$perm" =~ ^[0-7]*[0145][0145]$ ]] || return 1
  [[ "$(sha256sum "$path" | awk '{print $1}')" == "$expected" ]]
}

root_owned_module() {
  local path="$1"
  [[ -f "$path" && ! -L "$path" ]] || return 1
  [[ "$(stat -c '%u:%g' "$path")" == "0:0" ]] || return 1
  local perm
  perm="$(stat -c '%a' "$path")"
  [[ "$perm" =~ ^[0-7]*[0145][0145]$ ]] || return 1
  [[ "$(sha256sum "$path" | awk '{print $1}')" == "$PHASE037_SHA256" ]]
}

if [[ "$PROFILE" != "phase037" ]]; then
  echo "launcher_error=unsupported_driver_profile:$PROFILE" >&2
  exit 2
fi
if root_owned_helper "$HELPER" "$HELPER_SHA256" && root_owned_module "$MODULE"; then
  echo "hardware_paths=rfatlas"
elif [[ "$INSTALLED_MODE" -eq 0 ]] \
  && root_owned_helper /usr/local/lib/wrdt/wrdt-hw-helper "$LEGACY_HELPER_SHA256" \
  && root_owned_module /usr/local/lib/wrdt/modules/Phase037/8852cu.ko; then
  MODULE="/usr/local/lib/wrdt/modules/Phase037/8852cu.ko"
  HELPER="/usr/local/lib/wrdt/wrdt-hw-helper"
  echo "hardware_paths=legacy_wrdt"
fi

python_bin="$RFATLAS_ROOT/Application/.venv/bin/python"
if [[ ! -x "$python_bin" && -x /opt/rfatlas/venv/bin/python ]]; then
  python_bin="/opt/rfatlas/venv/bin/python"
fi
if [[ ! -x "$python_bin" && -x /opt/wrdt/venv/bin/python ]]; then
  python_bin="/opt/wrdt/venv/bin/python"
fi
if [[ ! -x "$python_bin" ]]; then
  python_bin="$(command -v python3)"
fi

compat_ids="$("$python_bin" - "$TABLE" <<'PY'
import json, sys
from pathlib import Path
data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
for row in data.get("adapters") or []:
    print(f"{row['vid'].lower()}:{row['pid'].lower()}")
PY
)"

require_runtime_tools() {
  local missing=0
  local tool
  for tool in lsusb iw ip; do
    if ! command -v "$tool" >/dev/null 2>&1 && [[ ! -x "/usr/sbin/$tool" && ! -x "/usr/bin/$tool" ]]; then
      echo "runtime_tool_missing=$tool"
      missing=1
    else
      echo "runtime_tool=$tool"
    fi
  done
  if [[ ! -x /usr/sbin/iw ]]; then
    echo "runtime_tool_missing=/usr/sbin/iw"
    missing=1
  fi
  if [[ ! -f /lib/firmware/regulatory.db && ! -f /usr/lib/firmware/regulatory.db ]]; then
    echo "runtime_tool_missing=regulatory.db"
    missing=1
  else
    echo "runtime_tool=regulatory.db"
  fi
  if [[ ! -f /lib/firmware/regulatory.db.p7s && ! -f /usr/lib/firmware/regulatory.db.p7s ]]; then
    echo "runtime_tool_missing=regulatory.db.p7s"
    missing=1
  else
    echo "runtime_tool=regulatory.db.p7s"
  fi
  return "$missing"
}

ensure_regulatory_au() {
  if [[ ! -x "$HELPER" ]]; then
    echo "regulatory=helper_missing"
    return 1
  fi
  if run_hw regulatory-au; then
    echo "regulatory=AU"
    return 0
  fi
  echo "launcher_error=australian_regulatory_configuration_missing" >&2
  return 1
}

have_compatible_usb() {
  local line id
  if ! command -v lsusb >/dev/null 2>&1; then
    return 1
  fi
  while read -r id; do
    [[ -z "$id" ]] && continue
    if lsusb | grep -qi "$id"; then
      return 0
    fi
  done <<< "$compat_ids"
  return 1
}

iface_name() {
  local entry
  if [[ -d /proc/net/rtl8852cu ]]; then
    for entry in /proc/net/rtl8852cu/*; do
      if [[ -d "$entry" && -f "$entry/chan" ]]; then
        basename "$entry"
        return 0
      fi
    done
  fi
}

run_hw() {
  if [[ "$(id -u)" -eq 0 ]]; then
    "$HELPER" "$@"
  else
    sudo -n "$HELPER" "$@"
  fi
}

kernel_compatible() {
  local vermagic release
  release="$(uname -r)"
  if [[ ! -f "$MODULE" ]]; then
    echo "kernel_compatible=0"
    echo "kernel_reason=trusted_module_missing"
    return 1
  fi
  vermagic="$(/usr/sbin/modinfo -F vermagic "$MODULE" 2>/dev/null | awk '{print $1}')"
  echo "kernel_release=$release"
  echo "module_vermagic=${vermagic:-unknown}"
  if [[ -n "$vermagic" && "$vermagic" == "$release" ]]; then
    echo "kernel_compatible=1"
    return 0
  fi
  echo "kernel_compatible=0"
  echo "kernel_reason=vermagic_mismatch"
  return 1
}

load_driver() {
  if [[ ! -f "$MODULE" ]]; then
    if have_compatible_usb; then
      echo "launcher_error=trusted_phase037_module_missing:$MODULE" >&2
      exit 3
    fi
    echo "driver_state=skipped_trusted_module_missing"
    return 0
  fi
  if ! kernel_compatible; then
    echo "driver_state=skipped_kernel_incompatible"
    return 0
  fi
  if lsmod | grep -q '^8852cu'; then
    echo "driver_state=already_loaded"
    echo "shared_kernel_driver=1"
    return 0
  fi
  if ! have_compatible_usb; then
    echo "driver_state=skipped_no_compatible_usb"
    return 0
  fi
  run_hw insmod "$MODULE"
  run_hw udevadm settle || true
  echo "driver_state=loaded_phase037"
}

bring_up_interface() {
  local iface tries
  for tries in 1 2 3 4 5 6 7 8 9 10; do
    iface="$(iface_name || true)"
    if [[ -n "${iface:-}" ]]; then
      for up_try in 1 2 3 4 5; do
        if run_hw ip link set "$iface" up; then
          echo "interface=$iface"
          return 0
        fi
        sleep 0.3
      done
      echo "interface=$iface"
      return 0
    fi
    sleep 0.5
  done
  echo "interface="
}

reload_driver() {
  local iface
  iface="$(iface_name || true)"
  if [[ -n "${iface:-}" ]]; then
    run_hw ip link set "$iface" down || true
  fi
  if lsmod | grep -q '^8852cu'; then
    run_hw rmmod 8852cu
  fi
  if ! kernel_compatible; then
    echo "driver_state=skipped_kernel_incompatible"
  elif have_compatible_usb; then
    run_hw insmod "$MODULE"
    run_hw udevadm settle || true
    echo "driver_state=reloaded_phase037"
  else
    echo "driver_state=unloaded_no_compatible_usb"
  fi
}

echo "mode=$MODE"
echo "rfatlas_root=$RFATLAS_ROOT"
echo "module=$MODULE"
echo "source_module=$SOURCE_MODULE"
if ! require_runtime_tools; then
  echo "launcher_error=missing_hardware_runtime_tools" >&2
  exit 4
fi
if have_compatible_usb; then
  echo "compatible_usb=present"
else
  echo "compatible_usb=absent"
fi

case "$MODE" in
  check)
    kernel_compatible || true
    if lsmod | grep -q '^8852cu'; then
      echo "driver_state=already_loaded"
    else
      echo "driver_state=not_loaded"
    fi
    echo "interface=$(iface_name || true)"
    ;;
  init)
    load_driver
    bring_up_interface
    if [[ -n "$(iface_name || true)" ]]; then
      ensure_regulatory_au
    fi
    ;;
  recover)
    reload_driver
    bring_up_interface
    if [[ -n "$(iface_name || true)" ]]; then
      ensure_regulatory_au
    fi
    ;;
  *)
    echo "launcher_error=unknown_mode:$MODE" >&2
    exit 2
    ;;
esac

if [[ -d /proc/net/rtl8852cu ]]; then
  echo "hardware_available=1"
  echo "firmware_state=driver_loaded"
else
  echo "hardware_available=0"
  echo "firmware_state=not_required"
fi
