"""Typed hardware failures for acquisition and channel control."""


class HardwareError(RuntimeError):
    """Base class for adapter failures."""


class ChannelSwitchError(HardwareError):
    """Native proc channel change failed before RF acquisition."""

    def __init__(
        self,
        message: str,
        *,
        stderr: str = "",
        exit_code: int | None = None,
        command: str = "",
        requested=None,
        verified=None,
    ):
        super().__init__(message)
        self.stderr = stderr.strip()
        self.exit_code = exit_code
        self.command = command
        self.requested = requested
        self.verified = verified

    def detail(self) -> str:
        parts = [str(self)]
        if self.command:
            parts.append(f"Command: {self.command}")
        if self.exit_code is not None:
            parts.append(f"Exit status: {self.exit_code}")
        if self.stderr:
            parts.append(f"stderr: {self.stderr}")
        return "\n".join(parts)


class AcquisitionError(HardwareError):
    """Diagnostic capture failed after channel preparation."""

    def __init__(
        self,
        message: str,
        *,
        cause: Exception | None = None,
        recovery_attempted: bool = False,
        recovery_succeeded: bool | None = None,
        recovery_detail: str = "",
    ):
        super().__init__(message)
        self.cause = cause
        self.recovery_attempted = recovery_attempted
        self.recovery_succeeded = recovery_succeeded
        self.recovery_detail = recovery_detail.strip()

    def user_message(self) -> str:
        lines = [f"[acquisition] {self.args[0]}"]
        if not self.recovery_attempted:
            return lines[0]
        if self.recovery_succeeded:
            lines.append(
                f"[recovery] OK — {self.recovery_detail}. "
                "You may try another scope profile or logic analyser."
            )
        else:
            lines.append(
                f"[recovery] FAILED — {self.recovery_detail}. "
                "Use Maintenance: recover adapter."
            )
        return "\n".join(lines)


class RecoveryError(HardwareError):
    """Driver reload / baseline restore failed."""