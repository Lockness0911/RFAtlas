#!/usr/bin/env bash
# Rebuild RFAtlas.exe from WSL using the Windows .NET Framework compiler.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
CSC="${CSC:-/mnt/c/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe}"
if [[ ! -f "$CSC" ]]; then
  echo "csc.exe not found at $CSC" >&2
  exit 1
fi
python3 "$HERE/../branding/generate_branding.py"
OUT_WIN="$(wslpath -w "$HERE/RFAtlas.exe")"
SRC_WIN="$(wslpath -w "$HERE/RFAtlasLauncher.cs")"
INFO_WIN="$(wslpath -w "$HERE/AssemblyInfo.cs")"
ICON_WIN="$(wslpath -w "$HERE/../branding/rfatlas.ico")"
"$CSC" /nologo /target:winexe /platform:x64 /optimize+ /utf8output /win32icon:"$ICON_WIN" /r:System.Web.Extensions.dll /r:System.Windows.Forms.dll /out:"$OUT_WIN" "$SRC_WIN" "$INFO_WIN"
if [[ ! -f "$HERE/RFAtlas.exe" ]]; then
  echo "RFAtlas.exe was not produced" >&2
  exit 1
fi
echo "Built $HERE/RFAtlas.exe"
