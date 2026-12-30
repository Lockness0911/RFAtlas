"""Native file dialogs for Windows-hosted and Linux RF Atlas sessions."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from rfatlas.data_paths import exports_root, settings_root, windows_hosted

POWERSHELL = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
WSLPATH = Path("/usr/bin/wslpath")
SETTINGS_NAME = "file_dialog_dirs.json"


def windows_to_wsl(path: str) -> str:
    text = (path or "").strip().strip('"')
    if not text:
        return ""
    if text.startswith("/"):
        return text
    if WSLPATH.is_file():
        result = subprocess.run(
            [str(WSLPATH), "-a", "-u", text],
            capture_output=True,
            text=True,
            check=False,
        )
        converted = (result.stdout or "").strip()
        if result.returncode == 0 and converted:
            return converted
    if len(text) >= 2 and text[1] == ":":
        drive = text[0].lower()
        rest = text[2:].replace("\\", "/").lstrip("/")
        return f"/mnt/{drive}/{rest}"
    return text.replace("\\", "/")


def wsl_to_windows(path: str) -> str:
    text = (path or "").strip()
    if not text:
        return ""
    if len(text) >= 2 and text[1] == ":":
        return text
    if WSLPATH.is_file():
        result = subprocess.run(
            [str(WSLPATH), "-a", "-w", text],
            capture_output=True,
            text=True,
            check=False,
        )
        converted = (result.stdout or "").strip()
        if result.returncode == 0 and converted:
            return converted
    return text


def _settings_path() -> Path:
    root = settings_root()
    root.mkdir(parents=True, exist_ok=True)
    return root / SETTINGS_NAME


def _load_dirs() -> dict[str, str]:
    path = _settings_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _remember(kind: str, selected: str) -> None:
    if not selected:
        return
    path = Path(selected)
    directory = str(path if path.is_dir() else path.parent)
    data = _load_dirs()
    data[kind] = directory
    try:
        _settings_path().write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def _initial_dir(kind: str, suggested: str) -> str:
    remembered = _load_dirs().get(kind)
    if remembered:
        return remembered
    if suggested:
        parent = Path(suggested).parent
        if str(parent) not in {"", "."}:
            return str(parent)
    return str(exports_root())


def _qt_filter(filters: str) -> str:
    return filters or "All files (*.*)"


def _winforms_filter(filters: str) -> str:
    text = (filters or "All files (*.*)").strip()
    parts = []
    for chunk in text.split(";;"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "|" in chunk:
            parts.append(chunk)
            continue
        start = chunk.rfind("(")
        end = chunk.rfind(")")
        if start >= 0 and end > start:
            pattern = chunk[start + 1 : end].strip() or "*.*"
            parts.append(f"{chunk}|{pattern}")
        else:
            parts.append(f"{chunk}|*.*")
    return "|".join(parts) if parts else "All files (*.*)|*.*"


def _windows_dialog(mode: str, title: str, suggested: str, filters: str, initial: str) -> str:
    if not POWERSHELL.is_file():
        return ""
    initial_win = wsl_to_windows(initial)
    suggested_name = Path(suggested).name if suggested else ""
    filter_win = _winforms_filter(filters)
    script = r"""
Add-Type -AssemblyName System.Windows.Forms
$mode = $env:RFATLAS_DIALOG_MODE
$title = $env:RFATLAS_DIALOG_TITLE
$initial = $env:RFATLAS_DIALOG_INITIAL
$suggested = $env:RFATLAS_DIALOG_SUGGESTED
$filter = $env:RFATLAS_DIALOG_FILTER
if ($mode -eq 'dir') {
  $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
  $dlg.Description = $title
  if ($initial) { $dlg.SelectedPath = $initial }
  if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($dlg.SelectedPath) }
} elseif ($mode -eq 'open') {
  $dlg = New-Object System.Windows.Forms.OpenFileDialog
  $dlg.Title = $title
  $dlg.Filter = $filter
  if ($initial) { $dlg.InitialDirectory = $initial }
  if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($dlg.FileName) }
} else {
  $dlg = New-Object System.Windows.Forms.SaveFileDialog
  $dlg.Title = $title
  $dlg.Filter = $filter
  $dlg.OverwritePrompt = $true
  if ($initial) { $dlg.InitialDirectory = $initial }
  if ($suggested) { $dlg.FileName = $suggested }
  if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { [Console]::Out.Write($dlg.FileName) }
}
"""
    env = os.environ.copy()
    env["RFATLAS_DIALOG_MODE"] = mode
    env["RFATLAS_DIALOG_TITLE"] = title
    env["RFATLAS_DIALOG_INITIAL"] = initial_win
    env["RFATLAS_DIALOG_SUGGESTED"] = suggested_name
    env["RFATLAS_DIALOG_FILTER"] = filter_win
    needed = [
        "RFATLAS_DIALOG_MODE",
        "RFATLAS_DIALOG_TITLE",
        "RFATLAS_DIALOG_INITIAL",
        "RFATLAS_DIALOG_SUGGESTED",
        "RFATLAS_DIALOG_FILTER",
    ]
    current = [item for item in (env.get("WSLENV") or "").split(":") if item]
    for name in needed:
        if name not in current and f"{name}/u" not in current:
            current.append(name)
    env["WSLENV"] = ":".join(current)
    result = subprocess.run(
        [
            str(POWERSHELL),
            "-NoProfile",
            "-STA",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            script,
        ],
        capture_output=True,
        text=True,
        check=False,
        cwd="/mnt/c" if Path("/mnt/c").is_dir() else None,
        env=env,
    )
    return windows_to_wsl((result.stdout or "").strip())


def get_open_file_name(parent, title: str, suggested: str = "", filters: str = "") -> tuple[str, str]:
    if windows_hosted():
        path = _windows_dialog("open", title, suggested, filters, _initial_dir("open", suggested))
        _remember("open", path)
        return path, filters
    from PySide6.QtWidgets import QFileDialog

    start = suggested or _initial_dir("open", suggested)
    path, selected = QFileDialog.getOpenFileName(parent, title, start, _qt_filter(filters))
    _remember("open", path)
    return path, selected


def get_save_file_name(parent, title: str, suggested: str = "", filters: str = "") -> tuple[str, str]:
    start = suggested
    if suggested and not Path(suggested).is_absolute():
        start = str(Path(_initial_dir("save", suggested)) / Path(suggested).name)
    elif not suggested:
        start = str(exports_root())
    if windows_hosted():
        path = _windows_dialog("save", title, start, filters, str(Path(start).parent if start else exports_root()))
        _remember("save", path)
        return path, filters
    from PySide6.QtWidgets import QFileDialog

    path, selected = QFileDialog.getSaveFileName(parent, title, start, _qt_filter(filters))
    _remember("save", path)
    return path, selected


def get_existing_directory(parent, title: str, suggested: str = "") -> str:
    start = suggested or _initial_dir("dir", suggested)
    if windows_hosted():
        path = _windows_dialog("dir", title, "", "", start)
        _remember("dir", path)
        return path
    from PySide6.QtWidgets import QFileDialog

    path = QFileDialog.getExistingDirectory(parent, title, start)
    _remember("dir", path)
    return path


def dialog_self_test() -> dict[str, str]:
    samples = {
        "spaces": r"C:\Users\Public\RF Atlas Path Test\export file.csv",
        "unicode": r"C:\Users\Public\RF Atlas Path Test\café-数据.csv",
        "external": r"D:\RF Atlas Exports\report.html",
    }
    translated = {key: windows_to_wsl(value) for key, value in samples.items()}
    return {
        "windows_hosted": str(windows_hosted()),
        "powershell": str(POWERSHELL.is_file()),
        "wslpath": str(WSLPATH.is_file()),
        **{f"path_{key}": value for key, value in translated.items()},
        "roundtrip_spaces": wsl_to_windows(translated["spaces"]),
    }
