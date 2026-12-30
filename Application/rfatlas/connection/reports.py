"""CSV, RF CSV and HTML reports for connection diagnostics."""

from __future__ import annotations

import csv
import html
import json
from pathlib import Path

from rfatlas.connection.events import correlate_samples, merge_event_windows
from rfatlas.connection.models import ConnectionSample, DiagnosticEvent, RfObservation
from rfatlas.connection.rf_analysis import CENTRE_BIN_NOTE, apply_derived_stats, availability_note, rf_availability
from rfatlas.connection.serialize import json_safe
from rfatlas.connection.stats import session_stats
from rfatlas.connection.store import ConnectionStore


def _anon(value: str | None, enabled: bool) -> str:
    if value is None:
        return ""
    if not enabled:
        return value
    if len(value) <= 4:
        return "****"
    return value[:2] + "…" + value[-2:]


def _redact_text(text: str, samples: list[ConnectionSample], enabled: bool) -> str:
    if not enabled or not text:
        return text
    secrets = []
    for sample in samples:
        for value in (sample.ssid, sample.bssid, sample.gateway, sample.adapter_mac, sample.adapter_id, sample.adapter_name):
            if value:
                secrets.append(str(value))
    redacted = text
    for secret in sorted(set(secrets), key=len, reverse=True):
        redacted = redacted.replace(secret, _anon(secret, True))
    return redacted


def _fmt(value, unit: str = "") -> str:
    if value is None:
        return "Unavailable"
    if isinstance(value, float):
        return f"{value:.3g}{unit}"
    return f"{value}{unit}"


def _svg_series(xs: list[float], ys: list[float | None], *, title: str, ylabel: str, ymin: float | None = None, ymax: float | None = None) -> str:
    width, height = 640, 160
    pad = 36
    usable = [(x, y) for x, y in zip(xs, ys) if y is not None]
    if not usable:
        return f"<p>{html.escape(title)}: Unavailable</p>"
    x0 = 0.0
    x1 = max(xs) if xs else 1.0
    if x1 <= x0:
        x1 = x0 + 1.0
    vals = [y for _x, y in usable]
    y0 = ymin if ymin is not None else min(vals)
    y1 = ymax if ymax is not None else max(vals)
    if y1 <= y0:
        y1 = y0 + 1.0
    points = []
    last_gap = False
    for x, y in zip(xs, ys):
        if y is None:
            last_gap = True
            continue
        px = pad + (x - x0) / (x1 - x0) * (width - 2 * pad)
        py = height - pad - (y - y0) / (y1 - y0) * (height - 2 * pad)
        points.append(("M" if last_gap or not points else "L") + f"{px:.1f},{py:.1f}")
        last_gap = False
    path = " ".join(points)
    return (
        f"<figure><figcaption>{html.escape(title)}</figcaption>"
        f"<svg viewBox='0 0 {width} {height}' width='{width}' height='{height}' "
        f"style='background:#10151d;color:#d1d5db'>"
        f"<text x='8' y='16' fill='#d1d5db' font-size='11'>{html.escape(ylabel)}</text>"
        f"<text x='{pad}' y='28' fill='#d1d5db' font-size='10'>Elapsed time (s)</text>"
        f"<text x='{pad}' y='{height - 8}' fill='#d1d5db' font-size='11'>0 s</text>"
        f"<text x='{width - pad - 24}' y='{height - 8}' fill='#d1d5db' font-size='11'>{x1:.0f} s</text>"
        f"<path d='{path}' fill='none' stroke='#f5d76e' stroke-width='1.5'/>"
        f"</svg></figure>"
    )


def export_csv(session_id: str, path: Path, *, anonymise: bool = False) -> Path:
    store = ConnectionStore()
    samples = store.load_samples(session_id)
    path = Path(path)
    if anonymise and session_id in path.name:
        path = path.with_name(path.name.replace(session_id, "session"))
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "utc",
        "state",
        "ssid",
        "bssid",
        "band",
        "channel",
        "rssi_dbm",
        "signal_quality_pct",
        "tx_mbps",
        "rx_mbps",
        "gateway",
        "gateway_latency_ms",
        "gateway_status",
        "internet_status",
        "internet_latency_ms",
        "dns_status",
        "dns_latency_ms",
        "adapter_id",
        "adapter_name",
        "adapter_mac",
        "retry_count",
        "failed_count",
        "fcs_errors",
        "disconnect_reason",
        "sample_delay_s",
        "missed_deadline",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for sample in samples:
            row = {key: getattr(sample, key) for key in fields}
            if anonymise:
                for key in ("ssid", "bssid", "gateway", "adapter_id", "adapter_name", "adapter_mac"):
                    row[key] = _anon(None if row.get(key) is None else str(row.get(key)), True)
            writer.writerow({k: "" if v is None else v for k, v in row.items()})
    return path


def export_rf_csv(session_id: str, path: Path, *, anonymise: bool = False) -> Path:
    store = ConnectionStore()
    rows = store.load_rf(session_id)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "utc",
                "engine",
                "band",
                "channel",
                "path",
                "channel_context",
                "gap",
                "started_utc",
                "ended_utc",
                "peak_relative",
                "mean_relative",
                "noise_dbm",
                "cca_primary",
                "idle_percent",
                "nhm_percent",
                "power_json",
                "raw",
            ],
        )
        writer.writeheader()
        for row in rows:
            payload = apply_derived_stats(row.payload or {})
            writer.writerow(
                {
                    "utc": row.utc,
                    "engine": row.engine,
                    "band": row.band or "",
                    "channel": "" if row.channel is None else row.channel,
                    "path": "" if row.path is None else row.path,
                    "channel_context": row.channel_context,
                    "gap": row.gap,
                    "started_utc": payload.get("started_utc") or "",
                    "ended_utc": payload.get("ended_utc") or "",
                    "peak_relative": "" if payload.get("peak_relative") is None else payload.get("peak_relative"),
                    "mean_relative": "" if payload.get("mean_relative") is None else payload.get("mean_relative"),
                    "noise_dbm": "" if payload.get("noise_dbm") is None else payload.get("noise_dbm"),
                    "cca_primary": "" if payload.get("cca_primary") is None else payload.get("cca_primary"),
                    "idle_percent": "" if payload.get("idle_percent") is None else payload.get("idle_percent"),
                    "nhm_percent": "" if payload.get("nhm_percent") is None else payload.get("nhm_percent"),
                    "power_json": json.dumps(json_safe((row.payload or {}).get("power")), allow_nan=False)
                    if isinstance(json_safe((row.payload or {}).get("power")), list)
                    else "",
                    "raw": (row.payload or {}).get("raw") or "",
                }
            )
    return path


def dropout_window_notes(events: list[DiagnosticEvent], samples: list[ConnectionSample]) -> list[str]:
    notes = []
    for event in events:
        if event.kind not in {"association_loss", "gateway_failure", "internet_failure", "dns_failure"}:
            continue
        related = correlate_samples(event, samples)
        rssi = [sample.rssi_dbm for sample in related if sample.rssi_dbm is not None]
        rates = [sample.rx_mbps for sample in related if sample.rx_mbps is not None]
        rssi_text = "Unavailable" if not rssi else f"{min(rssi):.1f} to {max(rssi):.1f} dBm"
        rate_text = "Unavailable" if not rates else f"{min(rates):.0f} to {max(rates):.0f} Mbps"
        notes.append(
            f"{event.kind} at {event.utc}: {len(related)} correlated samples; "
            f"RSSI {rssi_text}; RX rate {rate_text}. Correlation is not proof of causation."
        )
    return notes


def observations(events: list[DiagnosticEvent], samples: list[ConnectionSample]) -> list[str]:
    notes = [
        "These notes describe recorded evidence. Correlation is not proof of causation.",
        "Isolated probe failures are recorded as probe failures, not confirmed wireless disconnections.",
        "Ordinary Wi-Fi link-rate adaptation is retained in the samples and is not treated as a dropout.",
    ]
    kinds = {event.kind for event in events}
    if "association_loss" in kinds:
        notes.append("One or more wireless association losses were recorded. Preceding RSSI and link-rate samples are attached for review.")
    if "gateway_failure" in kinds and "association_loss" not in kinds:
        notes.append("Gateway probes failed while association may still have been present. That pattern can indicate a local path problem beyond the Wi-Fi link.")
    if "internet_failure" in kinds and "gateway_failure" not in kinds:
        notes.append("External probes failed while the gateway still responded. That pattern can indicate an upstream connectivity problem.")
    if "dns_failure" in kinds and "internet_failure" not in kinds:
        notes.append("DNS checks failed while other probes succeeded. That pattern can indicate a resolver problem.")
    rssi = [s.rssi_dbm for s in samples if s.rssi_dbm is not None]
    if rssi and min(rssi) > -60 and "association_loss" in kinds:
        notes.append("Association loss occurred while recorded RSSI remained stronger than -60 dBm. Signal strength alone does not explain the dropout.")
    if not any(event.kind in {"association_loss", "gateway_failure", "internet_failure", "dns_failure"} for event in events):
        notes.append("No dropout events were recorded in this session.")
    return notes


def export_html(session_id: str, path: Path, *, anonymise: bool = False) -> Path:
    store = ConnectionStore()
    manifest = store.load_manifest(session_id)
    samples = store.load_samples(session_id)
    events = store.load_events(session_id)
    rf_rows = store.load_rf(session_id)
    probes = store.load_probes(session_id)
    stats = session_stats(manifest, samples, events, rf_rows, probes)
    windows = merge_event_windows(events)
    path = Path(path)
    if anonymise and session_id in path.name:
        path = path.with_name(path.name.replace(session_id, "session"))
    start = samples[0].monotonic_s if samples else 0.0
    xs = [sample.monotonic_s - start for sample in samples]
    rssi_y = [sample.rssi_dbm for sample in samples]
    lat_y = [sample.gateway_latency_ms for sample in samples]
    rf_psd = [row for row in rf_rows if row.engine == "rf_psd"]
    rf_start = rf_psd[0].monotonic_s if rf_psd else start
    rf_xs = [row.monotonic_s - start for row in rf_psd]
    rf_ys = []
    for row in rf_psd:
        derived = apply_derived_stats(row.payload or {})
        peak = derived.get("peak_relative")
        rf_ys.append(None if row.gap or peak is None else peak)
    env_rows = [row for row in rf_rows if row.engine == "environment"]
    env_xs = [row.monotonic_s - start for row in env_rows]
    env_ys = [None if row.gap else row.payload.get("noise_dbm") for row in env_rows]
    rows = []
    for event in events:
        related = correlate_samples(event, samples)
        window = ""
        if event.kind in {"association_loss", "gateway_failure", "internet_failure", "dns_failure", "bssid_change", "channel_change"}:
            window = f"{event.window_start_utc} – {event.window_end_utc}"
        rows.append(
            "<tr>"
            f"<td>{html.escape(event.utc)}</td>"
            f"<td>{html.escape(event.kind)}</td>"
            f"<td>{html.escape(_redact_text(event.summary, samples, anonymise))}</td>"
            f"<td>{'' if event.duration_s is None else f'{event.duration_s:.1f}s'}</td>"
            f"<td>{len(related)}</td>"
            f"<td>{html.escape(window)}</td>"
            "</tr>"
        )
    rf_html = []
    availability = rf_availability(rf_rows)
    last_psd_mono = None
    last_env_mono = None
    for row in rf_rows:
        payload = apply_derived_stats(row.payload or {})
        timing = payload.get("timing") or {}
        interval = None
        if row.engine == "rf_psd" and not row.gap:
            if last_psd_mono is not None:
                interval = row.monotonic_s - last_psd_mono
            last_psd_mono = row.monotonic_s
        elif row.engine == "environment" and not row.gap:
            if last_env_mono is not None:
                interval = row.monotonic_s - last_env_mono
            last_env_mono = row.monotonic_s
        rf_html.append(
            "<tr>"
            f"<td>{html.escape(row.utc)}</td>"
            f"<td>{html.escape(row.engine)}</td>"
            f"<td>{html.escape(str(row.band))} {html.escape(str(row.channel))}</td>"
            f"<td>{html.escape(row.channel_context)}</td>"
            f"<td>{_fmt(payload.get('peak_relative'))}</td>"
            f"<td>{_fmt(payload.get('noise_dbm'))}</td>"
            f"<td>{_fmt(timing.get('queue_wait_s'), ' s')}</td>"
            f"<td>{_fmt(timing.get('retune_s'), ' s')}</td>"
            f"<td>{_fmt(timing.get('verify_s'), ' s')}</td>"
            f"<td>{_fmt(timing.get('measure_s'), ' s')}</td>"
            f"<td>{_fmt(timing.get('total_s'), ' s')}</td>"
            f"<td>{_fmt(interval, ' s')}</td>"
            f"<td>{_fmt(payload.get('cca_primary'))}</td>"
            f"<td>{_fmt(payload.get('idle_percent'))}</td>"
            f"<td>{_fmt(payload.get('nhm_percent'))}</td>"
            f"<td>{html.escape(row.detail)}</td>"
            "</tr>"
        )
    obs = "".join(f"<li>{html.escape(note)}</li>" for note in observations(events, samples))
    dropout_notes = "".join(f"<li>{html.escape(note)}</li>" for note in dropout_window_notes(events, samples))
    last = samples[-1] if samples else None
    retry = stats["retry"]
    failed = stats["failed"]
    retry_text = "Unavailable" if not retry["available"] else f"delta {retry['delta']} · resets {retry['resets']}"
    failed_text = "Unavailable" if not failed["available"] else f"delta {failed['delta']} · resets {failed['resets']}"
    missing_note = ""
    note = availability_note(availability)
    if note:
        missing_note = f"<p>{html.escape(note)}</p>"
    body = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Connection diagnostics {html.escape('session' if anonymise else session_id)}</title></head>
<body>
<h1>Connection diagnostics</h1>
<p>Session {html.escape('anonymised' if anonymise else session_id)} · status {html.escape(str(manifest.get("status")))}</p>
<p>Duration: {_fmt(stats['duration_s'], ' s')} · samples {stats['sample_count']} · events {stats['event_count']}</p>
<p>Configured sample interval: {_fmt(stats['configured_sample_interval_s'], ' s')} ·
achieved {_fmt(stats['achieved_sample_interval_s'], ' s')} ·
gap min/avg/max {_fmt(stats['gap_min_s'])} / {_fmt(stats['gap_avg_s'])} / {_fmt(stats['gap_max_s'])} s ·
startup delay {_fmt(stats.get('startup_delay_s'), ' s')} ·
delayed samples {stats.get('delayed_samples', 'Unavailable')} ·
missed deadlines {stats.get('missed_deadline_samples', 'Unavailable')} ·
delayed or missed {stats['delayed_or_missed_samples']}</p>
<p>Last state: {html.escape(last.state if last else "Unavailable")} ·
SSID: {html.escape(_anon(last.ssid, anonymise) if last else "")} ·
BSSID: {html.escape(_anon(last.bssid, anonymise) if last else "")}</p>
<p>RSSI min/avg/max: {_fmt(stats['rssi']['min'], ' dBm')} / {_fmt(stats['rssi']['avg'], ' dBm')} / {_fmt(stats['rssi']['max'], ' dBm')}</p>
<p>TX Mbps min/avg/max: {_fmt(stats['tx_mbps']['min'])} / {_fmt(stats['tx_mbps']['avg'])} / {_fmt(stats['tx_mbps']['max'])} ·
RX Mbps min/avg/max: {_fmt(stats['rx_mbps']['min'])} / {_fmt(stats['rx_mbps']['avg'])} / {_fmt(stats['rx_mbps']['max'])}</p>
<p>Gateway attempts {stats['gateway']['attempts']} · success {stats['gateway']['successes']} · fail {stats['gateway']['failures']} ·
unavailable {stats['gateway'].get('unavailable', 0)} ·
loss {_fmt(stats['gateway']['packet_loss'])} · latency avg {_fmt(stats['gateway']['latency']['avg'], ' ms')}</p>
<p>Internet attempts {stats['internet']['attempts']} · success {stats['internet']['successes']} · fail {stats['internet']['failures']} ·
unavailable {stats['internet'].get('unavailable', 0)} ·
loss {_fmt(stats['internet']['packet_loss'])} · latency avg {_fmt(stats['internet']['latency']['avg'], ' ms')}</p>
<p>DNS attempts {stats['dns']['attempts']} · success {stats['dns']['successes']} · fail {stats['dns']['failures']} ·
unavailable {stats['dns'].get('unavailable', 0)}</p>
<p>BSSID changes {stats['bssid_changes']} · channel changes {stats['channel_changes']} ·
dropouts {stats['dropout_count']} · observed downtime {_fmt(stats['downtime_s'], ' s')}</p>
<p>Retry counters: {html.escape(retry_text)} · failure counters: {html.escape(failed_text)}.
Retry percentages are omitted unless a valid denominator is stored.</p>
<p>RF PSD captures {stats['rf_psd_count']} · derived peak min/avg/max {_fmt(stats['rf_psd_peak']['min'])} / {_fmt(stats['rf_psd_peak']['avg'])} / {_fmt(stats['rf_psd_peak']['max'])} relative PSD (arb.) ·
derived mean min/avg/max {_fmt((stats.get('rf_psd_mean') or {}).get('min'))} / {_fmt((stats.get('rf_psd_mean') or {}).get('avg'))} / {_fmt((stats.get('rf_psd_mean') or {}).get('max'))}</p>
<p>Configured RF interval: {_fmt(stats.get('configured_rf_interval_s'), ' s')} ·
achieved PSD-to-PSD cadence {_fmt(stats.get('achieved_psd_interval_s'), ' s')} ·
PSD interval min/max {_fmt(stats.get('psd_interval_min_s'))} / {_fmt(stats.get('psd_interval_max_s'))} s ·
achieved environmental cadence {_fmt(stats.get('achieved_environment_interval_s'), ' s')} ·
operation duration min/avg/max {_fmt((stats.get('rf_operation_duration') or {}).get('min'))} / {_fmt((stats.get('rf_operation_duration') or {}).get('avg'))} / {_fmt((stats.get('rf_operation_duration') or {}).get('max'))} s.
Configured interval is not the achieved capture cadence.</p>
<p>{html.escape(CENTRE_BIN_NOTE) if stats.get('rf_derived_excludes_centre_bin') else 'Derived RF statistics are unavailable or did not apply centre-bin exclusion.'}</p>
<p>Environment captures {stats['environment_count']} · driver noise min/avg/max {_fmt(stats['environment_noise']['min'])} / {_fmt(stats['environment_noise']['avg'])} / {_fmt(stats['environment_noise']['max'])} ·
CCA {_fmt(stats['environment_cca']['avg'])} · idle {_fmt(stats['environment_idle']['avg'])} · NHM {_fmt(stats['environment_nhm']['avg'])}</p>
{_svg_series(xs, rssi_y, title="RSSI", ylabel="dBm", ymin=-100, ymax=-20)}
{_svg_series(xs, lat_y, title="Gateway latency", ylabel="ms")}
{_svg_series(rf_xs, rf_ys, title="RF PSD peak (derived, centre-bin excluded)", ylabel="relative PSD (arb.)")}
{_svg_series(env_xs, env_ys, title="Driver noise estimate", ylabel="uncalibrated")}
<h2>Events</h2>
<table border="1" cellpadding="4">
<tr><th>UTC</th><th>Kind</th><th>Summary</th><th>Duration</th><th>Correlated samples</th><th>Window</th></tr>
{''.join(rows) or '<tr><td colspan="6">None</td></tr>'}
</table>
<h2>Merged event windows</h2>
<ul>
{''.join(f'<li>{html.escape(start)} – {html.escape(end)} ({len(ids)} events)</li>' for start, end, ids in windows) or '<li>None</li>'}
</ul>
<h2>RF and environmental measurements</h2>
{missing_note}
<table border="1" cellpadding="4">
<tr><th>UTC</th><th>Engine</th><th>Channel</th><th>Context</th><th>PSD peak</th><th>Noise</th><th>Queue wait</th><th>Retune</th><th>Verify</th><th>Measure</th><th>Total</th><th>Interval</th><th>CCA</th><th>Idle</th><th>NHM</th><th>Detail</th></tr>
{''.join(rf_html) or '<tr><td colspan="16">None recorded</td></tr>'}
</table>
<p>RF values remain relative driver units. Sequential captures are not instantaneous interference measurements.
Driver noise estimates are uncalibrated. Channel verification duration is unavailable when it cannot be measured separately from channel apply.
Interval values are time between consecutive captures of the same engine, not individual operation duration.
RF observations are not proof of the cause of a disconnection.</p>
<h2>Dropout window observations</h2>
<ul>{dropout_notes or '<li>None</li>'}</ul>
<h2>Observations and limitations</h2>
<ul>{obs}</ul>
<p>Windows signal quality percentages are not measured dBm. Missing values are omitted rather than stored as zero.
No packet payloads or credentials are collected.</p>
</body></html>
"""
    path.write_text(body, encoding="utf-8")
    export_json(session_id, path.with_suffix(".json"), anonymise=anonymise)
    return path


def export_json(session_id: str, path: Path, *, anonymise: bool = False) -> Path:
    store = ConnectionStore()
    manifest = store.load_manifest(session_id)
    samples = store.load_samples(session_id)
    events = store.load_events(session_id)
    rf_rows = store.load_rf(session_id)
    probes = store.load_probes(session_id)
    stats = session_stats(manifest, samples, events, rf_rows, probes)
    path = Path(path)
    if anonymise and session_id in path.name:
        path = path.with_name(path.name.replace(session_id, "session"))
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "session_id": "anonymised" if anonymise else session_id,
        "stats": stats,
        "rf_availability": stats.get("rf_availability"),
        "anonymised": anonymise,
        "centre_bin_note": CENTRE_BIN_NOTE,
    }
    if anonymise:
        payload["manifest_status"] = manifest.get("status")
    path.write_text(json.dumps(json_safe(payload), indent=2, allow_nan=False) + "\n", encoding="utf-8")
    return path
