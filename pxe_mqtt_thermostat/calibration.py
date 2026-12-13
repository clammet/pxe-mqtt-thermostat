"""Hold valve motion while the user confirms and runs motor alignment."""

from dataclasses import replace
import secrets

CALIBRATION_BUTTONS = {
    "calibrate": "Calibrate motor",
    "confirm_calibration": "Confirm belt disconnected",
}
ACTIVE_MOTION = {"ready", "moving"}


class CalibrationSession:
    def __init__(self):
        self.phase = "idle"
        self.message = None
        self.connection = None
        self.deadline = 0.0
        self.request_id = 0

    @property
    def active(self):
        return self.phase != "idle"

    def disarm(self, settings, sample):
        if self.active:
            raise ValueError("Motor calibration is already pending")
        if settings.mode != "off" or sample is None:
            raise ValueError("Switch to Off and connect the valve controller before calibrating")
        return replace(settings, valve_armed=False)

    def request(self, now, link):
        if not link.stop_motion():
            self._finish("Could not stop the motor over USB")
            return
        self.connection = link.port
        self.phase = "stopping"
        self.deadline = now + 120
        self.message = "Stopping the motor"

    def confirm(self, now, link, sample, settings):
        if (self.phase != "confirm" or link.port is not self.connection or now >= self.deadline or
                sample is None or sample.status in ACTIVE_MOTION):
            raise ValueError("Request calibration and wait for the belt-disconnect prompt")
        request_id = secrets.randbelow(2**31 - 1) + 1
        if not link.calibrate(request_id, settings.supply_voltage, settings.motor_voltage_limit):
            self._finish("Could not start motor calibration over USB")
            return
        self.request_id = request_id
        self.phase = "running"
        self.deadline = now + 15
        self.message = "Aligning the motor"

    def poll(self, now, port, sample):
        if not self.active:
            return False
        if port is not self.connection:
            self._finish("USB connection lost during motor calibration")
        elif now >= self.deadline:
            if self.phase == "running":
                self._finish("Motor calibration result was not received")
            else:
                self._finish("Belt confirmation expired")
        elif self.phase == "stopping" and sample is not None and sample.status not in ACTIVE_MOTION:
            self.phase = "confirm"
            self.message = "Disconnect the belt, then press Confirm belt disconnected"
        elif self.phase == "running" and sample is not None and sample.calibration_id == self.request_id:
            if sample.calibration_result == "saved":
                self._finish("Motor alignment saved. Reconnect the belt before enabling heat")
            else:
                self._finish(f"Motor calibration failed ({sample.status})")
        else:
            return False
        return True

    def _finish(self, message):
        self.phase = "idle"
        self.connection = None
        self.message = message
