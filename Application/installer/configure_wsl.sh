#!/usr/bin/env bash
# Merge RF Atlas WSL settings into /etc/wsl.conf without discarding existing keys.
set -euo pipefail

CONF="${1:-/etc/wsl.conf}"
TARGET_USER="${2:-rfatlas}"

if [[ "$(id -u)" -ne 0 && "$CONF" == "/etc/wsl.conf" ]]; then
  echo "configure_wsl.sh must run as root when updating /etc/wsl.conf" >&2
  exit 1
fi
if [[ ! "$TARGET_USER" =~ ^[a-z_][a-z0-9_-]*$ ]]; then
  echo "Invalid Linux user name: $TARGET_USER" >&2
  exit 1
fi

mkdir -p "$(dirname "$CONF")"
if [[ ! -f "$CONF" ]]; then
  : > "$CONF"
fi

python_bin=""
if command -v python3 >/dev/null 2>&1; then
  python_bin="python3"
fi

if [[ -n "$python_bin" ]]; then
  "$python_bin" - "$CONF" "$TARGET_USER" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
user = sys.argv[2]
text = path.read_text(encoding="utf-8") if path.is_file() else ""
lines = text.splitlines()

sections = []
current = None
body = []
preamble = []

def flush():
    if current is None:
        return
    sections.append((current, body[:]))

for raw in lines:
    stripped = raw.strip()
    if stripped.startswith("[") and stripped.endswith("]"):
        if current is None and body:
            preamble.extend(body)
            body = []
        flush()
        current = stripped[1:-1].strip()
        body = []
        continue
    if current is None:
        preamble.append(raw)
    else:
        body.append(raw)
flush()

def upsert(section_name, key, value):
    for idx, (name, items) in enumerate(sections):
        if name.lower() != section_name.lower():
            continue
        updated = []
        found = False
        for item in items:
            stripped = item.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                existing = stripped.split("=", 1)[0].strip()
                if existing.lower() == key.lower():
                    updated.append(f"{key}={value}")
                    found = True
                    continue
            updated.append(item)
        if not found:
            if updated and updated[-1].strip():
                updated.append("")
            updated.append(f"{key}={value}")
        sections[idx] = (name, updated)
        return
    sections.append((section_name, [f"{key}={value}"]))

upsert("user", "default", user)
upsert("automount", "enabled", "true")
upsert("interop", "enabled", "true")
upsert("interop", "appendWindowsPath", "true")

out = []
out.extend(preamble)
if preamble and preamble[-1].strip():
    out.append("")
for idx, (name, items) in enumerate(sections):
    out.append(f"[{name}]")
    out.extend(items)
    if idx != len(sections) - 1:
        out.append("")
path.write_text("\n".join(out).rstrip() + "\n", encoding="utf-8")
print(f"wsl_conf={path}")
print(f"default_user={user}")
if any(name.lower() == "boot" for name, _ in sections):
    boot = next(items for name, items in sections if name.lower() == "boot")
    systemd = [item for item in boot if item.strip().lower().startswith("systemd=")]
    print("systemd_preserved=" + ("1" if systemd else "0"))
    if systemd:
        print(systemd[0].strip())
PY
  exit 0
fi

# Bash fallback for a fresh rootfs that does not yet have python3.
tmp="$(mktemp)"
awk -v user="$TARGET_USER" '
function trim(s) { gsub(/^[ \t]+|[ \t]+$/, "", s); return s }
function lower(s) { return tolower(s) }
BEGIN {
  section = ""
  n = 0
}
{
  line = $0
  stripped = trim(line)
  if (stripped ~ /^\[.*\]$/) {
    section = substr(stripped, 2, length(stripped) - 2)
    n++
    names[n] = section
    bodies[n] = ""
    next
  }
  if (section == "") {
    preamble = preamble line "\n"
  } else {
    bodies[n] = bodies[n] line "\n"
  }
}
function upsert(sec, key, value,    i, foundsec, lines, m, j, stripped, existing, out, replaced) {
  foundsec = 0
  for (i = 1; i <= n; i++) {
    if (lower(names[i]) != lower(sec)) continue
    foundsec = 1
    m = split(bodies[i], lines, "\n")
    out = ""
    replaced = 0
    for (j = 1; j <= m; j++) {
      stripped = trim(lines[j])
      if (stripped != "" && stripped !~ /^#/ && index(stripped, "=") > 0) {
        existing = trim(substr(stripped, 1, index(stripped, "=") - 1))
        if (lower(existing) == lower(key)) {
          out = out key "=" value "\n"
          replaced = 1
          continue
        }
      }
      if (j < m || lines[j] != "") out = out lines[j] "\n"
    }
    if (!replaced) out = out key "=" value "\n"
    bodies[i] = out
    return
  }
  n++
  names[n] = sec
  bodies[n] = key "=" value "\n"
}
END {
  upsert("user", "default", user)
  upsert("automount", "enabled", "true")
  upsert("interop", "enabled", "true")
  upsert("interop", "appendWindowsPath", "true")
  printf "%s", preamble
  if (preamble != "" && preamble !~ /\n$/) printf "\n"
  systemd = 0
  bootseen = 0
  for (i = 1; i <= n; i++) {
    print "[" names[i] "]"
    printf "%s", bodies[i]
    if (lower(names[i]) == "boot") {
      bootseen = 1
      if (bodies[i] ~ /(^|\n)[ \t]*systemd=/) systemd = 1
    }
    if (i != n) print ""
  }
}
' "$CONF" > "$tmp"
mv "$tmp" "$CONF"
echo "wsl_conf=$CONF"
echo "default_user=$TARGET_USER"
if [[ -f "$CONF" ]] && grep -qi '^\[boot\]' "$CONF"; then
  systemd_line="$(grep -i '^systemd=' "$CONF" | head -n 1 || true)"
  if [[ -n "$systemd_line" ]]; then
    echo "systemd_preserved=1"
    echo "$systemd_line"
  else
    echo "systemd_preserved=0"
  fi
fi
