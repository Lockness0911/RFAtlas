"""RF Atlas entry point."""

import os
import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from rfatlas.data_paths import branding_icon, ensure_user_data
from rfatlas.desktop_identity import DESKTOP_ID, ensure_desktop_identity
from rfatlas.diagnostics.crash_log import enable_crash_diagnostics
from rfatlas.ui.main_window import MainWindow


def main():
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        sys.stderr.write("RF Atlas must not run as root.\n")
        return 1
    ensure_user_data()
    enable_crash_diagnostics()
    ensure_desktop_identity()
    QApplication.setDesktopFileName(DESKTOP_ID)
    app = QApplication(sys.argv)
    app.setApplicationName("RF Atlas")
    app.setApplicationDisplayName("RF Atlas — Wireless & RF Diagnostics")
    app.setDesktopFileName(DESKTOP_ID)
    icon_path = branding_icon()
    if icon_path is not None:
        app.setWindowIcon(QIcon(str(icon_path)))

    window = MainWindow()
    window.show()
    from rfatlas.ui.popup_guard import ComboPopupGuard

    if not hasattr(window, "_popup_guard"):
        window._popup_guard = ComboPopupGuard(window)

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
