"""Read the Pi's SHT4x through the Linux hwmon driver."""

import logging
import os
from pathlib import Path
import time

from .control import number

LOG = logging.getLogger(__name__)
SHT4X_HWMON = Path(os.sep, "sys", "bus", "i2c", "devices", "1-0044", "hwmon")
POLL_INTERVAL = 1.0
MAX_SAMPLE_AGE = 2.5


class RoomSensor:
    def __init__(self, hwmon=SHT4X_HWMON):
        self.hwmon = hwmon
        self._sample = None

    def _read(self):
        for device in self.hwmon.glob("hwmon*"):
            if (device / "name").read_text().strip() == "sht4x":
                temperature = number(int((device / "temp1_input").read_text()) / 1000, -45, 130)
                humidity = number(int((device / "humidity1_input").read_text()) / 1000, -6, 119)
                return temperature, min(100.0, max(0.0, humidity))
        raise FileNotFoundError(f"SHT4x hwmon device is missing under {self.hwmon}")

    def monitor(self, stop):
        unavailable = False
        while not stop.is_set():
            try:
                temperature, humidity = self._read()
                self._sample = (time.monotonic(), temperature, humidity)
            except (OSError, ValueError) as exc:
                self._sample = None
                if not unavailable:
                    LOG.warning("Room sensor unavailable: %s", exc)
                unavailable = True
            else:
                unavailable = False
            stop.wait(POLL_INTERVAL)

    def readings(self, now):
        sample = self._sample
        if sample is None:
            return None, None
        read_at, temperature, humidity = sample
        if now - read_at >= MAX_SAMPLE_AGE:
            return None, None
        return temperature, humidity
