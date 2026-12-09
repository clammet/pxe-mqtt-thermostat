"""Versioned line protocol for the USB-connected valve controller."""

from dataclasses import dataclass
import logging

import serial

from .control import MAX_SPEED, MAX_TRAVEL, number

LOG = logging.getLogger(__name__)
FRAME_LIMIT = 120
READY = {"watchdog", "ready", "moving"}
STATUS = READY | {
    "uncalibrated", "commission", "rotor_fault", "valve_encoder", "range_fault",
    "direction_fault", "stalled", "driver_fault",
}


@dataclass(frozen=True)
class Telemetry:
    temperature: float | None
    humidity: float | None
    position: float | None
    travel: float | None
    status: str


def parse_telemetry(frame):
    fields = frame.decode("ascii").split()
    if len(fields) != 7 or fields[:2] != ["V1", "STATE"] or fields[6] not in STATUS:
        raise ValueError("Unexpected firmware frame")

    def measurement(index, low, high):
        value = fields[index]
        return None if value == "-" else number(value, low, high)

    return Telemetry(
        measurement(2, -45, 130),
        measurement(3, 0, 100),
        measurement(4, -3, MAX_TRAVEL + 3),
        measurement(5, 1, MAX_TRAVEL),
        fields[6],
    )


class ValveLink:
    def __init__(self, device):
        self.device = device
        self.port = None
        self.retry_at = 0.0
        self.buffer = bytearray()
        self.discard = False

    def close(self):
        if self.port is not None:
            self.port.close()
        self.port = None
        self.buffer.clear()
        self.discard = False

    def poll(self, now):
        """Yield complete telemetry frames and reconnect after USB loss."""
        if self.port is None:
            if now < self.retry_at:
                return
            self.retry_at = now + 3
            try:
                self.port = serial.Serial(str(self.device), 115200, timeout=0, write_timeout=0.1, exclusive=True)
                LOG.info("Connected to valve controller at %s", self.device)
            except OSError as exc:
                LOG.debug("Valve controller unavailable: %s", exc)
                return
        try:
            incoming = self.port.read(1024)
        except OSError as exc:
            LOG.warning("Valve controller read failed: %s", exc)
            self.close()
            return
        for byte in incoming:
            if byte == 10:
                if self.buffer and not self.discard:
                    try:
                        yield parse_telemetry(self.buffer)
                    except ValueError:
                        LOG.debug("Ignored non-telemetry USB frame")
                self.buffer.clear()
                self.discard = False
            elif not self.discard:
                if len(self.buffer) < FRAME_LIMIT:
                    self.buffer.append(byte)
                else:
                    self.discard = True

    def target(self, position, speed, travel):
        if self.port is None:
            return
        position = number(position, 0, travel)
        speed = number(speed, 1, MAX_SPEED)
        try:
            self.port.write(f"V1 TARGET {position:.2f} {speed:.2f}\n".encode("ascii"))
        except OSError as exc:
            LOG.warning("Valve controller write failed: %s", exc)
            self.close()
