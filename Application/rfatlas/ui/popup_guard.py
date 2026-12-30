"""Close QComboBox and QMenu popup surfaces after selection and window changes.

On WSLg/Wayland, QComboBox accepts a mouse selection and updates the current
index, but the QComboBoxPrivateContainer popup surface can remain mapped.
Qt then treats the combo as closed while the compositor still shows the menu.
hidePopup() does not unmap that leftover surface. Destroying the container's
native handle does, and the combo can open again afterwards.

QMenu export popups use the same Wayland popup lifecycle. Selection, Escape,
outside clicks and window closure must hide the menu and destroy any leftover
native surface.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication, QComboBox, QMenu, QWidget


def _popup_container(combo: QComboBox) -> QWidget | None:
    view = combo.view()
    if view is None:
        return None
    popup = view.window()
    if popup is None or popup is combo:
        return None
    if popup.windowType() != Qt.WindowType.Popup:
        return None
    return popup


def _destroy_popup_surface(popup: QWidget) -> None:
    """Unmap a Wayland popup whose Qt visibility is already false."""
    popup.hide()
    popup.setVisible(False)
    handle = popup.windowHandle()
    if handle is not None:
        handle.setVisible(False)
        handle.destroy()


def _is_popup_window(window: QWidget) -> bool:
    if window.windowType() == Qt.WindowType.Popup:
        return True
    return window.metaObject().className() in {"QComboBoxPrivateContainer", "QMenu"}


def _unmap_hidden_combo_surfaces() -> None:
    app = QApplication.instance()
    if app is None:
        return
    active = app.activePopupWidget()
    for window in app.topLevelWidgets():
        if not _is_popup_window(window) and window.metaObject().className() != "QComboBoxPrivateContainer":
            continue
        if window.metaObject().className() != "QComboBoxPrivateContainer":
            continue
        if active is not None and (window is active or active.window() is window):
            continue
        handle = window.windowHandle()
        if handle is None:
            continue
        if window.isVisible() or handle.isVisible():
            continue
        _destroy_popup_surface(window)


def _unmap_hidden_menu_surfaces() -> None:
    app = QApplication.instance()
    if app is None:
        return
    active = app.activePopupWidget()
    for window in app.topLevelWidgets():
        if not isinstance(window, QMenu) and window.metaObject().className() != "QMenu":
            continue
        if active is not None and (window is active or active.window() is window):
            continue
        handle = window.windowHandle()
        visible = window.isVisible() or (handle is not None and handle.isVisible())
        if visible and active is window:
            continue
        if not visible:
            _destroy_popup_surface(window)


def _dismiss_combo(combo: QComboBox) -> None:
    try:
        combo.hidePopup()
        popup = _popup_container(combo)
        if popup is not None:
            handle = popup.windowHandle()
            if handle is not None and not popup.isVisible() and not handle.isVisible():
                _destroy_popup_surface(popup)
            elif popup.isVisible():
                popup.hide()
        _unmap_hidden_combo_surfaces()
    except RuntimeError:
        return


def _dismiss_menu(menu: QMenu) -> None:
    try:
        menu.hide()
        handle = menu.windowHandle()
        if handle is not None and not menu.isVisible() and not handle.isVisible():
            _destroy_popup_surface(menu)
        elif not menu.isVisible():
            _destroy_popup_surface(menu)
        _unmap_hidden_menu_surfaces()
    except RuntimeError:
        return


def prepare_menu(menu: QMenu) -> QMenu:
    """Hook a QMenu so WSLg leftover popup surfaces are dismissed after use."""
    if menu.property("rfatlas_popup_guard"):
        return menu
    menu.setProperty("rfatlas_popup_guard", True)
    menu.aboutToHide.connect(lambda current=menu: _dismiss_menu(current))
    menu.triggered.connect(lambda *_args, current=menu: _dismiss_menu(current))
    return menu


def close_combo_popups(root: QWidget | None = None) -> None:
    app = QApplication.instance()
    if app is None:
        return
    widgets = root.findChildren(QComboBox) if root is not None else app.allWidgets()
    for widget in widgets:
        if isinstance(widget, QComboBox):
            _dismiss_combo(widget)
    menus = root.findChildren(QMenu) if root is not None else [
        widget for widget in app.allWidgets() if isinstance(widget, QMenu)
    ]
    for menu in menus:
        if isinstance(menu, QMenu):
            _dismiss_menu(menu)
    for window in app.topLevelWidgets():
        if window is root:
            continue
        if window.windowType() == Qt.WindowType.Popup or isinstance(window, QMenu):
            if window.isVisible() or (window.windowHandle() is not None and window.windowHandle().isVisible()):
                window.hide()
            if not window.isVisible():
                _destroy_popup_surface(window)
    _unmap_hidden_combo_surfaces()
    _unmap_hidden_menu_surfaces()


class ComboPopupGuard(QObject):
    """Application-wide combo and menu popup lifecycle guard."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._root = parent if isinstance(parent, QWidget) else None
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self._hook_existing()

    def detach(self) -> None:
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self._root = None

    def _root_active(self) -> bool:
        root = self._root
        if root is None:
            return False
        try:
            return bool(root.isVisible())
        except RuntimeError:
            return False

    def _hook_existing(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        for widget in app.allWidgets():
            self._hook_combo(widget)
            self._hook_menu(widget)

    def _hook_combo(self, widget) -> None:
        if not isinstance(widget, QComboBox):
            return
        if widget.property("rfatlas_popup_guard"):
            return
        widget.setProperty("rfatlas_popup_guard", True)
        widget.activated.connect(lambda *_args, combo=widget: self._close_after_choice(combo))
        model = widget.model()
        if model is not None:
            model.modelAboutToBeReset.connect(lambda combo=widget: combo.hidePopup())

    def _hook_menu(self, widget) -> None:
        if isinstance(widget, QMenu):
            prepare_menu(widget)

    def _close_after_choice(self, combo: QComboBox) -> None:
        _dismiss_combo(combo)
        self._schedule_close(combo)

    def _schedule_close(self, combo: QComboBox) -> None:
        QTimer.singleShot(0, lambda: self._close_combo(combo))
        QTimer.singleShot(40, lambda: self._close_combo(combo))

    def _close_combo(self, combo: QComboBox) -> None:
        _dismiss_combo(combo)

    def _close_orphaned_popups(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        if app.activePopupWidget() is not None:
            return
        close_combo_popups(self._root)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if not self._root_active():
            return False
        etype = event.type()
        if etype == QEvent.Type.ChildAdded:
            child = event.child()
            self._hook_combo(child)
            self._hook_menu(child)
        elif isinstance(watched, QComboBox) and etype in {
            QEvent.Type.Show,
            QEvent.Type.Polish,
            QEvent.Type.Hide,
        }:
            self._hook_combo(watched)
            if etype == QEvent.Type.Hide:
                _dismiss_combo(watched)
        elif isinstance(watched, QMenu) and etype in {
            QEvent.Type.Show,
            QEvent.Type.Polish,
            QEvent.Type.Hide,
        }:
            self._hook_menu(watched)
            if etype == QEvent.Type.Hide:
                _dismiss_menu(watched)
        elif etype == QEvent.Type.WindowDeactivate:
            if isinstance(watched, QWidget) and watched.isWindow():
                # Opening a combo popup deactivates the main window on Wayland.
                # Only dismiss leftover surfaces that Qt no longer treats as active.
                QTimer.singleShot(0, self._close_orphaned_popups)
        elif etype in {
            QEvent.Type.Hide,
            QEvent.Type.Close,
            QEvent.Type.Move,
            QEvent.Type.Resize,
        }:
            if isinstance(watched, QWidget) and watched.isWindow() and watched.windowType() != Qt.WindowType.Popup:
                QTimer.singleShot(0, lambda: close_combo_popups(self._root))
        elif etype == QEvent.Type.WindowStateChange:
            QTimer.singleShot(0, lambda: close_combo_popups(self._root))
        elif etype == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            QTimer.singleShot(0, lambda: close_combo_popups(self._root))
        elif etype == QEvent.Type.MouseButtonPress:
            app = QApplication.instance()
            popup = app.activePopupWidget() if app is not None else None
            if popup is not None:
                pos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                if not popup.geometry().contains(pos):
                    QTimer.singleShot(0, lambda: close_combo_popups(self._root))
        return False
