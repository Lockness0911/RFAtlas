"""Modal acquisition profile settings."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class AcquisitionSettingsDialog(QDialog):
    """Standard modal dialog: Save and Close, Escape, and the window X all finish it."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Acquisition settings")
        self.setModal(True)
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        root = QVBoxLayout(self)
        self._body = QVBoxLayout()
        root.addLayout(self._body)
        self._buttons = QDialogButtonBox()
        self._save_close = QPushButton("Save and Close")
        self._save_close.setDefault(True)
        self._buttons.addButton(self._save_close, QDialogButtonBox.ButtonRole.AcceptRole)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        root.addWidget(self._buttons)

    def set_content(self, widget: QWidget) -> None:
        while self._body.count():
            item = self._body.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
        self._body.addWidget(widget)

    def save_and_close_button(self) -> QPushButton:
        return self._save_close
