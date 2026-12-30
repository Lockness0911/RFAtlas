"""Floor Plan tab — simple document UI + editor."""

from __future__ import annotations

import zipfile
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from rfatlas.floorplans.image_assist import suggest_rooms_from_image
from rfatlas.floorplans.geometry import room_dimensions
from rfatlas.floorplans.layout_builder import MIN_ROOM_M, create_rect_room, sync_auto_walls
from rfatlas.floorplans.models import Floor, FloorPlanDocument, Point2D, new_id
from rfatlas.floorplans.store import FloorPlanStore
from rfatlas.ui.floor_plan.editor import FloorPlanEditor
from rfatlas.ui.room_wizard import RoomWizard


class FloorPlanTab(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.store = FloorPlanStore()
        self._dirty = False

        root = QHBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)

        # --- Document sidebar ---
        side = QVBoxLayout()
        side.addWidget(QLabel("Floor plans"))
        self.plan_list = QListWidget()
        self.plan_list.setMinimumWidth(180)
        self.plan_list.currentItemChanged.connect(self._open_selected_plan)
        side.addWidget(self.plan_list, stretch=1)

        self.btn_new_plan = QPushButton("New")
        self.btn_new_plan.clicked.connect(self._new_plan)
        side.addWidget(self.btn_new_plan)
        self.btn_save_plan = QPushButton("Save")
        self.btn_save_plan.clicked.connect(self._save_plan)
        side.addWidget(self.btn_save_plan)
        self.btn_rename_plan = QPushButton("Rename")
        self.btn_rename_plan.clicked.connect(self._rename_plan)
        side.addWidget(self.btn_rename_plan)
        self.btn_dup_plan = QPushButton("Duplicate")
        self.btn_dup_plan.clicked.connect(self._duplicate_plan)
        side.addWidget(self.btn_dup_plan)
        self.btn_delete_plan = QPushButton("Delete plan…")
        self.btn_delete_plan.clicked.connect(self._delete_saved_plan)
        side.addWidget(self.btn_delete_plan)

        side_w = QWidget()
        side_w.setLayout(side)
        side_w.setMaximumWidth(220)

        # --- Editor column ---
        main = QVBoxLayout()
        main.setSpacing(6)

        self.editor = FloorPlanEditor()
        self.editor.set_commit_hook(self._mark_dirty)
        self.editor.status_message.connect(self._set_status)
        self.editor.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

        tools_host = QScrollArea()
        tools_host.setWidgetResizable(True)
        tools_host.setMaximumHeight(72)
        tools_host.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        tools_host.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tools_inner = QWidget()
        tools = QHBoxLayout(tools_inner)
        tools.setContentsMargins(4, 4, 4, 4)

        self.btn_select = QPushButton("Select")
        self.btn_select.setCheckable(True)
        self.btn_select.setChecked(True)
        self.btn_select.clicked.connect(lambda: self._set_tool("select"))
        tools.addWidget(self.btn_select)

        self.btn_add_room = QPushButton("Add room…")
        self.btn_add_room.clicked.connect(self._add_room_wizard)
        tools.addWidget(self.btn_add_room)

        self.btn_door = QPushButton("Door")
        self.btn_door.clicked.connect(lambda: self._set_tool("door"))
        tools.addWidget(self.btn_door)
        self.btn_window = QPushButton("Window")
        self.btn_window.clicked.connect(lambda: self._set_tool("window"))
        tools.addWidget(self.btn_window)
        self.btn_router = QPushButton("Router")
        self.btn_router.clicked.connect(lambda: self._set_tool("router"))
        tools.addWidget(self.btn_router)
        self.btn_mesh = QPushButton("Mesh AP")
        self.btn_mesh.clicked.connect(lambda: self._set_tool("mesh"))
        tools.addWidget(self.btn_mesh)

        self.btn_del_obj = QPushButton("Delete selected")
        self.btn_del_obj.clicked.connect(self.editor.delete_selected)
        tools.addWidget(self.btn_del_obj)

        self.btn_undo = QPushButton("Undo")
        self.btn_undo.clicked.connect(self.editor.undo)
        tools.addWidget(self.btn_undo)
        self.btn_redo = QPushButton("Redo")
        self.btn_redo.clicked.connect(self.editor.redo)
        tools.addWidget(self.btn_redo)

        self.btn_fit = QPushButton("Fit")
        self.btn_fit.clicked.connect(self.editor.fit)
        tools.addWidget(self.btn_fit)

        tools.addStretch()
        tools_host.setWidget(tools_inner)
        main.addWidget(tools_host)

        floor_row = QHBoxLayout()
        floor_row.addWidget(QLabel("Floor"))
        self.floor_combo = QComboBox()
        self.floor_combo.currentIndexChanged.connect(self._floor_changed)
        floor_row.addWidget(self.floor_combo)
        self.btn_add_floor = QPushButton("+ Floor")
        self.btn_add_floor.clicked.connect(self._add_floor)
        floor_row.addWidget(self.btn_add_floor)
        floor_row.addStretch()
        main.addLayout(floor_row)

        props = QGroupBox("Selection")
        props_form = QFormLayout(props)
        self.sel_object = QLabel("—")
        props_form.addRow("Object", self.sel_object)
        self.spin_room_w = QDoubleSpinBox()
        self.spin_room_w.setRange(MIN_ROOM_M, 200.0)
        self.spin_room_w.setDecimals(2)
        self.spin_room_w.setSuffix(" m")
        self.spin_room_l = QDoubleSpinBox()
        self.spin_room_l.setRange(MIN_ROOM_M, 200.0)
        self.spin_room_l.setDecimals(2)
        self.spin_room_l.setSuffix(" m")
        props_form.addRow("Width", self.spin_room_w)
        props_form.addRow("Length", self.spin_room_l)
        self.sel_hint = QLabel("")
        self.sel_hint.setWordWrap(True)
        props_form.addRow(self.sel_hint)
        main.addWidget(props)

        self._props_block = False
        self._selected_room_id: str | None = None
        self._last_props_commit: tuple[str, float, float] | None = None
        self.spin_room_w.editingFinished.connect(self._props_room_size_commit)
        self.spin_room_l.editingFinished.connect(self._props_room_size_commit)
        self.spin_room_w.valueChanged.connect(self._props_room_size_commit)
        self.spin_room_l.valueChanged.connect(self._props_room_size_commit)
        self.editor.selection_changed.connect(self._on_selection_changed)

        main.addWidget(self.editor, stretch=1)

        adv = QGroupBox("Advanced")
        adv.setCheckable(True)
        adv.setChecked(False)
        adv_l = QHBoxLayout(adv)
        self.btn_import = QPushButton("Import image…")
        self.btn_import.clicked.connect(self._import_image)
        adv_l.addWidget(self.btn_import)
        self.btn_import_archive = QPushButton("Import archive…")
        self.btn_import_archive.clicked.connect(self._import_archive)
        adv_l.addWidget(self.btn_import_archive)
        self.btn_export = QPushButton("Export archive…")
        self.btn_export.clicked.connect(self._export_plan)
        adv_l.addWidget(self.btn_export)
        self.btn_rot_l = QPushButton("Rotate −15°")
        self.btn_rot_l.clicked.connect(lambda: self.editor.rotate_selection(-15))
        adv_l.addWidget(self.btn_rot_l)
        self.btn_rot_r = QPushButton("Rotate +15°")
        self.btn_rot_r.clicked.connect(lambda: self.editor.rotate_selection(15))
        adv_l.addWidget(self.btn_rot_r)
        self.btn_flip = QPushButton("Flip door")
        self.btn_flip.clicked.connect(self.editor.flip_door)
        adv_l.addWidget(self.btn_flip)
        adv_l.addStretch()
        main.addWidget(adv)

        self.status = QLabel("Create or open a floor plan.")
        self.status.setWordWrap(True)
        main.addWidget(self.status)

        # Wire delete after editor exists (sidebar delete plan is separate)
        main_w = QWidget()
        main_w.setLayout(main)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(side_w)
        split.addWidget(main_w)
        split.setStretchFactor(1, 1)
        root.addWidget(split)

        self.refresh_plan_list()
        self._update_undo_buttons()

    @property
    def _doc(self) -> FloorPlanDocument | None:
        return self.editor._doc

    @property
    def canvas(self) -> FloorPlanEditor:
        """Compat alias for startup tests."""
        return self.editor

    def _set_status(self, text: str) -> None:
        self.status.setText(text)

    def _mark_dirty(self) -> None:
        self._dirty = True
        self._update_undo_buttons()

    def _update_undo_buttons(self) -> None:
        self.btn_undo.setEnabled(self.editor.can_undo())
        self.btn_redo.setEnabled(self.editor.can_redo())

    def _set_tool(self, tool: str) -> None:
        self.btn_select.setChecked(tool == "select")
        self.editor.set_tool(tool)
        self.status.setText(f"Tool: {tool.capitalize()}")

    def _on_selection_changed(self, kind: str, obj_id: str) -> None:
        self._props_block = True
        self.spin_room_w.blockSignals(True)
        self.spin_room_l.blockSignals(True)
        self._selected_room_id = None
        self.spin_room_w.setEnabled(False)
        self.spin_room_l.setEnabled(False)
        if kind == "room" and obj_id:
            room = self.editor._room(obj_id)
            if room and room.shape == "rect":
                w, h = room_dimensions(room)
                self.sel_object.setText(room.name)
                self.spin_room_w.setValue(w)
                self.spin_room_l.setValue(h)
                self.spin_room_w.setEnabled(True)
                self.spin_room_l.setEnabled(True)
                self._selected_room_id = obj_id
                self.sel_hint.setText("Edit size here or drag corner handles.")
            else:
                self.sel_object.setText(room.name if room else "Room")
                self.sel_hint.setText("")
        elif kind in ("door", "window") and obj_id:
            fl = self.editor.current_floor()
            opening = next(
                (o for o in (fl.openings if fl else []) if o.opening_id == obj_id),
                None,
            )
            label = kind.capitalize()
            self.sel_object.setText(label)
            if opening and opening.wall_id:
                self.sel_hint.setText(
                    f"{label} is wall-locked; rotation follows the wall. "
                    "Use Flip door for swing."
                )
            else:
                self.sel_hint.setText(f"{label} is free; rotate with R or Advanced.")
        elif kind in ("router", "mesh") and obj_id:
            self.sel_object.setText("Router" if kind == "router" else "Mesh AP")
            self.sel_hint.setText("Free rotation with R or Advanced.")
        else:
            self.sel_object.setText("—")
            self.sel_hint.setText("")
        allowed, hint = self.editor.rotation_policy()
        self.btn_rot_l.setEnabled(allowed)
        self.btn_rot_r.setEnabled(allowed)
        if not allowed and hint and kind in ("door", "window"):
            self.sel_hint.setText(hint)
        self.spin_room_w.blockSignals(False)
        self.spin_room_l.blockSignals(False)
        self._props_block = False

    def _props_room_size_commit(self) -> None:
        if self._props_block or not self._selected_room_id:
            return
        rid = self._selected_room_id
        w, h = self.spin_room_w.value(), self.spin_room_l.value()
        key = (rid, round(w, 4), round(h, 4))
        if key == self._last_props_commit:
            return
        self._last_props_commit = key
        self.editor.set_room_dimensions(rid, w, h)
        self._mark_dirty()
        self._sync_room_props_from_model(rid)

    def _sync_room_props_from_model(self, room_id: str) -> None:
        room = self.editor._room(room_id)
        if not room or room.shape != "rect":
            return
        w, h = room_dimensions(room)
        self._props_block = True
        self.spin_room_w.blockSignals(True)
        self.spin_room_l.blockSignals(True)
        self.spin_room_w.setValue(w)
        self.spin_room_l.setValue(h)
        self.spin_room_w.setEnabled(True)
        self.spin_room_l.setEnabled(True)
        self.spin_room_w.blockSignals(False)
        self.spin_room_l.blockSignals(False)
        self._selected_room_id = room_id
        self._props_block = False

    def refresh_plan_list(self) -> None:
        cur = self._doc.plan_id if self._doc else None
        self.plan_list.blockSignals(True)
        self.plan_list.clear()
        for doc in self.store.list_plans():
            item = QListWidgetItem(doc.title)
            item.setData(Qt.ItemDataRole.UserRole, doc.plan_id)
            self.plan_list.addItem(item)
            if doc.plan_id == cur:
                self.plan_list.setCurrentItem(item)
        self.plan_list.blockSignals(False)

    def _new_plan(self) -> None:
        title, ok = QInputDialog.getText(self, "New floor plan", "Name:")
        if not ok or not title.strip():
            return
        doc = self.store.create(title=title.strip())
        self._load(doc)

    def _open_selected_plan(self, item: QListWidgetItem | None, _prev) -> None:
        if not item:
            return
        pid = item.data(Qt.ItemDataRole.UserRole)
        try:
            doc = self.store.load(pid)
        except OSError as exc:
            QMessageBox.warning(self, "Open", str(exc))
            return
        self._load(doc)

    def _load(self, doc: FloorPlanDocument | None) -> None:
        self._dirty = False
        fid = doc.floors[0].floor_id if doc.floors else None
        self.editor.load(doc, fid)
        self._populate_floors()
        self.status.setText(f"Editing “{doc.title}”.")
        self.refresh_plan_list()

    def _populate_floors(self) -> None:
        self.floor_combo.blockSignals(True)
        self.floor_combo.clear()
        if self._doc:
            for fl in sorted(self._doc.floors, key=lambda f: f.level_index):
                self.floor_combo.addItem(fl.name, fl.floor_id)
        self.floor_combo.blockSignals(False)

    def _floor_changed(self) -> None:
        if not self._doc:
            return
        fid = self.floor_combo.currentData()
        if fid:
            self.editor.set_floor(str(fid))

    def _add_floor(self) -> None:
        if not self._doc:
            return
        name, ok = QInputDialog.getText(self, "Floor", "Name:")
        if not ok:
            return
        level = max((f.level_index for f in self._doc.floors), default=-1) + 1
        fl = Floor(floor_id=new_id("floor"), name=name or f"Level {level}", level_index=level)
        self._doc.floors.append(fl)
        self._populate_floors()
        self.floor_combo.setCurrentIndex(self.floor_combo.count() - 1)

    def _add_room_wizard(self) -> None:
        if not self._doc:
            QMessageBox.information(self, "Add room", "Create or open a floor plan first.")
            return
        wiz = RoomWizard(self)
        if wiz.exec() != QDialog.DialogCode.Accepted:
            return
        fl = self.editor.current_floor()
        if not fl:
            return
        room = create_rect_room(
            name=wiz.room_name(),
            width_m=wiz.width_m(),
            height_m=wiz.length_m(),
            floor=fl,
        )
        self.editor.add_room(room)
        self._save_silent()

    def _save_plan(self) -> None:
        if not self._doc:
            QMessageBox.information(self, "Save", "Nothing to save.")
            return
        self.store.save(self._doc)
        self._dirty = False
        self.refresh_plan_list()
        self.status.setText("Saved.")

    def _save_silent(self) -> None:
        if self._doc:
            self.store.save(self._doc)
            self._dirty = False

    def _rename_plan(self) -> None:
        if not self._doc:
            return
        title, ok = QInputDialog.getText(self, "Rename", "Title:", text=self._doc.title)
        if ok and title.strip():
            doc = self.store.rename_plan(self._doc.plan_id, title)
            self.editor._doc = doc
            self.refresh_plan_list()
            self.status.setText(f"Renamed to “{doc.title}”.")

    def _duplicate_plan(self) -> None:
        if not self._doc:
            return
        copy = self.store.duplicate(self._doc.plan_id)
        self._load(copy)

    def _delete_saved_plan(self) -> None:
        item = self.plan_list.currentItem()
        if not item:
            QMessageBox.information(self, "Delete", "Select a floor plan in the list.")
            return
        pid = item.data(Qt.ItemDataRole.UserRole)
        title = item.text()
        if (
            QMessageBox.question(
                self,
                "Delete floor plan",
                f"Permanently delete “{title}” and all its files?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.store.delete(pid)
        if self._doc and self._doc.plan_id == pid:
            self.editor.load(None)
            self._populate_floors()
        self.refresh_plan_list()
        self.status.setText("Floor plan deleted.")

    def _import_image(self) -> None:
        if not self._doc:
            return
        from rfatlas.ui.file_dialogs import get_open_file_name

        path, _ = get_open_file_name(
            self, "Image", "", "Images (*.png *.jpg *.jpeg *.bmp)"
        )
        if not path:
            return
        width_m, ok = QInputDialog.getDouble(
            self, "Scale", "Image width in metres:", 10.0, 0.5, 500.0, 2
        )
        if not ok:
            return
        dest = self.store.import_background(self._doc.plan_id, Path(path))
        fl = self.editor.current_floor()
        if fl:
            from rfatlas.floorplans.models import BackgroundImage

            fl.background = BackgroundImage(
                filename=dest.name,
                origin=Point2D(0, 0),
                width_m=float(width_m),
            )
            self.editor.rebuild_scene()
            self.editor.fit()
            self._save_silent()

    def _import_archive(self) -> None:
        from rfatlas.ui.file_dialogs import get_open_file_name

        path, _ = get_open_file_name(
            self, "Import floor plan archive", "", "Zip (*.zip)"
        )
        if not path:
            return
        try:
            doc = self.store.import_archive(Path(path))
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            QMessageBox.warning(self, "Import archive", str(exc))
            return
        self._load(doc)
        self.status.setText(f"Imported “{doc.title}”.")

    def _export_plan(self) -> None:
        if not self._doc:
            return
        from rfatlas.ui.file_dialogs import get_save_file_name

        path, _ = get_save_file_name(
            self, "Export archive", f"{self._doc.plan_id}.zip", "Zip (*.zip)"
        )
        if path:
            self.store.export_archive(self._doc.plan_id, Path(path))
            QMessageBox.information(self, "Export", f"Saved {path}")