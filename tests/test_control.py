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
VALVE = {
    "encoder_min": 120, "encoder_max": 220, "opening_direction": "increasing", "motor_direction": "increasing",
}


def clock(hour, minute=0, *, day=6, month=12, fold=0):
    return datetime(2026, month, day, hour, minute, tzinfo=TZ, fold=fold)


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.settings = (
            Settings(mode="auto", valve_armed=True, **VALVE)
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

    def test_duplicate_times_are_rejected(self):
        with self.assertRaises(ValueError):
            self.settings.command("schedule_2", "06:00 22", clock(7))

    def test_encoder_edits_disarm_until_a_complete_range_is_enabled(self):
        with self.assertRaises(ValueError):
            self.settings.command("encoder_min", "200", clock(7))
        settings = self.settings.command("mode", "off", clock(7))
        edited = settings.command("encoder_min", "1000.0", clock(7))
        self.assertEqual(edited.encoder_min, 1000)
        self.assertFalse(edited.valve_armed)
        with self.assertRaises(ValueError):
            edited.command("encoder_min", "12.5", clock(7))
        with self.assertRaises(ValueError):
            edited.command("encoder_max", "980", clock(7)).command("mode", "heat", clock(7))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            save_settings(path, edited)
            restored = load_settings(path)
        self.assertEqual(restored, edited)
        self.assertTrue(restored.command("mode", "heat", clock(7)).valve_armed)

    def test_motor_voltage_changes_disarm_and_keep_the_limit_within_the_supply(self):
        with self.assertRaises(ValueError):
            self.settings.command("motor_voltage_limit", "3", clock(7))
        settings = self.settings.command("mode", "off", clock(7))
        self.assertEqual((settings.supply_voltage, settings.motor_voltage_limit), (12, 2))
        with self.assertRaises(ValueError):
            settings.command("motor_voltage_limit", "12.1", clock(7))
        edited = settings.command("motor_voltage_limit", "12", clock(7))
        self.assertEqual(edited.motor_voltage_limit, 12)
        self.assertFalse(edited.valve_armed)
        with self.assertRaises(ValueError):
            edited.command("supply_voltage", "9", clock(7))
        self.assertEqual(self.settings.command("motor_speed", "8", clock(7)).motor_speed, 8)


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

    def test_targets_use_raw_counts_and_close_to_the_selected_endpoint(self):
        settings = Settings(mode="heat", kp=1, valve_armed=True, **VALVE)
        pid = TemperaturePID()
        sample = Telemetry(150, "ready", "1.0.0")
        self.assertEqual(valve_request(settings, pid, sample, 16, 20, 1)[0], 220)
        self.assertEqual(valve_request(settings, pid, sample, 21, 20, 2)[0], 120)
        reversed_valve = replace(settings, opening_direction="decreasing", mode="off")
        self.assertEqual(valve_request(reversed_valve, pid, sample, 16, 20, 3)[0], 220)
        self.assertEqual(valve_request(settings, pid, sample, None, 20, 4), (120, "temperature_unavailable"))
        self.assertIsNone(valve_request(settings, pid, replace(sample, status="stalled"), 16, 20, 5)[0])
        self.assertIsNone(valve_request(settings, pid, None, 16, 20, 7)[0])
        self.assertEqual(valve_request(replace(settings, valve_armed=False), pid, sample, 16, 20, 9),
                         (None, "valve_setup_required"))

    def test_pid_target_follows_configured_arc_through_zero(self):
        settings = Settings(mode="heat", valve_armed=True, kp=0.5, encoder_min=1000, encoder_max=76,
                            opening_direction="increasing", motor_direction="increasing")
        sample = Telemetry(1020, "ready", "1.0.0")
        self.assertEqual(valve_request(settings, TemperaturePID(), sample, 19, 20, 1)[0], 26)
        self.assertTrue(settings.valve_range.is_open(2))
        self.assertFalse(settings.valve_range.is_open(999))
        reversed_valve = replace(settings, opening_direction="decreasing")
        self.assertEqual(valve_request(reversed_valve, TemperaturePID(), sample, 17, 20, 1)[0], 1000)
        self.assertTrue(reversed_valve.valve_range.is_open(1023))

    def test_serial_reports_are_validated_before_use(self):
        self.assertEqual(parse_telemetry(b"V1 STATE 1023 moving 1.0.0 4095 -1 0 none"),
                         Telemetry(1023, "moving", "1.0.0", 4095, -1))
        self.assertEqual(parse_telemetry(b"V1 STATE - uncalibrated 1.0.0 -1 0 0 none"),
                         Telemetry(None, "uncalibrated", "1.0.0"))
        self.assertEqual(parse_telemetry(b"V1 STATE 100 watchdog 1.0.0 2300 1 12 saved"),
                         Telemetry(100, "watchdog", "1.0.0", 2300, 1, 12, "saved"))
        for invalid in (b"V1 STATE 1024 moving 1.0.0 12 1 0 none", b"V1 STATE 15.5 ready 1.0.0 12 1 0 none",
                        b"V1 STATE - ready 1.0.0 12 1 0 none", b"V1 STATE 0 watchdog bad-version 12 1 0 none",
                        b"V1 STATE 0 watchdog 1.0.0 4096 1 0 none", b"V1 STATE 0 watchdog 1.0.0 12 1 0 saved"):
            with self.subTest(frame=invalid), self.assertRaises(ValueError):
                parse_telemetry(invalid)


if __name__ == "__main__":
    unittest.main()
