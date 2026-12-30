"""WSLg / Wayland desktop identity for the RF Atlas window and taskbar icon."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from rfatlas.data_paths import branding_icon, rfatlas_root

DESKTOP_ID = "rfatlas"
HICOLOR_SIZES = (16, 24, 32, 48, 64, 128, 256)


def branding_png() -> Path | None:
    root = rfatlas_root()
    for relative in (
        Path("Application") / "branding" / "rfatlas-256.png",
        Path("Application") / "branding" / "rfatlas.png",
    ):
        path = root / relative
        if path.is_file():
            return path
    icon = branding_icon()
    if icon is not None and icon.suffix.lower() == ".png":
        return icon
    return None


def _desktop_entry() -> str:
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=RF Atlas\n"
        "Comment=Wireless and RF Diagnostics\n"
        "Exec=python3 -m rfatlas\n"
        "Icon=rfatlas\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "StartupWMClass=rfatlas\n"
        "StartupNotify=true\n"
    )


def _write_text(path: Path, text: str) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        path.chmod(0o644)
        return True
    except OSError:
        return False


def _copy_file(src: Path, dest: Path) -> bool:
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
        dest.chmod(0o644)
        return True
    except OSError:
        return False


def _install_icons(data_home: Path) -> None:
    root = rfatlas_root() / "Application" / "branding"
    fallback = branding_png()
    destinations = [
        data_home / "icons",
        Path("/usr/local/share/icons"),
        Path("/usr/share/icons"),
        Path("/usr/local/share/pixmaps"),
        Path("/usr/share/pixmaps"),
    ]
    for dest_root in destinations:
        if fallback is not None:
            if dest_root.name == "pixmaps":
                _copy_file(fallback, dest_root / "rfatlas.png")
            else:
                _copy_file(fallback, dest_root / "rfatlas.png")
        for size in HICOLOR_SIZES:
            src = root / f"rfatlas-{size}.png"
            if not src.is_file():
                src = fallback
            if src is None:
                continue
            if dest_root.name == "pixmaps":
                continue
            _copy_file(src, dest_root / "hicolor" / f"{size}x{size}" / "apps" / "rfatlas.png")


def ensure_desktop_identity() -> Path | None:
    """Install desktop files WSLg can match to the Wayland app_id ``rfatlas``."""
    icon = branding_png()
    if icon is None:
        return None
    data_home = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    _install_icons(data_home)
    desktop_text = _desktop_entry()
    user_desktop = data_home / "applications" / f"{DESKTOP_ID}.desktop"
    _write_text(user_desktop, desktop_text)
    # WSLg looks up Wayland app_id in system application folders, not the user folder.
    for folder in (Path("/usr/local/share/applications"), Path("/usr/share/applications")):
        _write_text(folder / f"{DESKTOP_ID}.desktop", desktop_text)
    if user_desktop.is_file():
        return user_desktop
    system_desktop = Path("/usr/share/applications") / f"{DESKTOP_ID}.desktop"
    return system_desktop if system_desktop.is_file() else None
