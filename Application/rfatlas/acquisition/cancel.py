"""Cooperative cancellation for long-running acquisitions."""

from __future__ import annotations

import threading

_cancel = threading.Event()


def clear_cancel() -> None:
    _cancel.clear()


def request_cancel() -> None:
    _cancel.set()


def cancelled() -> bool:
    return _cancel.is_set()