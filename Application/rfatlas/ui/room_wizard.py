"""Create Room wizard with live preview."""

from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QBrush, QColor, QPen, QPolygonF
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGraphicsScene,
    QGraphicsView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from rfatlas.floorplans.layout_builder import ROOM_TEMPLATES, clamp_room_size


class RoomWizard(QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Create room")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Enter the room size in metres. Walls are added automatically."
            )
        )

        form = QFormLayout()
        self.template_combo = QComboBox()
        for key in ROOM_TEMPLATES:
            self.template_combo.addItem(key, key)
        self.template_combo.currentIndexChanged.connect(self._apply_template)
        form.addRow("Template", self.template_combo)

        self.name_edit = QLineEdit("Living room")
        form.addRow("Room name", self.name_edit)

        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.5, 80.0)
        self.width_spin.setDecimals(2)
        self.width_spin.setSuffix(" m")
        self.width_spin.setValue(5.0)
        self.width_spin.valueChanged.connect(self._update_preview)
        form.addRow("Width", self.width_spin)

        self.length_spin = QDoubleSpinBox()
        self.length_spin.setRange(0.5, 80.0)
        self.length_spin.setDecimals(2)
        self.length_spin.setSuffix(" m")
        self.length_spin.setValue(4.0)
        self.length_spin.valueChanged.connect(self._update_preview)
        form.addRow("Length", self.length_spin)

        layout.addLayout(form)

        layout.addWidget(QLabel("Preview"))
        self.preview = QGraphicsView()
        self.preview.setMinimumHeight(180)
        self.preview_scene = QGraphicsScene(self)
        self.preview.setScene(self.preview_scene)
        self.preview.setBackgroundBrush(QColor("#0f172a"))
        layout.addWidget(self.preview)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._apply_template()

    def _apply_template(self) -> None:
        key = str(self.template_combo.currentData())
        name, w, h = ROOM_TEMPLATES.get(key, ROOM_TEMPLATES["Custom"])
        if key != "Custom":
            self.name_edit.setText(name)
            self.width_spin.setValue(w)
            self.length_spin.setValue(h)
        self._update_preview()

    def _update_preview(self) -> None:
        w, h = clamp_room_size(self.width_spin.value(), self.length_spin.value())
        self.preview_scene.clear()
        pad = 0.8
        rect = QPolygonF(
            [
                QPointF(0, 0),
                QPointF(w, 0),
                QPointF(w, h),
                QPointF(0, h),
            ]
        )
        poly = self.preview_scene.addPolygon(
            rect,
            QPen(QColor("#38bdf8"), 0.08),
            QBrush(QColor(56, 189, 248, 60)),
        )
        _ = poly
        for x in range(int(w) + 1):
            self.preview_scene.addLine(x, 0, x, h, QPen(QColor(50, 60, 80, 100)))
        for y in range(int(h) + 1):
            self.preview_scene.addLine(0, y, w, y, QPen(QColor(50, 60, 80, 100)))
        label = self.preview_scene.addText(f"{w:.1f} m × {h:.1f} m")
        label.setDefaultTextColor(QColor("#e2e8f0"))
        label.setPos(w / 2 - 0.8, h / 2 - 0.2)
        self.preview.fitInView(
            -pad, -pad, w + 2 * pad, h + 2 * pad, Qt.AspectRatioMode.KeepAspectRatio
        )

    def room_name(self) -> str:
        return self.name_edit.text().strip() or "Room"

    def width_m(self) -> float:
        return self.width_spin.value()

    def length_m(self) -> float:
        return self.length_spin.value()