"""RF Atlas application, user-data, settings and log path resolution."""

from __future__ import annotations

import os
from pathlib import Path

USER_DATA_DIRS = (
    "FloorPlans",
    "Surveys",
    "Sessions",
    "ConnectionDiagnostics",
    "Exports",
    "Reports",
)

LEGACY_ENV = {
    "RFATLAS_ROOT": "WRDT_ROOT",
    "RFATLAS_WINDOWS_LAUNCHER": "WRDT_WINDOWS_LAUNCHER",
    "RFATLAS_LINUX_INSTALL": "WRDT_LINUX_INSTALL",
    "RFATLAS_USER_DATA": "WRDT_USER_DATA",
    "RFATLAS_SETTINGS": "WRDT_SETTINGS",
    "RFATLAS_LOG_DIR": "WRDT_LOG_DIR",
    "RFATLAS_DRIVER_PROFILE": "WRDT_DRIVER_PROFILE",
    "RFATLAS_DRIVER_KO": "WRDT_DRIVER_KO",
}


def env_value(name: str) -> str:
    raw = os.environ.get(name, "").strip()
    if raw:
        return raw
    legacy = LEGACY_ENV.get(name)
    if legacy:
        return os.environ.get(legacy, "").strip()
    return ""


def default_rfatlas_root() -> Path:
    """Repo or install root: parent of ``Application/``."""
    return Path(__file__).resolve().parents[2]


def branding_icon() -> Path | None:
    root = rfatlas_root()
    for relative in (
        Path("Application") / "branding" / "rfatlas.ico",
        Path("Application") / "branding" / "rfatlas.png",
    ):
        path = root / relative
        if path.is_file():
            return path
    return None


def rfatlas_root() -> Path:
    raw = env_value("RFATLAS_ROOT")
    if raw:
        return Path(raw)
    return default_rfatlas_root()


def windows_hosted() -> bool:
    return env_value("RFATLAS_WINDOWS_LAUNCHER") == "1"


def installed_rf_atlas() -> bool:
    """True for a packaged RF Atlas install, including Windows-hosted launches."""
    if env_value("RFATLAS_LINUX_INSTALL") == "1":
        return True
    return (rfatlas_root() / "rfatlas_install.json").is_file()


def linux_installed() -> bool:
    if env_value("RFATLAS_LINUX_INSTALL") == "1":
        return True
    root = rfatlas_root()
    marker = root / "rfatlas_install.json"
    legacy_marker = root / "wrdt_install.json"
    return (marker.is_file() or legacy_marker.is_file()) and not windows_hosted()


def linux_documents_dir() -> Path:
    home = Path.home()
    try:
        import subprocess

        result = subprocess.run(
            ["xdg-user-dir", "DOCUMENTS"],
            capture_output=True,
            text=True,
            check=False,
        )
        text = (result.stdout or "").strip()
        if text:
            path = Path(text)
            if path != home:
                return path
    except OSError:
        pass
    return home / "Documents"


def _prefer_existing(primary: Path, legacy: Path) -> Path:
    if primary.exists() or not legacy.exists():
        return primary
    return legacy


def user_data_root() -> Path:
    raw = env_value("RFATLAS_USER_DATA")
    if raw:
        return Path(raw)
    if linux_installed() or windows_hosted():
        documents = linux_documents_dir() if linux_installed() and not windows_hosted() else Path.home() / "Documents"
        if windows_hosted():
            # Windows launcher supplies the Documents path through RFATLAS_USER_DATA.
            documents = Path.home() / "Documents"
        return _prefer_existing(documents / "RF Atlas", documents / "WRDT")
    return rfatlas_root() / "Data"


def settings_root() -> Path:
    raw = env_value("RFATLAS_SETTINGS")
    if raw:
        return Path(raw)
    if windows_hosted():
        return _prefer_existing(
            user_data_root().parent / ".rfatlas-settings",
            user_data_root().parent / ".wrdt-settings",
        )
    if linux_installed():
        config_home = os.environ.get("XDG_CONFIG_HOME")
        base = Path(config_home) if config_home else Path.home() / ".config"
        return _prefer_existing(base / "rfatlas", base / "wrdt")
    return rfatlas_root() / "Data"


def logs_root() -> Path:
    raw = env_value("RFATLAS_LOG_DIR")
    if raw:
        return Path(raw)
    if linux_installed():
        state_home = os.environ.get("XDG_STATE_HOME")
        base = Path(state_home) if state_home else Path.home() / ".local" / "state"
        return _prefer_existing(base / "rfatlas", base / "wrdt")
    return rfatlas_root() / "Logs"


def ensure_user_data() -> Path:
    root = user_data_root()
    root.mkdir(parents=True, exist_ok=True)
    for name in USER_DATA_DIRS:
        (root / name).mkdir(parents=True, exist_ok=True)
    settings_root().mkdir(parents=True, exist_ok=True)
    logs_root().mkdir(parents=True, exist_ok=True)
    return root


def exports_root() -> Path:
    path = user_data_root() / "Exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def reports_root() -> Path:
    path = user_data_root() / "Reports"
    path.mkdir(parents=True, exist_ok=True)
    return path
