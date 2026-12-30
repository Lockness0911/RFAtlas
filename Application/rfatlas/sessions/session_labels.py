"""Human-readable labels for session review (storage values unchanged)."""

from __future__ import annotations

from datetime import datetime, timezone

ENGINE_LABELS = {
    "rf_psd": "RF Spectrum",
    "bb_psd": "Baseband spectrum",
    "logic_analyser": "Logic analyser",
    "environment": "Environment",
    "scope": "Scope (experimental)",
}

BAND_LABELS = {
    "2.4ghz": "2.4 GHz",
    "5ghz": "5 GHz",
    "6ghz": "6 GHz",
}


def engine_label(engine: str) -> str:
    return ENGINE_LABELS.get(engine, engine.replace("_", " ").title())


def band_label(band: str) -> str:
    return BAND_LABELS.get(str(band).lower(), str(band))


def path_label(path: int | None) -> str:
    if path == 1:
        return "Path B"
    return "Path A"


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    total = int(round(seconds))
    minutes, secs = divmod(total, 60)
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def format_local_time(iso_utc: str | None) -> str:
    if not iso_utc:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local = dt.astimezone()
        return local.strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return iso_utc[:19].replace("T", " ")