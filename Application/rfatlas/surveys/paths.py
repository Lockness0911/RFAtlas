"""Filesystem layout for spatial site surveys."""

from __future__ import annotations

from pathlib import Path

from rfatlas.data_paths import user_data_root

FORMAT_VERSION = 1


def surveys_root() -> Path:
    return user_data_root() / "Surveys"


def ensure_surveys_root() -> Path:
    root = surveys_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def survey_dir(survey_id: str) -> Path:
    return ensure_surveys_root() / survey_id


def survey_json_path(survey_id: str) -> Path:
    return survey_dir(survey_id) / "survey.json"


def survey_journal_path(survey_id: str) -> Path:
    return survey_dir(survey_id) / "journal.jsonl"