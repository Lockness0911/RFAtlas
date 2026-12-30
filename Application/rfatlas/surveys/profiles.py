"""Survey capture profile step definitions (reuse existing engines)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SURVEY_BAND_SCAN = "survey_band_scan"

PATH_MODE_A = "a"
PATH_MODE_B = "b"
PATH_MODE_BOTH = "both"


@dataclass(frozen=True)
class CaptureStep:
    engine: str
    path: int = 0
    label: str = ""
    config: dict[str, Any] | None = None


def quick_profile_steps(
    *,
    sweep_count: int = 1,
    path: int = 0,
    band: str = "",
    channel: int = 0,
) -> list[CaptureStep]:
    n = max(1, int(sweep_count))
    cfg = {"band": band, "channel": channel} if band else {}
    return [
        CaptureStep(
            engine="rf_psd",
            path=path,
            label=f"RF sweep {i + 1}/{n}",
            config=cfg,
        )
        for i in range(n)
    ]


def resolve_path_mode(config: dict[str, Any] | None) -> str:
    cfg = config or {}
    mode = str(cfg.get("path_mode") or "").lower()
    if mode in (PATH_MODE_A, PATH_MODE_B, PATH_MODE_BOTH):
        return mode
    if cfg.get("path_b"):
        return PATH_MODE_BOTH
    return PATH_MODE_A


def environment_channel_config(config: dict[str, Any] | None) -> dict[str, Any]:
    cfg = config or {}
    band = str(cfg.get("env_band") or cfg.get("band") or "5ghz")
    channel = int(cfg.get("env_channel") or cfg.get("channel") or 36)
    return {"band": band, "channel": channel}


def full_profile_steps(
    *,
    include_env: bool = True,
    path_b: bool = False,
    path_mode: str | None = None,
    env_band: str = "5ghz",
    env_channel: int = 36,
) -> list[CaptureStep]:
    mode = (path_mode or ("both" if path_b else "a")).lower()
    if mode not in (PATH_MODE_A, PATH_MODE_B, PATH_MODE_BOTH):
        mode = PATH_MODE_BOTH if path_b else PATH_MODE_A
    steps: list[CaptureStep] = []
    if mode in (PATH_MODE_A, PATH_MODE_BOTH):
        steps.append(
            CaptureStep(
                engine=SURVEY_BAND_SCAN,
                path=0,
                label="Tri-band channel scan Path A",
                config={"scan_mode": "all_bands"},
            )
        )
    if include_env:
        steps.append(
            CaptureStep(
                engine="environment",
                path=0,
                label="Environment",
                config={"band": env_band, "channel": int(env_channel)},
            )
        )
    if mode in (PATH_MODE_B, PATH_MODE_BOTH):
        steps.append(
            CaptureStep(
                engine=SURVEY_BAND_SCAN,
                path=1,
                label="Tri-band scan Path B",
                config={"scan_mode": "all_bands"},
            )
        )
    return steps


def environment_only_steps(
    *,
    band: str = "5ghz",
    channel: int = 36,
) -> list[CaptureStep]:
    return [
        CaptureStep(
            engine="environment",
            path=0,
            label="Environment",
            config={"band": band, "channel": int(channel)},
        )
    ]


def advanced_profile_steps(config: dict[str, Any]) -> list[CaptureStep]:
    steps: list[CaptureStep] = []
    if config.get("rf", True):
        steps.append(CaptureStep(engine="rf_psd", path=int(config.get("rf_path", 0)), label="RF PSD"))
    if config.get("bb_psd"):
        steps.append(CaptureStep(engine="bb_psd", path=0, label="BB PSD"))
    if config.get("logic_analyser"):
        steps.append(CaptureStep(engine="logic_analyser", path=0, label="Logic analyser"))
    if config.get("environment"):
        env_cfg = environment_channel_config(config)
        steps.append(
            CaptureStep(
                engine="environment",
                path=0,
                label="Environment",
                config=env_cfg,
            )
        )
    if config.get("scope"):
        steps.append(
            CaptureStep(engine="scope", path=int(config.get("scope_profile", 0)), label="Scope")
        )
    return steps or quick_profile_steps()


def steps_for_profile(name: str, config: dict[str, Any]) -> list[CaptureStep]:
    key = (name or "quick").lower()
    if key == "full":
        env_cfg = environment_channel_config(config)
        return full_profile_steps(
            include_env=bool(config.get("environment", True)),
            path_b=bool(config.get("path_b", False)),
            path_mode=resolve_path_mode(config),
            env_band=str(env_cfg["band"]),
            env_channel=int(env_cfg["channel"]),
        )
    if key == "advanced":
        return advanced_profile_steps(config)
    return quick_profile_steps(
        sweep_count=int(config.get("sweep_count", 1)),
        path=int(config.get("path", 0)),
        band=str(config.get("band", "")),
        channel=int(config.get("channel", 0)),
    )


def successful_step_keys(captures: list[Any]) -> set[tuple[str, int]]:
    keys: set[tuple[str, int]] = set()
    for cap in captures:
        status = getattr(cap, "status", None) or (cap.get("status") if isinstance(cap, dict) else "")
        if status != "completed":
            continue
        engine = getattr(cap, "engine", None) or (cap.get("engine") if isinstance(cap, dict) else "")
        path = getattr(cap, "path", None)
        if path is None and isinstance(cap, dict):
            path = cap.get("path", 0)
        keys.add((str(engine), int(path or 0)))
    return keys


def remaining_steps_for_point(steps: list[CaptureStep], captures: list[Any]) -> list[CaptureStep]:
    done = successful_step_keys(captures)
    return [step for step in steps if (step.engine, int(step.path)) not in done]


def remaining_steps_with_raw(
    steps: list[CaptureStep],
    captures: list[Any],
    *,
    has_raw,
) -> list[CaptureStep]:
    done: set[tuple[str, int]] = set()
    for cap in captures:
        if not has_raw(cap):
            continue
        engine = getattr(cap, "engine", None) or (cap.get("engine") if isinstance(cap, dict) else "")
        path = getattr(cap, "path", None)
        if path is None and isinstance(cap, dict):
            path = cap.get("path", 0)
        done.add((str(engine), int(path or 0)))
    return [step for step in steps if (step.engine, int(step.path)) not in done]
