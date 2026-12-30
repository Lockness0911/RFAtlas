#!/usr/bin/env bash
# Rebuild Phase 037 patched 8852cu.ko (does not load the module).
set -euo pipefail

RFATLAS_ROOT="${RFATLAS_ROOT:-${WRDT_ROOT:-$(cd "$(dirname "$0")/../.." && pwd)}}"
KSRC="${KSRC:-$RFATLAS_ROOT/Source_Code/WSL2-Linux-Kernel-6.18.58.1}"
DRV="$RFATLAS_ROOT/Source_Code/rtl8852cu-20251113-phase037"
OUT="$RFATLAS_ROOT/Builds/Phase037"

cd "$DRV"
make ARCH=x86_64 CROSS_COMPILE= KSRC="$KSRC" -j"$(nproc)" | tee "$OUT/build.log"
install -p -m 644 8852cu.ko "$OUT/8852cu.ko"
sha256sum "$RFATLAS_ROOT/Builds/Baseline/8852cu.ko" "$OUT/8852cu.ko" | tee "$OUT/SHA256SUMS"
modinfo "$OUT/8852cu.ko" > "$OUT/modinfo.txt"
uname -r > "$OUT/kernel_release.txt"
echo "Built $OUT/8852cu.ko"