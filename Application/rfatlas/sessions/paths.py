"""Filesystem layout for RF Atlas session data."""

from __future__ import annotations

from pathlib import Path

from rfatlas.data_paths import user_data_root

FORMAT_VERSION = 1


def sessions_root() -> Path:
    return user_data_root() / "Sessions"


# Back-compat name; prefer sessions_root() (evaluated at call time).
def ensure_sessions_root() -> Path:
    root = sessions_root()
    root.mkdir(parents=True, exist_ok=True)
    return root


def session_dir(session_id: str) -> Path:
    return ensure_sessions_root() / session_id


def manifest_path(session_id: str) -> Path:
    return session_dir(session_id) / "manifest.json"


def journal_path(session_id: str) -> Path:
    return session_dir(session_id) / "journal.jsonl"


def measurements_dir(session_id: str) -> Path:
    return session_dir(session_id) / "measurements"