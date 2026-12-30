"""Unified RF Atlas diagnostic acquisition controller."""

import threading
import time
import fcntl
import subprocess
from contextlib import contextmanager

from rfatlas.hardware.transport import RealtekTransport, UnavailableTransport
from rfatlas.hardware.errors import (
    HardwareError,
    ChannelSwitchError,
    AcquisitionError,
)
from rfatlas.hardware.host_recover import recover_windows_usb
from rfatlas.hardware.presence import hardware_present, interface_ready, list_interfaces
from rfatlas.hardware.recovery import ensure_phase037_driver, recover_adapter
from rfatlas.hardware.radio import (
    discover_channels,
    read_hardware_channel,
    set_interface_channel,
    plan_from_key,
    ensure_regulatory_au,
)
from rfatlas.hardware.channels import ChannelPlan, needs_proc_tune
from rfatlas.acquisition.rf_psd import RFPSD, parse_rf_psd_metadata
from rfatlas.hardware.proc_radio import DEFAULT_BANDWIDTH, read_proc_chan_state
from rfatlas.acquisition.bb_psd import BBPSD
from rfatlas.acquisition.environment import EnvironmentMonitor
from rfatlas.acquisition.cancel import clear_cancel
from rfatlas.acquisition.logic_analyser import LogicAnalyser
from rfatlas.acquisition.scope_mode import ScopeCapture
from rfatlas.hardware.subprocess_util import DEFAULT_PROC_TIMEOUT_S


class AcquisitionController:

    _lock = threading.RLock()

    def __init__(self):
        self.recovery_required = False
        self.requested_channel = plan_from_key("5ghz", 36)
        self.rf_channel = self.requested_channel
        self.last_working_channel: ChannelPlan | None = None
        self.verified_channel: ChannelPlan | None = None
        self.verified_band_inferred: bool = False
        self.confirmed_proc_band: str | None = None
        self._startup_complete = False
        self._driver_recovery_in_progress = False
        self._presence_misses = 0
        self.channel_catalog: list[ChannelPlan] = []
        self.hardware_available = False
        self.hardware_error = ""
        self.initialize_hardware()

    def initialize_hardware(self) -> bool:
        try:
            transport = RealtekTransport()
        except HardwareError as exc:
            self.invalidate_hardware(str(exc))
            return False
        self._bind(transport)
        self.hardware_available = True
        self.hardware_error = ""
        try:
            self.channel_catalog = discover_channels(
                self.transport.interface
            )
        except HardwareError:
            self.channel_catalog = []
        self._read_verified_channel()
        self._startup_complete = False
        return True

    def invalidate_hardware(self, reason: str = "") -> None:
        self.hardware_available = False
        self.hardware_error = reason or "RTL8852CU hardware unavailable"
        self._bind(UnavailableTransport(self.hardware_error))
        self.channel_catalog = []
        self.verified_channel = None
        self._startup_complete = False
        self.recovery_required = False

    def refresh_hardware_presence(self) -> bool:
        """Return True when RF availability changed.

        Intentional Phase037 reloads briefly drop the proc interface and may
        rename it. Those transitions are not treated as adapter removal.
        """
        if self._driver_recovery_in_progress:
            return False

        iface = getattr(self.transport, "interface", "") or ""
        if self.hardware_available:
            if interface_ready(iface):
                self._presence_misses = 0
                return False
            names = list_interfaces()
            if len(names) == 1:
                try:
                    self._bind(RealtekTransport(names[0]))
                    self.hardware_available = True
                    self.hardware_error = ""
                    self._presence_misses = 0
                    return False
                except HardwareError:
                    pass
            self._presence_misses += 1
            if self._presence_misses < 2 or names:
                return False
            self.invalidate_hardware("RTL8852CU adapter was removed")
            self._presence_misses = 0
            return True

        if (
            self.hardware_error == "RTL8852CU adapter was removed"
            and hardware_present()
        ):
            if self.initialize_hardware():
                self._presence_misses = 0
                return True
        return False

    def _bind(self, transport):
        self.transport = transport
        self.rf = RFPSD(transport)
        self.bb = BBPSD(transport)
        self.env = EnvironmentMonitor(transport)
        self.la = LogicAnalyser(transport)
        self.scope = ScopeCapture(transport)

    def _catalog(self) -> list[ChannelPlan] | None:
        return self.channel_catalog or None

    def _read_verified_channel(self) -> None:
        try:
            resolved = read_hardware_channel(
                self.transport.interface,
                catalog=self._catalog(),
                confirmed_band=self.confirmed_proc_band,
            )
            self.verified_channel = resolved.plan
            self.verified_band_inferred = resolved.band_inferred
            if self.last_working_channel is None:
                self.last_working_channel = resolved.plan
        except HardwareError:
            pass

    def ensure_startup_ready(self) -> None:
        self.refresh_hardware_presence()
        if not self.hardware_available:
            raise HardwareError(
                self.hardware_error or "RTL8852CU hardware unavailable"
            )
        if self._startup_complete:
            return

        link = subprocess.run(
            ["iw", "dev", self.transport.interface, "link"],
            capture_output=True,
            text=True,
            timeout=DEFAULT_PROC_TIMEOUT_S,
        )
        if "Not connected." not in link.stdout:
            raise HardwareError(
                "Adapter must be unassociated before diagnostics"
            )

        ensure_regulatory_au()
        self._read_verified_channel()

        try:
            self.transport.noise()
        except HardwareError:
            pass

        self._startup_complete = True

    def set_rf_channel(self, plan: ChannelPlan) -> None:
        self.requested_channel = plan
        self.rf_channel = plan

    def _apply_rf_channel(self) -> ChannelPlan:
        catalog = self._catalog()
        plan = self.requested_channel
        try:
            proc = read_proc_chan_state(self.transport.interface)
        except HardwareError:
            proc = None

        if proc is not None and not needs_proc_tune(
            proc.channel,
            proc.bandwidth,
            plan,
            confirmed_band=self.confirmed_proc_band,
        ):
            try:
                hw = read_hardware_channel(
                    self.transport.interface,
                    catalog=catalog,
                    confirmed_band=plan.band,
                )
            except HardwareError:
                hw = None
            if hw is not None and hw.plan.key == plan.key:
                self.verified_channel = hw.plan
                self.verified_band_inferred = hw.band_inferred
                self.rf_channel = hw.plan
                self.confirmed_proc_band = plan.band
                return hw.plan

        try:
            resolved = set_interface_channel(
                self.transport.interface,
                plan,
                catalog=catalog,
                confirmed_band=self.confirmed_proc_band,
            )
        except ChannelSwitchError:
            self._read_verified_channel()
            self._restore_last_working_channel()
            raise

        self.verified_channel = resolved.plan
        self.verified_band_inferred = resolved.band_inferred
        self.confirmed_proc_band = resolved.plan.band
        self.last_working_channel = resolved.plan
        self.rf_channel = resolved.plan
        return resolved.plan

    def _restore_last_working_channel(self) -> None:
        if self.last_working_channel is None:
            return
        if self.last_working_channel.key == self.requested_channel.key:
            return
        try:
            resolved = set_interface_channel(
                self.transport.interface,
                self.last_working_channel,
                catalog=self._catalog(),
                confirmed_band=self.confirmed_proc_band,
            )
            self.verified_channel = resolved.plan
            self.verified_band_inferred = resolved.band_inferred
            self.confirmed_proc_band = resolved.plan.band
            self.rf_channel = resolved.plan
        except ChannelSwitchError:
            self._read_verified_channel()

    def _try_apply_requested_channel(self) -> None:
        try:
            resolved = set_interface_channel(
                self.transport.interface,
                self.requested_channel,
                catalog=self._catalog(),
                confirmed_band=self.confirmed_proc_band,
            )
            self.verified_channel = resolved.plan
            self.verified_band_inferred = resolved.band_inferred
            self.confirmed_proc_band = resolved.plan.band
            self.last_working_channel = resolved.plan
            self.rf_channel = resolved.plan
        except ChannelSwitchError:
            self._read_verified_channel()

    @contextmanager
    def _transaction(self):
        with self._lock:
            with open("/tmp/rfatlas-acquisition.lock", "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)

    def _recover_driver(self, *, apply_requested: bool = True) -> None:
        if self._driver_recovery_in_progress:
            raise HardwareError("Recursive driver recovery blocked")

        self._driver_recovery_in_progress = True
        self.recovery_required = True
        try:
            self.confirmed_proc_band = None
            self._bind(recover_adapter(self.transport))
            self._startup_complete = False
            try:
                self.channel_catalog = discover_channels(
                    self.transport.interface
                )
            except HardwareError:
                pass
            self._read_verified_channel()
            if self.verified_channel:
                self.last_working_channel = self.verified_channel
            if apply_requested:
                self._try_apply_requested_channel()
            self.recovery_required = False
            self._startup_complete = True
            self.hardware_available = True
            self.hardware_error = ""
        except Exception:
            if not hardware_present():
                self.invalidate_hardware("RTL8852CU adapter was removed")
            raise
        finally:
            self._driver_recovery_in_progress = False

    def recover(self):
        with self._transaction():
            recover_windows_usb()
            self.refresh_hardware_presence()
            if not self.hardware_available or not hardware_present():
                try:
                    ensure_phase037_driver()
                except (HardwareError, FileNotFoundError, OSError) as exc:
                    self.invalidate_hardware(str(exc))
                    raise HardwareError(str(exc)) from exc
                if not self.initialize_hardware():
                    raise HardwareError(
                        self.hardware_error or "RTL8852CU hardware unavailable"
                    )
                self.ensure_startup_ready()
                return self.transport.noise()
            self._recover_driver(apply_requested=True)
            self.hardware_available = True
            self.hardware_error = ""
            return self.transport.noise()

    def _annotate_channel(self, result: dict, plan: ChannelPlan) -> dict:
        result["band"] = plan.band
        result["channel"] = plan.number
        result["centre_mhz"] = plan.centre_mhz
        result["requested_channel"] = self.requested_channel.number
        result["requested_band"] = self.requested_channel.band
        if self.verified_channel:
            result["verified_channel"] = self.verified_channel.number
            result["verified_band"] = self.verified_channel.band
            result["verified_centre_mhz"] = self.verified_channel.centre_mhz
            result["verified_band_inferred"] = self.verified_band_inferred
        return result

    def _verify_rf_psd_metadata(self, result: dict, plan: ChannelPlan) -> None:
        combined = "\n".join(
            part
            for part in (
                result.get("response", ""),
                result.get("raw", ""),
            )
            if part
        )
        meta = parse_rf_psd_metadata(combined)
        if meta is None:
            raise ChannelSwitchError(
                "RF PSD channel metadata missing from phl_cmd response",
                stderr="Expected PSD BW=… Chennel=… in diagnostic output",
                requested=plan,
            )
        if meta.channel != plan.number:
            raise ChannelSwitchError(
                "RF PSD channel metadata mismatch",
                stderr=(
                    f"requested ch {plan.number}, PSD reports ch {meta.channel}"
                ),
                requested=plan,
            )
        if meta.bandwidth != DEFAULT_BANDWIDTH:
            raise ChannelSwitchError(
                "RF PSD bandwidth metadata mismatch",
                stderr=(
                    f"expected BW {DEFAULT_BANDWIDTH}, "
                    f"PSD reports BW {meta.bandwidth}"
                ),
                requested=plan,
            )
        result["rf_psd_channel"] = meta.channel
        result["rf_psd_bw"] = meta.bandwidth

    def _should_auto_recover(self, exc: Exception) -> bool:
        if isinstance(exc, (ChannelSwitchError, AcquisitionError)):
            return False
        message = str(exc).lower()
        markers = (
            "psd",
            "restore",
            "hardware",
            "endpoint",
            "expected",
            "bins",
            "timed out",
        )
        return any(marker in message for marker in markers)

    def capture(self, engine, path=0):
        with self._transaction():
            clear_cancel()
            self.refresh_hardware_presence()
            if not self.hardware_available:
                raise HardwareError(
                    self.hardware_error or "RTL8852CU hardware unavailable"
                )
            if self.recovery_required:
                raise HardwareError("Hardware recovery required")

            try:
                self.ensure_startup_ready()
                return self._capture_inner(engine, path)
            except ChannelSwitchError:
                raise
            except AcquisitionError:
                raise
            except Exception as exc:
                if engine == "bb_psd":
                    raise AcquisitionError(str(exc), cause=exc) from exc
                if engine in ("scope", "logic_analyser"):
                    self._raise_scope_acquisition_failure(exc, engine=engine)
                if self._driver_recovery_in_progress:
                    self.recovery_required = True
                    raise AcquisitionError(str(exc), cause=exc) from exc
                if not self._should_auto_recover(exc):
                    self.recovery_required = True
                    raise AcquisitionError(str(exc), cause=exc) from exc

                original = exc
                try:
                    self._recover_driver(apply_requested=True)
                    self.ensure_startup_ready()
                    return self._capture_inner(engine, path)
                except Exception as recovery_exc:
                    self.recovery_required = True
                    raise AcquisitionError(
                        f"Automatic recovery failed: {recovery_exc}",
                        cause=original,
                    ) from recovery_exc

    def _raise_scope_acquisition_failure(
        self, exc: Exception, *, engine: str = "scope"
    ) -> None:
        """Restore adapter after a failed scope or LA capture without retrying it."""
        acquisition_msg = str(exc)
        recovery_succeeded = False
        recovery_detail = ""
        try:
            self._recover_driver(apply_requested=True)
            self.ensure_startup_ready()
            recovery_succeeded = True
            if engine == "logic_analyser":
                recovery_detail = (
                    "driver reload completed; failed logic analyser capture "
                    "was not retried"
                )
            else:
                recovery_detail = (
                    "driver reload completed; failed scope profile was not retried"
                )
        except Exception as rec_exc:
            self.recovery_required = True
            recovery_detail = str(rec_exc)

        raise AcquisitionError(
            acquisition_msg,
            cause=exc,
            recovery_attempted=True,
            recovery_succeeded=recovery_succeeded,
            recovery_detail=recovery_detail,
        ) from exc

    def _capture_inner(self, engine, path=0):
        if engine == "rf_psd":
            apply_started = time.monotonic()
            already = (
                self.verified_channel is not None
                and self.verified_channel.key == self.requested_channel.key
            )
            plan = self._apply_rf_channel()
            apply_s = time.monotonic() - apply_started
            measure_started = time.monotonic()
            result = self.rf.capture(path)
            measure_s = time.monotonic() - measure_started
            self._verify_rf_psd_metadata(result, plan)
            result = self._annotate_channel(result, plan)
            result["timing"] = {
                "retune_s": 0.0 if already else apply_s,
                "channel_apply_s": apply_s,
                "verify_s": None,
                "measure_s": measure_s,
                "total_s": apply_s + measure_s,
            }
            result["adapter"] = getattr(self.transport, "interface", None)
            return result

        if engine == "environment":
            plan = self._apply_rf_channel()
            if self.verified_channel is None or self.verified_channel.key != plan.key:
                raise ChannelSwitchError(
                    "Environment channel was not verified after tuning",
                    stderr=(
                        f"requested {plan.band} ch {plan.number}, "
                        f"verified {None if self.verified_channel is None else self.verified_channel.key}"
                    ),
                    requested=plan,
                )
            result = self.env.capture()
            result = self._annotate_channel(result, plan)
            result["channel_context"] = (
                "inferred" if self.verified_band_inferred else "confirmed"
            )
            result["bandwidth_mhz"] = 20
            result["requested_channel_applied"] = True
            return result

        if engine == "bb_psd":
            plan = self._apply_rf_channel()
            try:
                result = self.bb.capture(
                    path, channel=plan.number, band=plan.band
                )
            finally:
                self._recover_driver(apply_requested=True)

            result = self._annotate_channel(result, plan)
            result["recovery_required"] = False
            result["recovery_completed"] = True
            result["auto_recovery"] = True
            return result

        if engine == "logic_analyser":
            plan = self._apply_rf_channel()
            if self.verified_channel is None or self.verified_channel.key != plan.key:
                raise ChannelSwitchError(
                    "Logic analyser channel was not verified after tuning",
                    stderr=(
                        f"requested {plan.band} ch {plan.number}, "
                        f"verified {None if self.verified_channel is None else self.verified_channel.key}"
                    ),
                    requested=plan,
                )
            result = self.la.capture()
            result = self._annotate_channel(result, plan)
            result["requested_channel_applied"] = True
            return result

        if engine == "scope":
            ids = ScopeCapture.profile_ids()
            profile_id = (
                ids[path]
                if 0 <= path < len(ids)
                else None
            )
            return self.scope.capture(profile_id)

        raise ValueError(f"Unknown engine: {engine}")