"""Common connection diagnostic backend interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from rfatlas.connection.models import AdapterInfo, ConnectionSample, DiagnosticEvent, ProbeResult


class ConnectionBackend(ABC):
    platform: str = "unknown"

    @abstractmethod
    def list_adapters(self) -> list[AdapterInfo]:
        raise NotImplementedError

    @abstractmethod
    def sample(self, adapter_id: str | None) -> ConnectionSample:
        raise NotImplementedError

    @abstractmethod
    def probe_gateway(self, gateway: str | None, timeout_s: float) -> ProbeResult:
        raise NotImplementedError

    @abstractmethod
    def probe_internet(self, target: str, timeout_s: float) -> ProbeResult:
        raise NotImplementedError

    @abstractmethod
    def probe_dns(self, name: str, timeout_s: float) -> ProbeResult:
        raise NotImplementedError

    def recent_os_events(self) -> list[DiagnosticEvent]:
        return []

    def prime_os_events(self) -> None:
        self.recent_os_events()

    def warmup(self) -> None:
        return None

    def close(self) -> None:
        return None
