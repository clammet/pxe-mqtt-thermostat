"""Versioned line protocol for the USB-connected valve controller."""

from dataclasses import dataclass
import logging
from threading import Event
import time

import serial

from .control import ENCODER_COUNTS, MAX_MOTOR_RPM, encoder_position, motor_power, number
from .firmware import version_number

LOG = logging.getLogger(__name__)
FRAME_LIMIT = 120
REBOOT_WAIT = 15
READY = {"watchdog", "ready", "moving"}
STATUS = READY | {
    "uncalibrated", "rotor_fault", "valve_encoder", "range_fault",
    "direction_fault", "stalled", "driver_fault", "calibration_fault",
}


@dataclass(frozen=True)
class Telemetry:
    position: int | None
    status: str
    firmware_version: str
    rotor_position: int | None = None
    rotor_direction: int | None = None
    calibration_id: int = 0
    calibration_result: str = "none"


def parse_telemetry(frame):
    fields = frame.decode("ascii").split()
    if len(fields) != 9 or fields[:2] != ["V1", "STATE"] or fields[3] not in STATUS:
        raise ValueError("Unexpected firmware frame")
    _, _, count, status, version, rotor_count, direction, request, result = fields
    position = None if count == "-" else encoder_position(count)
    rotor_count, direction, request = int(rotor_count), int(direction), int(request)
    if not (-1 <= rotor_count < 4096 and direction in (-1, 0, 1) and 0 <= request < 2**31 and
            result in ("none", "saved", "failed") and (request == 0) == (result == "none")):
        raise ValueError("Invalid motor alignment data")
    if status in READY and (position is None or rotor_count < 0 or direction == 0):
        raise ValueError("Missing encoder or alignment data")
    version_number(version)
    return Telemetry(position, status, version, rotor_count if rotor_count >= 0 else None, direction or None,
                     request, result)


class ValveLink:
    def __init__(self, device, firmware=None, stop=None):
        self.device = device
        self.firmware = firmware
        self.stop = Event() if stop is None else stop
        self.port = None
        self.retry_at = 0.0
        self.buffer = bytearray()
        self.discard = False
        self.awaiting_telemetry = True
        self.update_attempted = False
        self.verify_until = None

    def close(self):
        if self.port is not None:
            self.port.close()
        self.port = None
        self.buffer.clear()
        self.discard = False
        self.awaiting_telemetry = True

    def poll(self, now):
        """Yield complete telemetry frames and reconnect after USB loss."""
        if self.verify_until is not None and now >= self.verify_until:
            LOG.warning("No ESP32 firmware version received after the update")
            self.verify_until = None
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
        samples = []
        try:
            for frame in self._frames():
                try:
                    samples.append(parse_telemetry(frame))
                except ValueError:
                    LOG.debug("Ignored non-telemetry USB frame")
        except OSError as exc:
            LOG.warning("Valve controller read failed: %s", exc)
            self.close()
            return
        if samples and self.awaiting_telemetry:
            self.awaiting_telemetry = False
            if self.firmware is not None and self._check_firmware(samples[-1]):
                return
        yield from samples

    def _check_firmware(self, sample):
        version = sample.firmware_version
        LOG.info("Valve controller firmware %s", version)
        if self.verify_until is not None:
            if version == self.firmware.version:
                LOG.info("ESP32 firmware update to %s confirmed", version)
            else:
                LOG.warning("ESP32 is running %s after attempting to update to %s", version, self.firmware.version)
            self.verify_until = None
        if (self.update_attempted or sample.status not in READY or
                version_number(version) >= version_number(self.firmware.version)):
            return False
        self.update_attempted = True
        LOG.info("Updating ESP32 firmware from %s to %s", version, self.firmware.version)
        try:
            self.firmware.install(self.port, self._frames, self.stop)
        except OSError as exc:
            LOG.warning("ESP32 firmware upload interrupted: %s", exc)
        finally:
            self.verify_until = time.monotonic() + REBOOT_WAIT
            self.close()
        return True

    def _frames(self):
        incoming = self.port.read(1024)
        for byte in incoming:
            if byte == 10:
                frame = bytes(self.buffer) if self.buffer and not self.discard else None
                self.buffer.clear()
                self.discard = False
                if frame is not None:
                    yield frame
            elif not self.discard:
                if len(self.buffer) < FRAME_LIMIT:
                    self.buffer.append(byte)
                else:
                    self.discard = True

    def target(self, position, speed, geometry, supply, limit):
        position = encoder_position(position)
        speed = number(speed, 1, MAX_MOTOR_RPM)
        supply, limit = motor_power(supply, limit)
        offset = (position - geometry.encoder_min) % ENCODER_COUNTS
        if offset > geometry.travel:
            raise ValueError("Target is outside the configured encoder range")
        self._write(
            f"V1 TARGET {position} {speed:.2f} {geometry.encoder_min} {geometry.encoder_max} "
            f"{geometry.motor_sign} {supply:.2f} {limit:.2f}\n"
        )

    def calibrate(self, request, supply, limit):
        supply, limit = motor_power(supply, limit)
        return self._write(f"V1 CALIBRATE {request} {supply:.2f} {limit:.2f}\n")

    def stop_motion(self):
        return self._write("V1 STOP\n")

    def _write(self, frame):
        if self.port is None or self.awaiting_telemetry:
            return False
        try:
            data = frame.encode("ascii")
            if self.port.write(data) != len(data):
                raise OSError("Incomplete USB command")
            return True
        except OSError as exc:
            LOG.warning("Valve controller write failed: %s", exc)
            self.close()
            return False
