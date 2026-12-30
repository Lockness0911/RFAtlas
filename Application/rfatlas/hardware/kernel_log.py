"""Live kernel diagnostic log collection."""

import subprocess
import threading
import time

from rfatlas.hardware.privilege import privileged_argv
from rfatlas.hardware.transport import HardwareError


class KernelLog:

    def __init__(self):
        self.lines = []
        self.process = None
        self.thread = None

    def _reader(self):
        for line in self.process.stdout:
            self.lines.append(line.rstrip())

    def __enter__(self):
        self.lines = []

        self.process = subprocess.Popen(
            privileged_argv("dmesg", "-W"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        self.thread = threading.Thread(
            target=self._reader,
            daemon=True
        )

        self.thread.start()
        time.sleep(0.5)

        if self.process.poll() is not None:
            raise HardwareError(
                "Kernel log reader failed to start"
            )

        return self

    def __exit__(self, exc_type, exc, tb):
        time.sleep(0.3)

        if self.process.poll() is None:
            self.process.terminate()

        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

        self.thread.join(timeout=2)

    def text(self):
        return "\n".join(self.lines)
