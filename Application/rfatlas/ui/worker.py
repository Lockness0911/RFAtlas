"""Persistent background diagnostic acquisition worker."""

from PySide6.QtCore import QObject, Signal, Slot

from rfatlas.acquisition.controller import AcquisitionController
from rfatlas.hardware.errors import (
    AcquisitionError,
    ChannelSwitchError,
    HardwareError,
)


class AcquisitionWorker(QObject):
    """Serialises hardware captures on one long-lived thread."""

    result = Signal(object)
    error = Signal(str)
    idle = Signal()

    capture_requested = Signal(str, int)
    recover_requested = Signal()
    startup_requested = Signal()

    def __init__(self, controller: AcquisitionController):
        super().__init__()
        self.controller = controller
        self.capture_requested.connect(self._run_capture)
        self.recover_requested.connect(self._run_recover)
        self.startup_requested.connect(self._run_startup)

    @Slot()
    def _run_startup(self):
        try:
            if not getattr(self.controller, "hardware_available", True):
                self.result.emit(
                    {
                        "engine": "startup",
                        "ok": False,
                        "hardware_available": False,
                    }
                )
                return
            self.controller.ensure_startup_ready()
            self.result.emit({"engine": "startup", "ok": True, "hardware_available": True})
        except ChannelSwitchError as exc:
            self.error.emit(f"[channel] {exc.detail()}")
        except HardwareError as exc:
            self.error.emit(f"[startup] {exc}")
        finally:
            self.idle.emit()

    @Slot(str, int)
    def _run_capture(self, engine: str, path: int = 0):
        try:
            result = self.controller.capture(engine, path)
            self.result.emit(result)
        except ChannelSwitchError as exc:
            self.error.emit(f"[channel] {exc.detail()}")
        except AcquisitionError as exc:
            self.error.emit(exc.user_message())
        except HardwareError as exc:
            self.error.emit(f"[acquisition] {exc}")
        finally:
            self.idle.emit()

    @Slot()
    def _run_recover(self):
        try:
            noise = self.controller.recover()
            self.result.emit(
                {
                    "engine": "recover",
                    "noise": noise,
                }
            )
        except HardwareError as exc:
            self.error.emit(f"[recovery] {exc}")
        finally:
            self.idle.emit()

    @Slot(str, int)
    def request_capture(self, engine: str, path: int = 0):
        self.capture_requested.emit(engine, path)

    @Slot()
    def request_recover(self):
        self.recover_requested.emit()

    @Slot()
    def request_startup(self):
        self.startup_requested.emit()