from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from pxe_mqtt_thermostat.room_sensor import RoomSensor


class RoomSensorTests(unittest.TestCase):
    def test_hwmon_values_expire_and_recover_after_failed_reads(self):
        with TemporaryDirectory() as directory:
            hwmon = Path(directory)
            sensor = RoomSensor(hwmon)
            device = hwmon / "hwmon3"
            device.mkdir()
            (device / "name").write_text("sht4x\n")
            (device / "temp1_input").write_text("21500\n")
            humidity = device / "humidity1_input"
            humidity.write_text("48750\n")

            def poll(now):
                stop = Mock(spec=Event)
                stop.is_set.side_effect = [False, True]
                with patch("pxe_mqtt_thermostat.room_sensor.time.monotonic", return_value=now):
                    sensor.monitor(stop)

            poll(10)
            self.assertEqual(sensor.readings(11), (21.5, 48.75))
            self.assertEqual(sensor.readings(13), (None, None))

            poll(14)
            humidity.unlink()
            with self.assertLogs("pxe_mqtt_thermostat.room_sensor"):
                poll(15)
            self.assertEqual(sensor.readings(15), (None, None))

            humidity.write_text("104000\n")
            poll(16)
            self.assertEqual(sensor.readings(16), (21.5, 100.0))
