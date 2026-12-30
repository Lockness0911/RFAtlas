"""Backend factory for connection diagnostics."""

from __future__ import annotations

from rfatlas.connection.backend import ConnectionBackend
from rfatlas.connection.linux import LinuxConnectionBackend
from rfatlas.connection.mock import MockConnectionBackend
from rfatlas.connection.platform import preferred_platform
from rfatlas.connection.windows import WindowsConnectionBackend


def create_backend(platform: str | None = None) -> ConnectionBackend:
    name = (platform or preferred_platform()).lower()
    if name == "mock":
        return MockConnectionBackend()
    if name == "windows":
        return WindowsConnectionBackend()
    return LinuxConnectionBackend()
