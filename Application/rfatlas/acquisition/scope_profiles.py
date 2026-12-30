"""Source-documented Scope Mode hardware validation profiles (RTL8852C)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from rfatlas.hardware.driver_modules import active_profile

LA_MAC_TRIGGER = "bb lamode 1 1 0 1 195 0 0 0 7 0"


@dataclass(frozen=True, slots=True)
class ScopeProfile:
    profile_id: str
    description: str
    trigger_cmd: str | None = None
    rtl_test_case: int | None = None
    not_stop_trig: bool = False
    scope_opt_mode: bool = True
    delivery: str = "la_ring"

    def uses_rtl_test(self) -> bool:
        return self.rtl_test_case is not None

    def uses_usb_scope(self) -> bool:
        return self.delivery == "usb_scope_rx"


# Retained for documentation; blocked under Phase038 USB path.
_LEGACY_BLOCKED = {
    "bb_dma01_not_stop": ScopeProfile(
        profile_id="bb_dma01_not_stop",
        description="(blocked) BB trigger + not_stop — failed Phase 038 HW",
        trigger_cmd="bb lamode 1 0 0 1 195 0 0 0 7 0",
        not_stop_trig=True,
    ),
    "bb_dma01": ScopeProfile(
        profile_id="bb_dma01",
        description="(blocked) BB trigger — failed Phase 038 HW",
        trigger_cmd="bb lamode 1 0 0 1 195 0 0 0 7 0",
    ),
    "rtl_test_0": ScopeProfile(
        profile_id="rtl_test_0",
        description="(blocked) rtl_test 0 — failed Phase 038 HW",
        rtl_test_case=0,
    ),
}

_PHASE038_PROFILES: dict[str, ScopeProfile] = {
    "mac_la_scope_usb": ScopeProfile(
        profile_id="mac_la_scope_usb",
        description=(
            "(unresolved / experimental) Phase038: MAC LA trigger, opt_mode 1, "
            "USB BB-scope — failed HW validation Phase 038.5"
        ),
        trigger_cmd=LA_MAC_TRIGGER,
        scope_opt_mode=True,
        delivery="usb_scope_rx",
    ),
}

SCOPE_PROFILES: dict[str, ScopeProfile] = dict(_PHASE038_PROFILES)

DEFAULT_SCOPE_PROFILE = "mac_la_scope_usb"

SCOPE_HARDWARE_BLOCK_REASON = (
    "Scope Mode is experimental and unresolved (Phase 038.5): USB BB-scope "
    "delivery failed on hardware; use phase037 for logic analyser. "
    "Optional retry: RFATLAS_SCOPE_EXPERIMENTAL=1 + phase038 driver only. "
    "See Application/docs/PHASE038_5_REPORT.md."
)


def scope_hardware_capture_enabled() -> bool:
    from rfatlas.hardware.driver_modules import PHASE038_KO

    if os.environ.get("RFATLAS_SCOPE_EXPERIMENTAL", "").strip() != "1":
        return False
    return active_profile() == "phase038" and PHASE038_KO.is_file()


# Back-compat for tests / UI imports
SCOPE_HARDWARE_CAPTURE_ENABLED = False