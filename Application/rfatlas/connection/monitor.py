"""Independent connection, probe, OS-event and RF monitoring workers."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable

from rfatlas.connection.backend import ConnectionBackend
from rfatlas.connection.events import EventDetector
from rfatlas.connection.factory import create_backend
from rfatlas.connection.models import (
    MODE_COMBINED,
    MODE_CONNECTION,
    MODE_RF,
    ConnectionConfig,
    ConnectionSample,
    DiagnosticEvent,
    ProbeResult,
    RfObservation,
    utc_now_iso,
)
from rfatlas.connection.platform import preferred_platform
from rfatlas.connection.rf_analysis import CENTRE_BIN_NOTE, apply_derived_stats, power_bins
from rfatlas.connection.serialize import prepare_payload
from rfatlas.connection.stats import dropout_incidents
from rfatlas.connection.store import ConnectionStore
from rfatlas.hardware.channels import find_plan
from rfatlas.hardware.radio import plan_from_key

RF_VERIFY_ATTEMPTS = 3
RF_VERIFY_DELAY_S = 0.35


def _rf_payload(payload: dict) -> dict:
    stored = prepare_payload(payload)
    power = stored.get("power")
    if power_bins(power) is not None:
        stored["power"] = power
        stored["units"] = payload.get("units") or payload.get("unit") or "relative PSD (arb.)"
        stored["note"] = "Sequential RF captures are not instantaneous interference measurements."
        stored = apply_derived_stats(stored)
        stored["centre_bin_note"] = CENTRE_BIN_NOTE
    stored["calibration"] = "RF values remain relative driver units."
    return stored


def _env_payload(payload: dict) -> dict:
    stored = prepare_payload(payload)
    stored["calibration"] = (
        "Driver noise is nhm_pwr - 110 from the NHM report and is not a calibrated dBm measurement."
    )
    return stored


class ConnectionMonitor:
    def __init__(
        self,
        backend: ConnectionBackend | None = None,
        *,
        probe_backend: ConnectionBackend | None = None,
        rf_acquire: Callable[[str, int, int], dict] | None = None,
        env_acquire: Callable[[], dict] | None = None,
        channel_catalog: list | None = None,
    ):
        self.backend = backend
        self.probe_backend = probe_backend
        self.rf_acquire = rf_acquire
        self.env_acquire = env_acquire
        self.channel_catalog = channel_catalog or []
        self.store = ConnectionStore()
        self.config = ConnectionConfig()
        self.detector = EventDetector(self.config)
        self.samples: deque[ConnectionSample] = deque(maxlen=self.config.graph_limit)
        self.events: list[DiagnosticEvent] = []
        self.rf_observations: deque[RfObservation] = deque(maxlen=self.config.graph_limit)
        self.latest: ConnectionSample | None = None
        self.session_id: str | None = None
        self.running = False
        self.started_monotonic: float | None = None
        self.started_utc: str | None = None
        self._armed_monotonic: float | None = None
        self.dropout_count = 0
        self.downtime_s = 0.0
        self._down_since: float | None = None
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._backend_lock = threading.Lock()
        self._listeners: list[Callable[[], None]] = []
        self.last_error = ""
        self._latest_gateway: ProbeResult | None = None
        self._latest_internet: ProbeResult | None = None
        self._latest_dns: ProbeResult | None = None
        self._probe_busy = False
        self._dns_busy = False
        self.stats = self._empty_stats()
        self.rf_status = self._empty_rf_status()
        self._last_rf_channel: tuple[str, int] | None = None
        self._last_rf_end: float | None = None
        self._last_psd_monotonic: float | None = None
        self._last_env_monotonic: float | None = None
        self._rf_needs_retune = False
        self._owns_backends = backend is None

    def _empty_stats(self) -> dict:
        return {
            "samples": 0,
            "missed_deadlines": 0,
            "delayed_samples": 0,
            "dropped_samples": 0,
            "probe_attempts": 0,
            "probe_skipped_overlap": 0,
            "dns_attempts": 0,
            "rf_success": 0,
            "rf_failed": 0,
            "rf_persisted": 0,
            "env_success": 0,
            "env_failed": 0,
            "env_persisted": 0,
            "persist_failed": 0,
            "rf_skipped": 0,
            "rf_waiting": 0,
        }

    def _empty_rf_status(self) -> dict:
        return {
            "state": "disabled",
            "adapter": None,
            "requested_band": None,
            "requested_channel": None,
            "verified_band": None,
            "verified_channel": None,
            "channel_context": "unmeasured",
            "rf_success": 0,
            "rf_persisted": 0,
            "env_success": 0,
            "env_persisted": 0,
            "persist_failed": 0,
            "failed": 0,
            "last_success_utc": None,
            "cadence_s": None,
            "configured_interval_s": None,
            "psd_interval_s": None,
            "env_interval_s": None,
            "retune_s": None,
            "measure_s": None,
            "total_s": None,
            "error": "",
            "summary": "",
        }

    def on_update(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def _notify(self) -> None:
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:
                pass

    def _ensure_backends(self) -> tuple[ConnectionBackend, ConnectionBackend]:
        with self._backend_lock:
            if self.backend is None:
                self.backend = create_backend()
            if self.probe_backend is None:
                windows_probe = preferred_platform() == "windows" and (
                    self._owns_backends or getattr(self.backend, "platform", "") == "windows"
                )
                if windows_probe:
                    self.probe_backend = create_backend("windows")
                else:
                    self.probe_backend = self.backend
            return self.backend, self.probe_backend

    def start(self, config: ConnectionConfig) -> None:
        if self.running:
            return
        self.config = config
        self.detector = EventDetector(config)
        self.samples = deque(maxlen=config.graph_limit)
        self.events = []
        self.rf_observations = deque(maxlen=config.graph_limit)
        self.dropout_count = 0
        self.downtime_s = 0.0
        self._down_since = None
        self.last_error = ""
        self.session_id = None
        self.stats = self._empty_stats()
        self.rf_status = self._empty_rf_status()
        self._latest_gateway = None
        self._latest_internet = None
        self._latest_dns = None
        self._last_rf_channel = None
        self._last_rf_end = None
        self._last_psd_monotonic = None
        self._last_env_monotonic = None
        self._rf_needs_retune = False
        self._dns_wait_started = None
        if config.record:
            manifest = self.store.create(config, title=f"Connection diagnostics ({config.mode})")
            self.session_id = str(manifest["session_id"])
        self._stop.clear()
        self.running = True
        self.started_monotonic = None
        self._armed_monotonic = time.monotonic()
        self.started_utc = utc_now_iso()
        workers = [self._connection_loop]
        if config.mode != MODE_RF:
            workers.extend([self._probe_loop, self._dns_loop, self._os_event_loop])
        if config.mode in {MODE_RF, MODE_COMBINED} or (config.rf_recording and config.mode != MODE_CONNECTION):
            self.rf_status["state"] = "waiting_for_channel"
            self.rf_status["configured_interval_s"] = config.rf_interval_s
            workers.append(self._rf_loop)
        self._threads = []
        if config.mode != MODE_RF:
            warmup = threading.Thread(
                target=self._warmup_probe_backend, name="rfatlas-probe-warmup", daemon=True
            )
            self._threads.append(warmup)
            warmup.start()
        for target in workers:
            thread = threading.Thread(target=target, name=f"rfatlas-{target.__name__}", daemon=True)
            self._threads.append(thread)
            thread.start()
        watcher = threading.Thread(target=self._watch_duration, name="rfatlas-connection-watch", daemon=True)
        self._threads.append(watcher)
        watcher.start()

    def request_stop(self) -> None:
        self._stop.set()

    def stop(self, *, wait: bool = True) -> None:
        self.request_stop()
        if not wait:
            thread = threading.Thread(
                target=self._finish_stop, name="rfatlas-connection-stop", daemon=True
            )
            thread.start()
            return
        self._finish_stop()

    def _finish_stop(self) -> None:
        for thread in list(self._threads):
            if thread is threading.current_thread():
                continue
            thread.join(timeout=6.0)
        self._threads = []
        self.running = False
        if self.session_id:
            try:
                self.store.finish(self.session_id)
            except OSError:
                pass
        self._close_backends()
        self._notify()

    def _close_backends(self) -> None:
        probe = self.probe_backend
        backend = self.backend
        if probe is not None and probe is not backend:
            try:
                probe.close()
            except Exception:
                pass
            self.probe_backend = None
        if self._owns_backends:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
            self.backend = None
            self.probe_backend = None

    def snapshot(self) -> dict:
        with self._lock:
            elapsed = 0.0
            if self.started_monotonic is not None:
                elapsed = time.monotonic() - self.started_monotonic
            initializing = bool(self.running and self.started_monotonic is None)
            downtime = self.downtime_s
            if self._down_since is not None:
                downtime += time.monotonic() - self._down_since
            return {
                "running": self.running,
                "session_id": self.session_id,
                "started_utc": self.started_utc,
                "started_monotonic": self.started_monotonic,
                "latest": None if self.latest is None else self.latest.to_dict(),
                "events": [event.to_dict() for event in self.events[-200:]],
                "samples": [sample.to_dict() for sample in list(self.samples)],
                "rf": [item.to_dict() for item in list(self.rf_observations)],
                "elapsed_s": elapsed,
                "initializing": initializing,
                "dropout_count": self.dropout_count,
                "downtime_s": downtime,
                "error": self.last_error,
                "stats": dict(self.stats),
                "rf_status": dict(self.rf_status),
            }

    def _watch_duration(self) -> None:
        while not self._stop.is_set():
            if self.config.duration_s and self.started_monotonic is not None:
                if time.monotonic() - self.started_monotonic >= self.config.duration_s:
                    self._stop.set()
                    break
            self._stop.wait(0.1)
        self.running = False
        self._notify()

    def _wait_deadline(self, deadline: float) -> bool:
        remaining = deadline - time.monotonic()
        if remaining > 0:
            return self._stop.wait(remaining)
        return self._stop.is_set()

    def _connection_loop(self) -> None:
        interval = max(0.2, self.config.sample_interval_s)
        backend, _probe = self._ensure_backends()
        try:
            backend.list_adapters()
        except Exception:
            pass
        deadline = time.monotonic()
        try:
            while not self._stop.is_set():
                if self._wait_deadline(deadline):
                    break
                intended = deadline
                started = time.monotonic()
                delay = max(0.0, started - intended)
                missed = delay > interval
                if self.config.mode == MODE_RF:
                    sample = ConnectionSample(
                        utc=utc_now_iso(),
                        monotonic_s=started,
                        state="unmeasured",
                        notes=["RF-only mode does not sample the connected adapter."],
                    )
                else:
                    sample = backend.sample(self.config.adapter_id)
                sample.sample_delay_s = delay
                sample.missed_deadline = missed
                self._attach_latest_probes(sample)
                self._accept_sample(sample)
                deadline = intended + interval
                if time.monotonic() > deadline:
                    self.stats["missed_deadlines"] += 1
                    deadline = time.monotonic()
        except Exception as exc:
            self.last_error = str(exc)

    def _attach_latest_probes(self, sample: ConnectionSample) -> None:
        with self._lock:
            gateway = self._latest_gateway
            internet = self._latest_internet
            dns = self._latest_dns
        if gateway is not None:
            sample.gateway_status = gateway.status
            sample.gateway_latency_ms = gateway.latency_ms
        if internet is not None:
            sample.internet_target = internet.target
            sample.internet_status = internet.status
            sample.internet_latency_ms = internet.latency_ms
        if dns is not None:
            sample.dns_name = dns.target
            sample.dns_status = dns.status
            sample.dns_latency_ms = dns.latency_ms

    def _warmup_probe_backend(self) -> None:
        try:
            _backend, probe_backend = self._ensure_backends()
            warmup = getattr(probe_backend, "warmup", None)
            if callable(warmup):
                warmup()
        except Exception as exc:
            self.last_error = f"Probe helper unavailable: {exc}"

    def _probe_loop(self) -> None:
        interval = max(0.2, self.config.probe_interval_s)
        _backend, probe_backend = self._ensure_backends()
        deadline = time.monotonic()
        while not self._stop.is_set():
            if self._wait_deadline(deadline):
                break
            intended = deadline
            if self.latest is None:
                deadline = time.monotonic() + 0.1
                continue
            if self._probe_busy:
                self.stats["probe_skipped_overlap"] += 1
                deadline = intended + interval
                continue
            self._probe_busy = True
            try:
                gateway = None if self.latest is None else self.latest.gateway
                timeout = self.config.probe_timeout_s
                started = time.monotonic()
                gw = probe_backend.probe_gateway(gateway, timeout)
                inet = probe_backend.probe_internet(self.config.internet_target, timeout)
                elapsed = time.monotonic() - started
                with self._lock:
                    self._latest_gateway = gw
                    self._latest_internet = inet
                self.stats["probe_attempts"] += 1
                self._record_probe("gateway", gw, elapsed, intended)
                self._record_probe("internet", inet, elapsed, intended)
            except Exception as exc:
                self.last_error = f"Probe failed: {exc}"
            finally:
                self._probe_busy = False
            deadline = intended + interval
            if time.monotonic() > deadline:
                deadline = time.monotonic()

    def _dns_loop(self) -> None:
        interval = max(1.0, self.config.dns_interval_s)
        deadline = time.monotonic()
        _backend, probe_backend = self._ensure_backends()
        try:
            while not self._stop.is_set():
                if self._wait_deadline(deadline):
                    break
                intended = deadline
                if self.latest is None:
                    deadline = intended + interval
                    continue
                if self.stats.get("probe_attempts", 0) < 1:
                    if self._dns_wait_started is None:
                        self._dns_wait_started = time.monotonic()
                    if time.monotonic() - self._dns_wait_started < 3.0:
                        deadline = time.monotonic() + 0.1
                        continue
                if self._dns_busy:
                    deadline = intended + interval
                    continue
                self._dns_busy = True
                try:
                    timeout = max(self.config.probe_timeout_s, 2.0)
                    started = time.monotonic()
                    dns = probe_backend.probe_dns(self.config.dns_name, timeout)
                    elapsed = time.monotonic() - started
                    with self._lock:
                        self._latest_dns = dns
                    self.stats["dns_attempts"] += 1
                    self._record_probe("dns", dns, elapsed, intended)
                except Exception as exc:
                    self.last_error = f"DNS probe failed: {exc}"
                finally:
                    self._dns_busy = False
                deadline = intended + interval
                if time.monotonic() > deadline:
                    deadline = time.monotonic()
        except Exception as exc:
            self.last_error = str(exc)

    def _os_event_loop(self) -> None:
        backend, _probe = self._ensure_backends()
        try:
            backend.prime_os_events()
        except Exception:
            pass
        try:
            while not self._stop.is_set():
                try:
                    events = backend.recent_os_events()
                except Exception:
                    events = []
                for event in events:
                    self._accept_event(event)
                self._stop.wait(2.0)
        except Exception as exc:
            self.last_error = str(exc)

    def _record_probe(self, kind: str, result: ProbeResult, elapsed: float, intended: float) -> None:
        if not self.session_id:
            return
        try:
            self.store.append_probe(
                self.session_id,
                {
                    "utc": utc_now_iso(),
                    "monotonic_s": time.monotonic(),
                    "kind": kind,
                    "target": result.target,
                    "status": result.status,
                    "latency_ms": result.latency_ms,
                    "detail": result.detail,
                    "elapsed_s": elapsed,
                    "delay_s": max(0.0, time.monotonic() - intended),
                    "timeout": result.status == "failed" and "timeout" in (result.detail or "").lower(),
                },
            )
        except Exception as exc:
            self.last_error = f"Probe write failed: {exc}"

    def _accept_sample(self, sample: ConnectionSample) -> None:
        events = self.detector.observe(sample)
        with self._lock:
            if self.started_monotonic is None:
                self.started_monotonic = sample.monotonic_s
            self.latest = sample
            if len(self.samples) == self.samples.maxlen:
                self.stats["dropped_samples"] += 1
            self.samples.append(sample)
            self.stats["samples"] += 1
            if sample.missed_deadline:
                self.stats["missed_deadlines"] += 1
            if sample.sample_delay_s and sample.sample_delay_s > 0.25:
                self.stats["delayed_samples"] += 1
            if sample.state != "connected" and self.config.mode != MODE_RF:
                if self._down_since is None:
                    self._down_since = sample.monotonic_s
                self._rf_needs_retune = True
                self._last_rf_channel = None
            elif self._down_since is not None:
                self.downtime_s += sample.monotonic_s - self._down_since
                self._down_since = None
            if sample.state == "connected" and sample.band and sample.channel:
                current = (str(sample.band), int(sample.channel))
                if self._last_rf_channel is not None and current != self._last_rf_channel:
                    self._rf_needs_retune = True
                elif self._last_rf_channel is None and self.stats.get("rf_success"):
                    self._rf_needs_retune = True
            for event in events:
                self.events.append(event)
            self.dropout_count = len(dropout_incidents(self.events))
        if self.session_id:
            try:
                self.store.append_sample(self.session_id, sample)
                for event in events:
                    self.store.append_event(self.session_id, event)
            except Exception as exc:
                self.last_error = f"Recording write failed: {exc}"
        self._notify()

    def _accept_event(self, event: DiagnosticEvent) -> None:
        with self._lock:
            self.events.append(event)
            self.dropout_count = len(dropout_incidents(self.events))
        if self.session_id:
            self.store.append_event(self.session_id, event)
        self._notify()

    def _connected_channel(self) -> tuple[str | None, int | None]:
        sample = self.latest
        if self.config.mode == MODE_RF:
            if sample is not None and sample.band and sample.channel:
                return str(sample.band), int(sample.channel)
            return "5ghz", 36
        if sample is None or sample.state != "connected" or not sample.band or not sample.channel:
            return None, None
        return str(sample.band), int(sample.channel)

    def _rf_loop(self) -> None:
        interval = max(0.5, self.config.rf_interval_s)
        deadline = time.monotonic()
        while not self._stop.is_set():
            try:
                if self._wait_deadline(deadline):
                    break
                intended = deadline
                queue_wait = max(0.0, time.monotonic() - intended)
                acquired = self._acquire_rf(queue_wait)
                finished = time.monotonic()
                deadline = intended + interval
                if finished > deadline:
                    deadline = finished
                if not acquired:
                    deadline = min(deadline, time.monotonic() + 0.2)
            except Exception as exc:
                self.last_error = str(exc)
                self.rf_status["state"] = "failed"
                self.rf_status["error"] = str(exc)
                if self._stop.wait(0.2):
                    break

    def _acquire_rf(self, queue_wait_s: float) -> bool:
        band, channel = self._connected_channel()
        self.rf_status["requested_band"] = band
        self.rf_status["requested_channel"] = channel
        self.rf_status["configured_interval_s"] = self.config.rf_interval_s
        if not band or not channel:
            self.stats["rf_waiting"] += 1
            self.rf_status["state"] = "waiting_for_channel"
            self.rf_status["channel_context"] = "waiting"
            self.rf_status["summary"] = "Waiting for a connected band and channel before RF acquisition."
            self.rf_status["error"] = ""
            return False
        plan = find_plan(self.channel_catalog, band, int(channel)) if self.channel_catalog else None
        if plan is None:
            try:
                plan = plan_from_key(band, int(channel))
            except Exception:
                plan = None
        if self.rf_acquire is None or plan is None:
            observation = RfObservation(
                utc=utc_now_iso(),
                monotonic_s=time.monotonic(),
                engine="rf_psd",
                band=band,
                channel=int(channel),
                path=self.config.rf_path,
                channel_context="unmeasured",
                gap=True,
                detail="RF acquisition is not available in this session.",
            )
            self.stats["rf_skipped"] += 1
            self.rf_status["state"] = "unavailable"
            self._accept_rf(observation)
            return True
        self.rf_status["state"] = "acquiring"
        started_utc = utc_now_iso()
        started = time.monotonic()
        last_error = ""
        payload = None
        for attempt in range(1, RF_VERIFY_ATTEMPTS + 1):
            try:
                payload = self.rf_acquire(band, int(channel), self.config.rf_path)
                verified_band = None if not isinstance(payload, dict) else payload.get("verified_band")
                verified_channel = None if not isinstance(payload, dict) else payload.get("verified_channel")
                if verified_band is None or verified_channel is None:
                    raise RuntimeError(
                        f"RF adapter channel was not verified. Requested {band} {channel}; actual channel unavailable."
                    )
                if str(verified_band) != str(band) or int(verified_channel) != int(channel):
                    raise RuntimeError(
                        f"RF adapter channel {verified_band} {verified_channel} does not match connected channel {band} {channel}"
                    )
                last_error = ""
                break
            except Exception as exc:
                last_error = str(exc)
                payload = None
                self.rf_status["state"] = "verifying"
                self.rf_status["error"] = last_error
                self.rf_status["verify_attempt"] = attempt
                if attempt < RF_VERIFY_ATTEMPTS and self._stop.wait(RF_VERIFY_DELAY_S):
                    return False
        ended = time.monotonic()
        if payload is None:
            observation = RfObservation(
                utc=utc_now_iso(),
                monotonic_s=ended,
                engine="rf_psd",
                band=band,
                channel=int(channel),
                path=self.config.rf_path,
                channel_context="failed",
                gap=True,
                detail=last_error or "RF channel verification failed.",
                payload={
                    "timing": {
                        "queue_wait_s": queue_wait_s,
                        "configured_interval_s": self.config.rf_interval_s,
                    },
                    "started_utc": started_utc,
                    "requested_band": band,
                    "requested_channel": int(channel),
                },
            )
            self.stats["rf_failed"] += 1
            self.rf_status.update(
                {
                    "state": "failed",
                    "failed": self.stats["rf_failed"] + self.stats["env_failed"],
                    "error": last_error,
                    "channel_context": "failed",
                }
            )
            self._accept_rf(observation)
            return True
        timing = dict(payload.get("timing") or {})
        timing.setdefault("queue_wait_s", queue_wait_s)
        timing.setdefault("total_s", ended - started)
        timing["operation_s"] = timing.get("total_s")
        timing["configured_interval_s"] = self.config.rf_interval_s
        if timing.get("verify_s") is None and "verify_s" not in timing:
            timing["verify_s"] = None
        if self._last_psd_monotonic is not None:
            timing["interval_s"] = ended - self._last_psd_monotonic
            timing["psd_interval_s"] = timing["interval_s"]
        else:
            timing["interval_s"] = None
            timing["psd_interval_s"] = None
        verified_band = payload.get("verified_band")
        verified_channel = payload.get("verified_channel")
        context = str(payload.get("channel_context") or "confirmed")
        stored = _rf_payload(payload)
        stored["timing"] = timing
        stored["started_utc"] = started_utc
        stored["ended_utc"] = utc_now_iso()
        stored["path"] = self.config.rf_path
        stored["requested_band"] = band
        stored["requested_channel"] = int(channel)
        stored["verified_band"] = verified_band
        stored["verified_channel"] = verified_channel
        detail = f"RF capture completed in {timing.get('total_s', ended - started):.2f}s"
        observation = RfObservation(
            utc=utc_now_iso(),
            monotonic_s=ended,
            engine="rf_psd",
            band=str(verified_band),
            channel=int(verified_channel),
            path=self.config.rf_path,
            channel_context=context,
            gap=False,
            detail=detail,
            payload=stored,
        )
        self._last_rf_channel = (str(band), int(channel))
        self._rf_needs_retune = False
        self._last_psd_monotonic = ended
        self.stats["rf_success"] += 1
        self.rf_status.update(
            {
                "state": "successful",
                "verified_band": verified_band,
                "verified_channel": verified_channel,
                "channel_context": context,
                "rf_success": self.stats["rf_success"],
                "last_success_utc": observation.utc,
                "retune_s": timing.get("retune_s"),
                "measure_s": timing.get("measure_s"),
                "total_s": timing.get("total_s"),
                "psd_interval_s": timing.get("psd_interval_s"),
                "cadence_s": timing.get("psd_interval_s"),
                "configured_interval_s": self.config.rf_interval_s,
                "error": "",
                "summary": _rf_status_summary(stored),
                "adapter": payload.get("adapter") or payload.get("interface"),
            }
        )
        self._accept_rf(observation)
        if self.config.environment and self.env_acquire is not None:
            env_started = utc_now_iso()
            env_t0 = time.monotonic()
            try:
                env = self.env_acquire()
                env_elapsed = time.monotonic() - env_t0
                env_ended = time.monotonic()
                stored = _env_payload(env if isinstance(env, dict) else {})
                stored["started_utc"] = env_started
                stored["ended_utc"] = utc_now_iso()
                env_timing = {"measure_s": env_elapsed, "total_s": env_elapsed, "operation_s": env_elapsed}
                if self._last_env_monotonic is not None:
                    env_timing["interval_s"] = env_ended - self._last_env_monotonic
                    env_timing["environment_interval_s"] = env_timing["interval_s"]
                else:
                    env_timing["interval_s"] = None
                    env_timing["environment_interval_s"] = None
                stored["timing"] = env_timing
                self._last_env_monotonic = env_ended
                self.rf_status["env_interval_s"] = env_timing.get("environment_interval_s")
                self._accept_rf(
                    RfObservation(
                        utc=utc_now_iso(),
                        monotonic_s=env_ended,
                        engine="environment",
                        band=band,
                        channel=int(channel),
                        path=self.config.rf_path,
                        channel_context=str(env.get("channel_context") or "recorded"),
                        payload=stored,
                    )
                )
                self.stats["env_success"] += 1
                self.rf_status["env_success"] = self.stats["env_success"]
                self.rf_status["env_persisted"] = self.stats["env_persisted"]
                self.rf_status["summary"] = (
                    (self.rf_status.get("summary") or "") + " · " + _env_status_summary(stored)
                ).strip(" ·")
            except Exception as exc:
                self._accept_rf(
                    RfObservation(
                        utc=utc_now_iso(),
                        monotonic_s=time.monotonic(),
                        engine="environment",
                        band=band,
                        channel=int(channel),
                        path=self.config.rf_path,
                        channel_context="failed",
                        gap=True,
                        detail=str(exc),
                    )
                )
                self.stats["env_failed"] += 1
                self.rf_status["failed"] = self.stats["rf_failed"] + self.stats["env_failed"]
                self.rf_status["error"] = str(exc)
        return True

    def _accept_rf(self, observation: RfObservation) -> None:
        observation.payload = prepare_payload(observation.payload)
        with self._lock:
            self.rf_observations.append(observation)
        if self.session_id:
            try:
                self.store.append_rf(self.session_id, observation)
                if observation.engine == "rf_psd" and not observation.gap:
                    self.stats["rf_persisted"] += 1
                    self.rf_status["rf_persisted"] = self.stats["rf_persisted"]
                elif observation.engine == "environment" and not observation.gap:
                    self.stats["env_persisted"] += 1
                    self.rf_status["env_persisted"] = self.stats["env_persisted"]
            except Exception as exc:
                self.stats["persist_failed"] += 1
                self.rf_status["persist_failed"] = self.stats["persist_failed"]
                self.rf_status["error"] = f"Recording failed: {exc}"
                self.last_error = str(exc)
        self._notify()


def _rf_status_summary(payload: dict) -> str:
    peak = payload.get("peak_relative")
    mean = payload.get("mean_relative")
    if peak is None:
        return "RF PSD metadata only"
    suffix = " · centre-bin excluded from derived stats" if payload.get("derived_excludes_centre_bin") else ""
    return f"PSD peak {peak:.3g}, mean {mean:.3g} relative PSD (arb.){suffix}"


def _env_status_summary(payload: dict) -> str:
    parts = []
    if payload.get("cca_primary") is not None:
        parts.append(f"CCA {payload['cca_primary']}")
    if payload.get("idle_percent") is not None:
        parts.append(f"idle {payload['idle_percent']}%")
    if payload.get("nhm_percent") is not None:
        parts.append(f"NHM {payload['nhm_percent']}%")
    if payload.get("noise_dbm") is not None:
        parts.append(f"driver noise {payload['noise_dbm']} (uncalibrated)")
    return ", ".join(parts) if parts else "Environment recorded"
