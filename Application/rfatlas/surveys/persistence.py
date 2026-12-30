"""Persist survey capture payloads (independent of manual Sessions UI)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from rfatlas.sessions.models import SessionStatus
from rfatlas.sessions.recorder import SessionRecorder
from rfatlas.sessions.serialize import build_measurement_record, recordable_engine
from rfatlas.surveys.models import SurveyDocument
from rfatlas.surveys.paths import survey_dir


def captures_dir(survey_id: str) -> Path:
    path = survey_dir(survey_id) / "captures"
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_capture_payload(survey_id: str, capture_id: str, result: dict[str, Any]) -> str:
    """Write raw capture JSON; return relative path under survey dir."""
    out = captures_dir(survey_id) / f"{capture_id}.json"
    record = result
    if recordable_engine(str(result.get("engine", ""))):
        record = build_measurement_record(result)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, out)
    return f"captures/{capture_id}.json"


def load_capture_payload(survey_id: str, rel_path: str) -> dict[str, Any]:
    path = survey_dir(survey_id) / rel_path
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_survey_recording(recorder: SessionRecorder, survey: SurveyDocument) -> str:
    """Auto-start a linked session so captures persist without manual UI."""
    if survey.linked_session_id:
        sid = survey.linked_session_id
        manifest = recorder.store.load_manifest(sid)
        if manifest.status == SessionStatus.PAUSED.value:
            recorder.store.resume_recording(sid)
        elif manifest.status != SessionStatus.RECORDING.value:
            recorder.store.start_recording(sid)
        recorder.set_active_session(sid)
        return sid
    manifest = recorder.create_session(
        title=f"Survey: {survey.name}",
        location=survey.floor_plan.title,
        room=survey.floor_id,
        notes=f"survey_id={survey.survey_id}",
    )
    recorder.start(manifest.session_id)
    survey.linked_session_id = manifest.session_id
    return manifest.session_id


def release_survey_recording(
    recorder: SessionRecorder,
    survey: SurveyDocument,
    *,
    finalize: bool = False,
) -> None:
    """Pause and detach survey-linked session (does not delete session files)."""
    sid = survey.linked_session_id
    if not sid:
        return
    if recorder.active_session_id != sid:
        return
    try:
        if finalize and recorder.is_recording():
            recorder.pause()
    except RuntimeError:
        pass
    recorder.set_active_session(None)
    recorder.clear_context()


def detach_recorder_if_survey_session(
    recorder: SessionRecorder,
    survey_id: str,
    linked_session_id: str | None,
) -> None:
    if not linked_session_id:
        return
    if recorder.active_session_id == linked_session_id:
        try:
            if recorder.is_recording():
                recorder.pause()
        except RuntimeError:
            pass
        recorder.set_active_session(None)
        recorder.clear_context()