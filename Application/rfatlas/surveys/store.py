"""Persistent site survey storage."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rfatlas.surveys.models import SurveyDocument, SurveyStatus, new_survey_id
from rfatlas.surveys.paths import (
    FORMAT_VERSION,
    ensure_surveys_root,
    survey_dir,
    survey_journal_path,
    survey_json_path,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _append_journal(survey_id: str, entry: dict[str, Any]) -> None:
    line = json.dumps(entry, separators=(",", ":"))
    path = survey_journal_path(survey_id)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
        handle.flush()
        os.fsync(handle.fileno())


class SurveyStore:

    def __init__(self) -> None:
        ensure_surveys_root()

    def list_surveys(self) -> list[SurveyDocument]:
        root = ensure_surveys_root()
        docs: list[SurveyDocument] = []
        for child in sorted(root.iterdir()):
            if not child.is_dir():
                continue
            path = child / "survey.json"
            if not path.is_file():
                continue
            try:
                docs.append(self.load(child.name))
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
        docs.sort(key=lambda d: d.updated_at, reverse=True)
        return docs

    def load(self, survey_id: str) -> SurveyDocument:
        data = json.loads(survey_json_path(survey_id).read_text(encoding="utf-8"))
        return SurveyDocument.from_dict(data)

    def save(self, doc: SurveyDocument) -> None:
        doc.updated_at = _utc_now_iso()
        doc.format_version = FORMAT_VERSION
        survey_dir(doc.survey_id).mkdir(parents=True, exist_ok=True)
        _atomic_write_json(survey_json_path(doc.survey_id), doc.to_dict())
        _append_journal(doc.survey_id, {"type": "save", "ts": doc.updated_at})

    def create(self, doc: SurveyDocument) -> SurveyDocument:
        if survey_dir(doc.survey_id).exists():
            raise FileExistsError(doc.survey_id)
        now = _utc_now_iso()
        doc.created_at = now
        doc.updated_at = now
        doc.format_version = FORMAT_VERSION
        self.save(doc)
        _append_journal(doc.survey_id, {"type": "create", "ts": now, "name": doc.name})
        return doc

    def delete(self, survey_id: str) -> None:
        target = survey_dir(survey_id)
        if target.is_dir():
            shutil.rmtree(target)

    def find_interrupted(self) -> list[SurveyDocument]:
        """Surveys left in progress (not paused drafts)."""
        return [
            doc
            for doc in self.list_surveys()
            if doc.status == SurveyStatus.IN_PROGRESS.value
        ]

    def export_archive(self, survey_id: str, dest_zip: Path) -> Path:
        from rfatlas.archives import write_manifest, write_zip
        from rfatlas.floorplans.paths import plan_dir
        from rfatlas.floorplans.store import FloorPlanStore

        doc = self.load(survey_id)
        plan_id = doc.floor_plan.plan_id
        plan_root = plan_dir(plan_id)
        if not (plan_root / "plan.json").is_file():
            raise FileNotFoundError(f"Associated floor plan is missing: {plan_id}")
        FloorPlanStore().load(plan_id)
        manifest = write_manifest(
            "survey",
            {"survey_id": survey_id, "plan_id": plan_id},
        )
        return write_zip(
            dest_zip,
            {"rfatlas_archive.json": (json.dumps(manifest, indent=2) + "\n").encode("utf-8")},
            trees=[
                (survey_dir(survey_id), f"survey/{survey_id}"),
                (plan_root, f"floorplan/{plan_id}"),
            ],
        )

    def import_archive(self, source_zip: Path) -> SurveyDocument:
        from rfatlas.archives import (
            load_json_file,
            read_manifest,
            safe_id,
            temporary_extract,
        )
        from rfatlas.floorplans.models import FloorPlanDocument, new_id
        from rfatlas.floorplans.paths import plan_dir, plan_json_path
        from rfatlas.floorplans.store import FloorPlanStore
        from rfatlas.surveys.models import new_survey_id

        tmp, _names = temporary_extract(source_zip)
        try:
            from rfatlas.archives import archive_meta_path

            meta_path = archive_meta_path(tmp)
            if meta_path is None:
                raise ValueError("Survey archive is missing rfatlas_archive.json")
            meta = read_manifest(load_json_file(meta_path), expected_kind="survey")
            survey_id = safe_id(str(meta.get("survey_id") or ""), label="survey id")
            plan_id = safe_id(str(meta.get("plan_id") or ""), label="plan id")
            survey_root = tmp / "survey" / survey_id
            plan_root = tmp / "floorplan" / plan_id
            if not (survey_root / "survey.json").is_file():
                raise ValueError("Survey archive is missing survey.json")
            if not (plan_root / "plan.json").is_file():
                raise ValueError("Survey archive is missing the associated floor plan")
            survey = SurveyDocument.from_dict(load_json_file(survey_root / "survey.json"))
            plan_doc = FloorPlanDocument.from_dict(load_json_file(plan_root / "plan.json"))
            if survey.floor_plan.plan_id != plan_id or plan_doc.plan_id != plan_id:
                raise ValueError("Survey archive floor plan does not match the survey")

            imported_plan_id = plan_id
            if plan_dir(plan_id).exists():
                imported_plan_id = new_id("floorplan")
                plan_doc.plan_id = imported_plan_id
            dest_plan = plan_dir(imported_plan_id)
            dest_plan.mkdir(parents=True, exist_ok=False)
            for item in plan_root.iterdir():
                target = dest_plan / item.name
                if item.is_dir():
                    shutil.copytree(item, target)
                else:
                    shutil.copy2(item, target)
            plan_doc.plan_id = imported_plan_id
            plan_json_path(imported_plan_id).write_text(
                json.dumps(plan_doc.to_dict(), indent=2) + "\n", encoding="utf-8"
            )
            FloorPlanStore().load(imported_plan_id)

            imported_survey_id = survey.survey_id
            if survey_dir(imported_survey_id).exists() or imported_survey_id != survey_id:
                imported_survey_id = new_survey_id()
            survey.survey_id = imported_survey_id
            survey.floor_plan.plan_id = imported_plan_id
            dest_survey = survey_dir(imported_survey_id)
            dest_survey.mkdir(parents=True, exist_ok=False)
            for item in survey_root.iterdir():
                if item.name == "survey.json":
                    continue
                target = dest_survey / item.name
                if item.is_dir():
                    shutil.copytree(item, target)
                else:
                    shutil.copy2(item, target)
            self.save(survey)
            return self.load(imported_survey_id)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)