"""BUG-035: overlapping dropout notifications count as one incident."""

from __future__ import annotations

import unittest

from rfatlas.connection.models import DiagnosticEvent
from rfatlas.connection.stats import dropout_incidents, session_stats


def _event(event_id: str, kind: str, utc: str, **kwargs) -> DiagnosticEvent:
    return DiagnosticEvent(
        event_id=event_id,
        kind=kind,
        utc=utc,
        monotonic_s=kwargs.pop("monotonic_s", 0.0),
        summary=kwargs.pop("summary", kind),
        evidence=kwargs.pop("evidence", {}),
        duration_s=kwargs.pop("duration_s", None),
        recovered_utc=kwargs.pop("recovered_utc", None),
    )


class Bug035DropoutIncidentTests(unittest.TestCase):
    def test_one_disconnect_consolidates_overlapping_dropout_notifications(self):
        events = [
            _event("p1", "probe_failure", "2026-12-28T12:17:38.914819+00:00", evidence={"probe": "gateway"}),
            _event("p2", "probe_failure", "2026-12-28T12:17:38.914819+00:00", evidence={"probe": "internet"}),
            _event(
                "win-11004",
                "association_loss",
                "2026-12-28T12:17:38.7400160Z",
                evidence={"os_event_id": 11004},
            ),
            _event(
                "win-8003",
                "association_loss",
                "2026-12-28T12:17:38.8243270Z",
                evidence={"os_event_id": 8003},
            ),
            _event("assoc", "association_loss", "2026-12-28T12:17:39.858336+00:00"),
            _event("gw", "gateway_failure", "2026-12-28T12:17:40.863554+00:00"),
            _event("inet", "internet_failure", "2026-12-28T12:17:40.863554+00:00"),
            _event("p3", "probe_failure", "2026-12-28T12:17:47.773106+00:00", evidence={"probe": "dns"}),
            _event("dns", "dns_failure", "2026-12-28T12:17:49.842889+00:00"),
            _event(
                "rec-assoc",
                "connection_recovery",
                "2026-12-28T12:17:58.855054+00:00",
                evidence={"recovered_from": "association_loss", "duration_s": 18.999927793003735},
                duration_s=18.999927793003735,
            ),
            _event(
                "rec-gw",
                "connection_recovery",
                "2026-12-28T12:17:58.855054+00:00",
                evidence={"recovered_from": "gateway_failure", "duration_s": 17.99992417699832},
                duration_s=17.99992417699832,
            ),
            _event(
                "rec-inet",
                "connection_recovery",
                "2026-12-28T12:17:58.855054+00:00",
                evidence={"recovered_from": "internet_failure", "duration_s": 17.99992417699832},
                duration_s=17.99992417699832,
            ),
            _event(
                "rec-dns",
                "connection_recovery",
                "2026-12-28T12:17:58.855054+00:00",
                evidence={"recovered_from": "dns_failure", "duration_s": 8.999897246001638},
                duration_s=8.999897246001638,
            ),
            _event(
                "win-11010",
                "association_loss",
                "2026-12-28T12:17:57.6017118Z",
                evidence={"os_event_id": 11010},
            ),
            _event("assoc-2", "association_loss", "2026-12-28T12:18:30.000000+00:00"),
            _event(
                "rec-assoc-2",
                "connection_recovery",
                "2026-12-28T12:18:34.000000+00:00",
                evidence={"recovered_from": "association_loss", "duration_s": 4.0},
                duration_s=4.0,
            ),
        ]
        dropout_events = [event for event in events if event.kind in {"association_loss", "gateway_failure", "internet_failure", "dns_failure"}]
        self.assertEqual(len(dropout_events), 8)
        active = [event for event in events if event.kind != "connection_recovery" and event.event_id not in {"assoc-2", "rec-assoc-2", "win-11010"}]
        active_incidents = dropout_incidents(active)
        self.assertEqual(len(active_incidents), 1)
        self.assertEqual(
            set(active_incidents[0]["event_ids"]),
            {"win-11004", "win-8003", "assoc", "gw", "inet", "dns"},
        )
        recovered = [event for event in events if event.event_id not in {"assoc-2", "rec-assoc-2"}]
        recovered_incidents = dropout_incidents(recovered)
        self.assertEqual(len(recovered_incidents), 1)
        self.assertAlmostEqual(recovered_incidents[0]["duration_s"], 18.996718, places=3)
        incidents = dropout_incidents(events)
        self.assertEqual(len(incidents), 2)
        self.assertEqual(len(incidents[0]["event_ids"]), 7)
        self.assertAlmostEqual(incidents[0]["duration_s"], 18.996718, places=3)
        self.assertAlmostEqual(incidents[1]["duration_s"], 4.0, places=3)
        stats = session_stats({"started_at": events[0].utc, "ended_at": events[-1].utc, "config": {}}, [], events, [])
        self.assertEqual(stats["dropout_count"], 2)
        self.assertAlmostEqual(stats["downtime_s"], 22.996718, places=3)
        self.assertEqual(stats["event_count"], len(events))
