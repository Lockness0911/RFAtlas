"""Incremental connection-diagnostic recording with recovery."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from rfatlas.connection.models import ConnectionConfig, ConnectionSample, DiagnosticEvent, RfObservation, utc_now_iso
from rfatlas.connection.serialize import json_safe
from rfatlas.data_paths import user_data_root
from rfatlas.sessions.models import SessionManifest, SessionStatus
from rfatlas.sessions.store import SessionStore

_SESSION_ID = re.compile(r"^conn_\d{8}_\d{6}_[0-9a-f]{8}$")


def diagnostics_root() -> Path:
    path = user_data_root() / "ConnectionDiagnostics"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _atomic_write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    payload = json.dumps(json_safe(data), indent=2, allow_nan=False) + "\n"
    with tmp.open("w", encoding="utf-8") as handle:
        handle.write(payload)
        handle.flush()
        try:
            os.fsync(handle.fileno())
        except OSError:
            pass
    os.replace(tmp, path)


def _append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(json_safe(row), separators=(",", ":"), allow_nan=False) + "\n")
        handle.flush()
        try:
            os.fsync(handle.fileno())
        except OSError:
            # Some Windows-hosted DrvFS mounts reject fsync; the flushed write is kept.
            pass


class ConnectionStore:
    def __init__(self) -> None:
        self.root = diagnostics_root()
        self.sessions = SessionStore()
        self._lock = threading.Lock()

    def create(self, config: ConnectionConfig, title: str = "Connection diagnostics") -> dict[str, Any]:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        session_id = f"conn_{stamp}_{uuid.uuid4().hex[:8]}"
        folder = self.root / session_id
        folder.mkdir(parents=True)
        session = self.sessions.create_session(
            title=title,
            description="Connection and dropout diagnostics",
            notes=f"mode={config.mode}",
        )
        manifest = {
            "format_version": 1,
            "session_id": session_id,
            "linked_session_id": session.session_id,
            "title": title,
            "status": "recording",
            "created_at": utc_now_iso(),
            "started_at": utc_now_iso(),
            "ended_at": None,
            "config": config.to_dict(),
            "sample_count": 0,
            "event_count": 0,
            "rf_count": 0,
            "probe_count": 0,
        }
        _atomic_write(folder / "manifest.json", manifest)
        self.sessions.start_recording(session.session_id)
        return manifest

    def folder(self, session_id: str) -> Path:
        return self.root / session_id

    def load_manifest(self, session_id: str) -> dict[str, Any]:
        return json.loads((self.folder(session_id) / "manifest.json").read_text(encoding="utf-8"))

    def save_manifest(self, manifest: dict[str, Any]) -> None:
        _atomic_write(self.folder(str(manifest["session_id"])) / "manifest.json", manifest)

    def append_sample(self, session_id: str, sample: ConnectionSample) -> None:
        with self._lock:
            _append_jsonl(self.folder(session_id) / "samples.jsonl", sample.to_dict())
            manifest = self.load_manifest(session_id)
            manifest["sample_count"] = int(manifest.get("sample_count") or 0) + 1
            self.save_manifest(manifest)

    def append_event(self, session_id: str, event: DiagnosticEvent) -> None:
        with self._lock:
            _append_jsonl(self.folder(session_id) / "events.jsonl", event.to_dict())
            manifest = self.load_manifest(session_id)
            manifest["event_count"] = int(manifest.get("event_count") or 0) + 1
            self.save_manifest(manifest)

    def append_rf(self, session_id: str, observation: RfObservation) -> None:
        with self._lock:
            _append_jsonl(self.folder(session_id) / "rf.jsonl", observation.to_dict())
            manifest = self.load_manifest(session_id)
            manifest["rf_count"] = int(manifest.get("rf_count") or 0) + 1
            self.save_manifest(manifest)

    def append_probe(self, session_id: str, row: dict[str, Any]) -> None:
        with self._lock:
            _append_jsonl(self.folder(session_id) / "probes.jsonl", row)
            manifest = self.load_manifest(session_id)
            manifest["probe_count"] = int(manifest.get("probe_count") or 0) + 1
            self.save_manifest(manifest)

    def finish(self, session_id: str, status: str = "stopped") -> dict[str, Any]:
        with self._lock:
            manifest = self.load_manifest(session_id)
            if manifest.get("ended_at") and manifest.get("status") not in {None, "recording"}:
                return manifest
            manifest["status"] = status
            manifest["ended_at"] = utc_now_iso()
            manifest["sample_count"] = sum(1 for _ in self.iter_jsonl(session_id, "samples.jsonl"))
            manifest["event_count"] = sum(1 for _ in self.iter_jsonl(session_id, "events.jsonl"))
            manifest["rf_count"] = sum(1 for _ in self.iter_jsonl(session_id, "rf.jsonl"))
            manifest["probe_count"] = sum(1 for _ in self.iter_jsonl(session_id, "probes.jsonl"))
            self.save_manifest(manifest)
        linked = manifest.get("linked_session_id")
        if linked:
            try:
                linked_manifest = self.sessions.load_manifest(str(linked))
                linked_manifest.status = (
                    SessionStatus.RECOVERED.value if status == "recovered" else SessionStatus.STOPPED.value
                )
                linked_manifest.ended_at = manifest["ended_at"]
                self.sessions.save_manifest(linked_manifest)
            except (OSError, KeyError, TypeError, ValueError):
                pass
        return manifest

    def list_sessions(self) -> list[dict[str, Any]]:
        items = []
        if not self.root.is_dir():
            return items
        for child in sorted(self.root.iterdir(), reverse=True):
            path = child / "manifest.json"
            if path.is_file():
                try:
                    items.append(json.loads(path.read_text(encoding="utf-8")))
                except (OSError, json.JSONDecodeError):
                    continue
        return items

    def recover_interrupted(self) -> list[dict[str, Any]]:
        recovered = []
        for manifest in self.list_sessions():
            if manifest.get("status") == "recording":
                recovered.append(self.finish(str(manifest["session_id"]), status="recovered"))
        return recovered

    def iter_jsonl(self, session_id: str, name: str) -> Iterator[dict[str, Any]]:
        path = self.folder(session_id) / name
        if not path.is_file():
            return
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue

    def load_samples(self, session_id: str) -> list[ConnectionSample]:
        return [ConnectionSample.from_dict(row) for row in self.iter_jsonl(session_id, "samples.jsonl")]

    def load_events(self, session_id: str) -> list[DiagnosticEvent]:
        return [DiagnosticEvent.from_dict(row) for row in self.iter_jsonl(session_id, "events.jsonl")]

    def load_probes(self, session_id: str) -> list[dict[str, Any]]:
        return list(self.iter_jsonl(session_id, "probes.jsonl"))

    def load_rf(self, session_id: str) -> list[RfObservation]:
        rows = []
        for row in self.iter_jsonl(session_id, "rf.jsonl"):
            rows.append(
                RfObservation(
                    utc=str(row.get("utc") or ""),
                    monotonic_s=float(row.get("monotonic_s") or 0.0),
                    engine=str(row.get("engine") or ""),
                    band=row.get("band"),
                    channel=row.get("channel"),
                    path=row.get("path"),
                    channel_context=str(row.get("channel_context") or ""),
                    gap=bool(row.get("gap")),
                    detail=str(row.get("detail") or ""),
                    payload=dict(row.get("payload") or {}),
                )
            )
        return rows

    def delete_session(self, session_id: str, *, active_session_id: str | None = None) -> None:
        if not _SESSION_ID.fullmatch(str(session_id)):
            raise ValueError("Refusing to delete a recording that is not a connection diagnostics session.")
        if active_session_id and session_id == active_session_id:
            raise RuntimeError("Cannot delete an active recording session.")
        folder = self.folder(session_id).resolve()
        root = self.root.resolve()
        if folder != root / session_id and root not in folder.parents:
            raise RuntimeError("Refusing to delete a path outside Connection Diagnostics storage.")
        if folder == root:
            raise RuntimeError("Refusing to delete the Connection Diagnostics root.")
        manifest: dict[str, Any] = {}
        manifest_path = folder / "manifest.json"
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                manifest = {}
        if manifest.get("status") == "recording":
            raise RuntimeError("Cannot delete an active recording session.")
        linked = manifest.get("linked_session_id")
        if folder.is_dir():
            shutil.rmtree(folder)
        elif folder.exists():
            folder.unlink()
        if linked:
            self._delete_linked_session(str(linked))

    def _delete_linked_session(self, session_id: str) -> None:
        try:
            manifest = self.sessions.load_manifest(session_id)
        except (OSError, FileNotFoundError, KeyError, TypeError, ValueError):
            return
        if manifest.description != "Connection and dropout diagnostics":
            return
        if int(manifest.measurement_count or 0) > 0:
            return
        try:
            self.sessions.delete_session(session_id)
        except FileNotFoundError:
            return

    def export_archive(self, session_id: str, dest_zip: Path) -> Path:
        from rfatlas.archives import safe_id, write_manifest, write_zip
        from rfatlas.sessions.paths import session_dir

        session_id = safe_id(session_id, label="connection session id")
        folder = self.folder(session_id)
        manifest = self.load_manifest(session_id)
        linked = str(manifest.get("linked_session_id") or "")
        trees = [(folder, f"connection/{session_id}")]
        if linked:
            linked_dir = session_dir(linked)
            if linked_dir.is_dir():
                trees.append((linked_dir, f"session/{linked}"))
        payload = write_manifest(
            "connection",
            {"session_id": session_id, "linked_session_id": linked or None},
        )
        return write_zip(
            dest_zip,
            {"rfatlas_archive.json": (json.dumps(payload, indent=2) + "\n").encode("utf-8")},
            trees=trees,
        )

    def import_archive(self, source_zip: Path) -> dict[str, Any]:
        from rfatlas.archives import (
            load_json_file,
            read_manifest,
            safe_id,
            temporary_extract,
        )
        from rfatlas.sessions.paths import session_dir
        from rfatlas.sessions.store import SessionStore, _new_session_id

        tmp, _names = temporary_extract(source_zip)
        try:
            from rfatlas.archives import archive_meta_path

            meta_path = archive_meta_path(tmp)
            if meta_path is None:
                raise ValueError("Connection archive is missing rfatlas_archive.json")
            meta = read_manifest(load_json_file(meta_path), expected_kind="connection")
            session_id = safe_id(str(meta.get("session_id") or ""), label="connection session id")
            src = tmp / "connection" / session_id
            if not (src / "manifest.json").is_file():
                raise ValueError("Connection archive is missing manifest.json")
            manifest = load_json_file(src / "manifest.json")
            if str(manifest.get("session_id") or "") != session_id:
                raise ValueError("Connection archive manifest does not match the archive id")
            for name in ("samples.jsonl", "events.jsonl", "probes.jsonl", "rf.jsonl"):
                path = src / name
                if path.is_file():
                    for line in path.read_text(encoding="utf-8").splitlines():
                        if line.strip():
                            json.loads(line)

            imported_id = session_id
            if self.folder(imported_id).exists():
                stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                imported_id = f"conn_{stamp}_{uuid.uuid4().hex[:8]}"
            dest = self.folder(imported_id)
            dest.mkdir(parents=True, exist_ok=False)
            for item in src.iterdir():
                target = dest / item.name
                if item.is_dir():
                    shutil.copytree(item, target)
                else:
                    shutil.copy2(item, target)
            manifest["session_id"] = imported_id

            linked = str(manifest.get("linked_session_id") or meta.get("linked_session_id") or "")
            sessions = SessionStore()
            restored_linked = False
            if linked:
                try:
                    linked = safe_id(linked, label="linked session id")
                except ValueError:
                    linked = ""
            if linked:
                linked_src = tmp / "session" / linked
                if linked_src.is_dir() and (linked_src / "manifest.json").is_file():
                    linked_id = linked
                    if session_dir(linked_id).exists():
                        linked_id = _new_session_id()
                    linked_dest = session_dir(linked_id)
                    linked_dest.mkdir(parents=True, exist_ok=False)
                    for item in linked_src.iterdir():
                        target = linked_dest / item.name
                        if item.is_dir():
                            shutil.copytree(item, target)
                        else:
                            shutil.copy2(item, target)
                    linked_manifest = sessions.load_manifest(linked_id) if (linked_dest / "manifest.json").is_file() else None
                    if linked_manifest is not None:
                        linked_manifest.session_id = linked_id
                        sessions.save_manifest(linked_manifest)
                    manifest["linked_session_id"] = linked_id
                    restored_linked = True
            if not restored_linked:
                created = sessions.create_session(
                    title=str(manifest.get("title") or "Connection diagnostics"),
                    description="Connection and dropout diagnostics",
                    notes=f"mode={(manifest.get('config') or {}).get('mode') or 'connection'}",
                )
                created.status = SessionStatus.STOPPED.value
                created.started_at = manifest.get("started_at") or created.created_at
                created.ended_at = manifest.get("ended_at")
                sessions.save_manifest(created)
                manifest["linked_session_id"] = created.session_id
            self.save_manifest(manifest)
            return self.load_manifest(imported_id)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
