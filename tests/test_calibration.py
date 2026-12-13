from dataclasses import replace
import unittest
from unittest.mock import Mock

from pxe_mqtt_thermostat.calibration import CalibrationSession
from pxe_mqtt_thermostat.control import Settings
from pxe_mqtt_thermostat.serial_link import Telemetry


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.session = CalibrationSession()
        self.link = Mock(port=object())
        self.link.stop_motion.return_value = True
        self.link.calibrate.return_value = True
        self.settings = Settings(encoder_min=100, encoder_max=350, opening_direction="increasing",
                                 motor_direction="increasing", valve_armed=True, motor_voltage_limit=1.5)
        self.stopped = Telemetry(100, "watchdog", "1.0.0", 30, 1)

    def test_confirmation_requires_a_fresh_stop_and_the_matching_result(self):
        disarmed = self.session.disarm(self.settings, self.stopped)
        self.assertFalse(disarmed.valve_armed)
        self.session.request(10, self.link)
        self.link.stop_motion.assert_called_once()
        with self.assertRaises(ValueError):
            self.session.confirm(10, self.link, self.stopped, disarmed)
        self.assertFalse(self.session.poll(10.5, self.link.port, replace(self.stopped, status="moving")))
        self.link.calibrate.assert_not_called()

        self.assertTrue(self.session.poll(11, self.link.port, self.stopped))
        self.session.confirm(12, self.link, self.stopped, disarmed)
        request = self.session.request_id
        self.link.calibrate.assert_called_once_with(request, 12, 1.5)
        with self.assertRaises(ValueError):
            self.session.confirm(13, self.link, self.stopped, disarmed)
        self.assertFalse(self.session.poll(14, self.link.port, self.stopped))
        completed = replace(self.stopped, calibration_id=request, calibration_result="saved")
        self.assertTrue(self.session.poll(17, self.link.port, completed))
        self.assertFalse(self.session.active)

    def test_heating_and_stale_confirmations_cannot_start_alignment(self):
        with self.assertRaises(ValueError):
            self.session.disarm(replace(self.settings, mode="heat"), self.stopped)
        disarmed = self.session.disarm(self.settings, self.stopped)
        self.session.request(10, self.link)
        self.session.poll(11, self.link.port, self.stopped)
        with self.assertRaises(ValueError):
            self.session.confirm(130, self.link, self.stopped, disarmed)
        self.link.port = object()
        self.assertTrue(self.session.poll(131, self.link.port, self.stopped))
        with self.assertRaises(ValueError):
            self.session.confirm(132, self.link, self.stopped, disarmed)
        self.link.calibrate.assert_not_called()
