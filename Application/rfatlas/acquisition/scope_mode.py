"""Scope Mode capture (Phase038 USB path + legacy LA-ring profiles)."""

from __future__ import annotations

from rfatlas.acquisition.la_capture_engine import LaCaptureEngine, LaCaptureParams
from rfatlas.acquisition.scope_profiles import (
    DEFAULT_SCOPE_PROFILE,
    SCOPE_HARDWARE_BLOCK_REASON,
    SCOPE_PROFILES,
    ScopeProfile,
    scope_hardware_capture_enabled,
)
from rfatlas.acquisition.scope_usb_capture import ScopeUsbCapture
from rfatlas.hardware.transport import HardwareError


class ScopeCapture:

    def __init__(self, transport):
        self.transport = transport
        self._la_engine = LaCaptureEngine(transport)
        self._usb = ScopeUsbCapture(transport)

    @staticmethod
    def profile_ids() -> list[str]:
        return list(SCOPE_PROFILES.keys())

    def capture(self, profile_id: str | None = None) -> dict:
        if not scope_hardware_capture_enabled():
            raise HardwareError(SCOPE_HARDWARE_BLOCK_REASON)
        pid = profile_id or DEFAULT_SCOPE_PROFILE
        profile = SCOPE_PROFILES.get(pid)
        if profile is None:
            raise ValueError(f"Unknown scope profile: {pid}")
        if profile.uses_usb_scope():
            return self._usb.capture(profile.profile_id)
        params = _params_from_profile(profile)
        return self._la_engine.run(params)


def _params_from_profile(profile: ScopeProfile) -> LaCaptureParams:
    return LaCaptureParams(
        engine="scope",
        scope_opt_mode=profile.scope_opt_mode,
        trigger_cmd=profile.trigger_cmd,
        rtl_test_case=profile.rtl_test_case,
        not_stop_trig=profile.not_stop_trig,
        log_subdir="Scope_Sessions",
        log_prefix="scope_session",
        profile_id=profile.profile_id,
    )