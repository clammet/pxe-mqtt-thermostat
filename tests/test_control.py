from dataclasses import replace
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zoneinfo import ZoneInfo

from pxe_mqtt_thermostat.__main__ import valve_request
from pxe_mqtt_thermostat.control import Settings, TemperaturePID, load_settings, save_settings
from pxe_mqtt_thermostat.serial_link import Telemetry, parse_telemetry


TZ = ZoneInfo("Australia/Melbourne")


def clock(hour, minute=0, *, day=6, month=12, fold=0):
    return datetime(2026, month, day, hour, minute, tzinfo=TZ, fold=fold)


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.settings = (
            Settings(mode="auto")
            .command("schedule_4", "06:00 24.0", clock(0))
            .command("schedule_1", "22:00 16.0", clock(0))
        )

    def test_day_and_midnight_segments_interpolate(self):
        self.assertEqual(self.settings.setpoint(clock(14)), 20)
        self.assertEqual(self.settings.setpoint(clock(2)), 20)
        self.assertEqual(self.settings.setpoint(clock(6)), 24)

    def test_override_expires_on_checkpoint_and_survives_restart(self):
        overridden = self.settings.command("setpoint", "21", clock(23))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            save_settings(path, overridden)
            overridden = load_settings(path)
        self.assertEqual(overridden.setpoint(clock(5, 59, day=7)), 21)
        self.assertEqual(overridden.setpoint(clock(6, day=7)), 24)
        self.assertEqual(overridden.command("mode", "heat", clock(23)).setpoint(clock(23)), 20)

    def test_repeated_local_hour_runs_one_checkpoint(self):
        now = clock(2, 15, day=5, month=4)
        settings = Settings(mode="auto").command("schedule_1", "02:30 23", now)
        overridden = settings.command("setpoint", "19", now)
        self.assertEqual(overridden.setpoint(now), 19)
        self.assertEqual(overridden.setpoint(clock(2, 15, day=5, month=4, fold=1)), 23)

    def test_gap_checkpoint_shifts_forward_with_clock(self):
        now = clock(1, 45, day=4, month=10)
        settings = Settings(mode="auto").command("schedule_1", "02:30 23", now)
        overridden = settings.command("setpoint", "19", now)
        self.assertEqual(overridden.setpoint(clock(3, 29, day=4, month=10)), 19)
        self.assertEqual(overridden.setpoint(clock(3, 30, day=4, month=10)), 23)

    def test_duplicate_times_and_inverted_angle_limits_are_rejected(self):
        with self.assertRaises(ValueError):
            self.settings.command("schedule_2", "06:00 22", clock(7))
        with self.assertRaises(ValueError):
            self.settings.command("valve_min", "91", clock(7))


class ControllerTests(unittest.TestCase):
    def test_integral_releases_after_saturation(self):
        settings = Settings(kp=0.1, ki=0.5)
        pid = TemperaturePID()
        pid.step(settings, 20, 10, 0)
        self.assertEqual(pid.step(settings, 20, 10, 30), 1)
        self.assertLess(pid.step(settings, 20, 18, 30.1), 0.5)

    def test_derivative_does_not_kick_when_setpoint_changes(self):
        settings = Settings(kp=0.1, ki=0, kd=100)
        pid = TemperaturePID()
        pid.step(settings, 20, 20, 0)
        self.assertAlmostEqual(pid.step(settings, 24, 20, 1), 0.4)

    def test_hardware_ceiling_and_close_behavior(self):
        settings = Settings(mode="heat", kp=1, valve_min=15, valve_max=90)
        pid = TemperaturePID()
        sample = Telemetry(16, 48, 15, 60, "ready")
        self.assertEqual(valve_request(settings, pid, sample, 20, 1)[0], 60)
        self.assertEqual(valve_request(settings, pid, sample, 15, 2)[0], 15)
        self.assertEqual(valve_request(replace(settings, mode="off"), pid, sample, 20, 3)[0], 0)
        self.assertEqual(valve_request(settings, pid, replace(sample, temperature=None), 20, 4)[0], 0)
        self.assertIsNone(valve_request(settings, pid, replace(sample, status="stalled"), 20, 5)[0])
        self.assertIsNone(valve_request(settings, pid, None, 20, 7)[0])

    def test_serial_reports_are_validated_before_use(self):
        self.assertEqual(parse_telemetry(b"V1 STATE 21.5 52.1 15.5 90 moving"),
                         Telemetry(21.5, 52.1, 15.5, 90, "moving"))
        self.assertEqual(parse_telemetry(b"V1 STATE - - - - uncalibrated"),
                         Telemetry(None, None, None, None, "uncalibrated"))
        with self.assertRaises(ValueError):
            parse_telemetry(b"V1 STATE nan 35 15.5 90 ready")
        with self.assertRaises(ValueError):
            parse_telemetry(b"V2 STATE 21.5 52.1 15.5 90 moving")


if __name__ == "__main__":
    unittest.main()
