"""Active recording coordinator (UI-agnostic)."""

from __future__ import annotations

from typing import Any, Callable

from rfatlas.sessions.models import RecordingContext, SessionManifest, SessionStatus
from rfatlas.sessions.serialize import recordable_engine
from rfatlas.sessions.store import SessionStore


class SessionRecorder:

    def __init__(self, store: SessionStore | None = None) -> None:
        self.store = store or SessionStore()
        self._active_session_id: str | None = None
        self._context = RecordingContext()
        self._listeners: list[Callable[[], None]] = []

    def on_state_changed(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _notify(self) -> None:
        for cb in self._listeners:
            cb()

    @property
    def active_session_id(self) -> str | None:
        return self._active_session_id

    def active_manifest(self) -> SessionManifest | None:
        if not self._active_session_id:
            return None
        return self.store.load_manifest(self._active_session_id)

    def is_recording(self) -> bool:
        manifest = self.active_manifest()
        return (
            manifest is not None
            and manifest.status == SessionStatus.RECORDING.value
        )

    def set_active_session(self, session_id: str | None) -> None:
        self._active_session_id = session_id
        self._notify()

    def set_context(self, **kwargs: Any) -> None:
        for key, value in kwargs.items():
            if hasattr(self._context, key):
                setattr(self._context, key, value)
            else:
                self._context.extra[key] = value

    def clear_context(self) -> None:
        self._context = RecordingContext()

    def create_session(self, **kwargs: Any) -> SessionManifest:
        manifest = self.store.create_session(**kwargs)
        self.set_active_session(manifest.session_id)
        return manifest

    def start(self, session_id: str | None = None) -> SessionManifest:
        sid = session_id or self._active_session_id
        if not sid:
            raise RuntimeError("No session selected")
        manifest = self.store.start_recording(sid)
        self.set_active_session(sid)
        return manifest

    def pause(self) -> SessionManifest:
        sid = self._require_active()
        manifest = self.store.pause_recording(sid)
        self._notify()
        return manifest

    def resume(self) -> SessionManifest:
        sid = self._require_active()
        manifest = self.store.resume_recording(sid)
        self._notify()
        return manifest

    def stop(self) -> SessionManifest:
        sid = self._require_active()
        manifest = self.store.stop_recording(sid)
        self._notify()
        return manifest

    def add_marker(self, label: str, note: str = "") -> None:
        sid = self._require_active()
        self.store.add_marker(sid, label=label, note=note)
        self._notify()

    def try_record(self, result: dict) -> str | None:
        if not self.is_recording():
            return None
        engine = result.get("engine")
        if not engine or not recordable_engine(str(engine)):
            return None
        sid = self._active_session_id
        assert sid
        ctx = self._context.to_dict()
        return self.store.append_measurement(sid, result, context=ctx)

    def recover_interrupted_on_startup(self) -> list[SessionManifest]:
        recovered: list[SessionManifest] = []
        for manifest in self.store.find_interrupted_sessions():
            recovered.append(self.store.recover_interrupted(manifest.session_id))
        return recovered

    def _require_active(self) -> str:
        if not self._active_session_id:
            raise RuntimeError("No active session")
        return self._active_session_id