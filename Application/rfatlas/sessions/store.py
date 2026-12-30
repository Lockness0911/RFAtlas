"""Versioned on-disk session storage with incremental append."""

from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from rfatlas.hardware.driver_modules import active_profile
from rfatlas.sessions.models import SessionManifest, SessionStatus
from rfatlas.sessions.paths import (
    FORMAT_VERSION,
    ensure_sessions_root,
    journal_path,
    manifest_path,
    measurements_dir,
    session_dir,
)
from rfatlas.sessions.measurement_order import (
    journal_measurement_order,
    sort_measurement_records,
)
from rfatlas.sessions.serialize import build_measurement_record, restore_measurement_record


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _append_journal(session_id: str, entry: dict[str, Any]) -> None:
    line = json.dumps(entry, separators=(",", ":"))
    jpath = journal_path(session_id)
    jpath.parent.mkdir(parents=True, exist_ok=True)
    with jpath.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def _new_session_id() -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"session_{stamp}_{uuid.uuid4().hex[:8]}"


class SessionStore:

    def __init__(self) -> None:
        ensure_sessions_root()

    def list_sessions(self) -> list[SessionManifest]:
        root = ensure_sessions_root()
        manifests: list[SessionManifest] = []
        for child in sorted(root.iterdir()):
            if not child.is_dir():
                continue
            mpath = child / "manifest.json"
            if not mpath.is_file():
                continue
            try:
                data = json.loads(mpath.read_text(encoding="utf-8"))
                manifests.append(SessionManifest.from_dict(data))
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
        manifests.sort(key=lambda m: m.created_at, reverse=True)
        return manifests

    def create_session(
        self,
        *,
        title: str,
        description: str = "",
        location: str = "",
        room: str = "",
        notes: str = "",
    ) -> SessionManifest:
        session_id = _new_session_id()
        sdir = session_dir(session_id)
        if sdir.exists():
            raise FileExistsError(f"Session already exists: {session_id}")

        manifest = SessionManifest(
            format_version=FORMAT_VERSION,
            session_id=session_id,
            title=title.strip() or session_id,
            description=description.strip(),
            location=location.strip(),
            room=room.strip(),
            notes=notes.strip(),
            status=SessionStatus.DRAFT.value,
            created_at=_utc_now_iso(),
            driver_profile=active_profile(),
        )
        sdir.mkdir(parents=True)
        measurements_dir(session_id).mkdir()
        _atomic_write_json(manifest_path(session_id), manifest.to_dict())
        _append_journal(
            session_id,
            {"type": "event", "event": "created", "ts": manifest.created_at},
        )
        return manifest

    def load_manifest(self, session_id: str) -> SessionManifest:
        data = json.loads(manifest_path(session_id).read_text(encoding="utf-8"))
        return SessionManifest.from_dict(data)

    def save_manifest(self, manifest: SessionManifest) -> None:
        _atomic_write_json(manifest_path(manifest.session_id), manifest.to_dict())

    def update_session_details(
        self,
        session_id: str,
        *,
        title: str | None = None,
        description: str | None = None,
        location: str | None = None,
        room: str | None = None,
        notes: str | None = None,
    ) -> SessionManifest:
        manifest = self.load_manifest(session_id)
        if title is not None:
            manifest.title = title.strip() or manifest.session_id
        if description is not None:
            manifest.description = description.strip()
        if location is not None:
            manifest.location = location.strip()
        if room is not None:
            manifest.room = room.strip()
        if notes is not None:
            manifest.notes = notes.strip()
        self.save_manifest(manifest)
        _append_journal(
            session_id,
            {"type": "event", "event": "details_updated", "ts": _utc_now_iso()},
        )
        return manifest

    def delete_session(self, session_id: str) -> None:
        sdir = session_dir(session_id)
        if not sdir.is_dir():
            raise FileNotFoundError(session_id)
        shutil.rmtree(sdir)

    def start_recording(self, session_id: str) -> SessionManifest:
        manifest = self.load_manifest(session_id)
        if manifest.status == SessionStatus.RECORDING.value:
            return manifest
        now = _utc_now_iso()
        manifest.status = SessionStatus.RECORDING.value
        if not manifest.started_at:
            manifest.started_at = now
        manifest.ended_at = None
        self.save_manifest(manifest)
        _append_journal(session_id, {"type": "event", "event": "recording_started", "ts": now})
        return manifest

    def pause_recording(self, session_id: str) -> SessionManifest:
        manifest = self.load_manifest(session_id)
        manifest.status = SessionStatus.PAUSED.value
        self.save_manifest(manifest)
        _append_journal(session_id, {"type": "event", "event": "paused", "ts": _utc_now_iso()})
        return manifest

    def resume_recording(self, session_id: str) -> SessionManifest:
        manifest = self.load_manifest(session_id)
        manifest.status = SessionStatus.RECORDING.value
        self.save_manifest(manifest)
        _append_journal(session_id, {"type": "event", "event": "resumed", "ts": _utc_now_iso()})
        return manifest

    def stop_recording(self, session_id: str) -> SessionManifest:
        manifest = self.load_manifest(session_id)
        now = _utc_now_iso()
        manifest.status = SessionStatus.STOPPED.value
        manifest.ended_at = now
        if manifest.started_at:
            start = datetime.fromisoformat(manifest.started_at)
            end = datetime.fromisoformat(now)
            manifest.duration_seconds = (end - start).total_seconds()
        self.save_manifest(manifest)
        _append_journal(session_id, {"type": "event", "event": "stopped", "ts": now})
        return manifest

    def recover_interrupted(self, session_id: str) -> SessionManifest:
        manifest = self.load_manifest(session_id)
        if manifest.status != SessionStatus.RECORDING.value:
            return manifest
        now = _utc_now_iso()
        manifest.status = SessionStatus.RECOVERED.value
        manifest.ended_at = now
        self.save_manifest(manifest)
        _append_journal(
            session_id,
            {"type": "event", "event": "recovered_incomplete", "ts": now},
        )
        return manifest

    def find_interrupted_sessions(self) -> list[SessionManifest]:
        out: list[SessionManifest] = []
        for manifest in self.list_sessions():
            if manifest.status == SessionStatus.RECORDING.value:
                out.append(manifest)
        return out

    def append_measurement(
        self,
        session_id: str,
        result: dict,
        *,
        context: dict[str, Any] | None = None,
    ) -> str:
        manifest = self.load_manifest(session_id)
        if manifest.status != SessionStatus.RECORDING.value:
            raise RuntimeError("Session is not recording")

        measurement_id = f"m_{uuid.uuid4().hex[:12]}"
        record = build_measurement_record(result, context=context)
        record["measurement_id"] = measurement_id
        record["recorded_at"] = _utc_now_iso()
        sequence = manifest.measurement_count + 1
        record["metadata"]["sequence"] = sequence

        mpath = measurements_dir(session_id) / f"{measurement_id}.json"
        if mpath.exists():
            raise FileExistsError(measurement_id)

        _atomic_write_json(mpath, record)
        _append_journal(
            session_id,
            {
                "type": "measurement",
                "id": measurement_id,
                "engine": record["metadata"]["engine"],
                "ts": record["recorded_at"],
            },
        )

        manifest.measurement_count += 1
        self.save_manifest(manifest)
        return measurement_id

    def add_marker(
        self,
        session_id: str,
        *,
        label: str,
        note: str = "",
    ) -> None:
        manifest = self.load_manifest(session_id)
        ts = _utc_now_iso()
        _append_journal(
            session_id,
            {
                "type": "marker",
                "label": label.strip() or "marker",
                "note": note.strip(),
                "ts": ts,
            },
        )
        manifest.marker_count += 1
        self.save_manifest(manifest)

    def list_measurements(self, session_id: str) -> list[dict[str, Any]]:
        mdir = measurements_dir(session_id)
        if not mdir.is_dir():
            return []
        records: list[dict[str, Any]] = []
        for path in mdir.glob("m_*.json"):
            try:
                records.append(json.loads(path.read_text(encoding="utf-8")))
            except json.JSONDecodeError:
                continue
        journal_order = journal_measurement_order(session_id)
        return sort_measurement_records(records, journal_order)

    def iter_measurements(self, session_id: str) -> Iterator[dict[str, Any]]:
        yield from self.list_measurements(session_id)

    def load_measurement(self, session_id: str, measurement_id: str) -> dict:
        mpath = measurements_dir(session_id) / f"{measurement_id}.json"
        return json.loads(mpath.read_text(encoding="utf-8"))

    def playback_payload(self, session_id: str, measurement_id: str) -> dict:
        record = self.load_measurement(session_id, measurement_id)
        return restore_measurement_record(record)

    def export_measurement_json(
        self, session_id: str, measurement_id: str, dest: Path
    ) -> Path:
        if dest.exists():
            raise FileExistsError(dest)
        src = measurements_dir(session_id) / f"{measurement_id}.json"
        shutil.copy2(src, dest)
        return dest

    def export_session_zip(self, session_id: str, dest: Path) -> Path:
        if dest.exists():
            raise FileExistsError(dest)
        from rfatlas.archives import write_manifest, write_zip

        src = session_dir(session_id)
        if not (src / "manifest.json").is_file():
            raise FileNotFoundError(session_id)
        manifest = write_manifest("session", {"session_id": session_id})
        return write_zip(
            dest,
            {"rfatlas_archive.json": (json.dumps(manifest, indent=2) + "\n").encode("utf-8")},
            trees=[(src, session_id)],
        )

    def import_archive(self, source_zip: Path) -> SessionManifest:
        from rfatlas.archives import (
            load_json_file,
            read_manifest,
            safe_id,
            temporary_extract,
        )
        from rfatlas.sessions.models import SessionManifest

        tmp, _names = temporary_extract(source_zip)
        try:
            from rfatlas.archives import archive_meta_path, confined_path

            archive_meta = archive_meta_path(tmp)
            session_root = None
            original_id = ""
            if archive_meta is not None:
                meta = read_manifest(load_json_file(archive_meta), expected_kind="session")
                original_id = safe_id(str(meta.get("session_id") or ""), label="session id")
                candidate = confined_path(tmp, original_id)
                if original_id and (candidate / "manifest.json").is_file():
                    session_root = candidate
            if session_root is None and (tmp / "manifest.json").is_file():
                session_root = tmp
            if session_root is None:
                children = [
                    child
                    for child in tmp.iterdir()
                    if child.is_dir() and (child / "manifest.json").is_file()
                ]
                if len(children) == 1:
                    session_root = children[0]
            if session_root is None:
                raise ValueError("Archive does not contain a measurement session")
            session_root = confined_path(tmp, *session_root.resolve().relative_to(tmp.resolve()).parts)
            payload = load_json_file(session_root / "manifest.json")
            manifest = SessionManifest.from_dict(payload)
            original_id = manifest.session_id
            safe_id(original_id, label="session id")
            measurements = session_root / "measurements"
            if measurements.is_dir():
                for path in measurements.glob("*.json"):
                    load_json_file(path)
            session_id = original_id
            if session_dir(session_id).exists():
                session_id = _new_session_id()
                manifest.session_id = session_id
            dest = session_dir(session_id)
            dest.mkdir(parents=True, exist_ok=False)
            for item in session_root.iterdir():
                target = dest / item.name
                if item.is_dir():
                    shutil.copytree(item, target)
                else:
                    shutil.copy2(item, target)
            _atomic_write_json(manifest_path(session_id), manifest.to_dict())
            measurements_dir(session_id).mkdir(exist_ok=True)
            return self.load_manifest(session_id)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)