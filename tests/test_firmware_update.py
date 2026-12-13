import time
import unittest
from unittest.mock import patch

from pxe_mqtt_thermostat.control import ValveRange
from pxe_mqtt_thermostat.firmware import FirmwareImage
from pxe_mqtt_thermostat.serial_link import Telemetry, ValveLink

RANGE = ValveRange(1000, 76, "increasing", "decreasing")


class UsbPort:
    def __init__(self, incoming, reject_data=False):
        self.incoming = incoming
        self.reject_data = reject_data
        self.writes = []
        self.closed = False

    def read(self, size):
        data, self.incoming = self.incoming[:size], self.incoming[size:]
        return data

    def write(self, frame):
        self.writes.append(frame)
        if frame.startswith(b"V1 OTA "):
            if self.reject_data and frame.startswith(b"V1 OTA DATA "):
                self.incoming += b"V1 OTA ERROR\n"
            else:
                self.incoming += b"V1 OTA OK\n"
        return len(frame)

    def close(self):
        self.closed = True


class FirmwareUpdateTests(unittest.TestCase):
    def test_newer_image_uploads_each_chunk_and_reconnects_to_new_firmware(self):
        data = b"\xab" * 512 + b"\xcd\xef"
        link = ValveLink("test-device", FirmwareImage("1.10.0", data))
        previous = UsbPort(b"")
        updated = UsbPort(b"V1 STATE 0 watchdog 1.10.0 12 1 0 none\n")
        now = time.monotonic()

        with patch("pxe_mqtt_thermostat.serial_link.serial.Serial", side_effect=[previous, updated]):
            self.assertEqual(list(link.poll(now)), [])
            previous.incoming += b"V1 STATE 0 watchdog 1.9."
            self.assertEqual(list(link.poll(now + 4)), [])
            link.target(0, 1, RANGE, 12, 2)
            self.assertEqual(previous.writes, [])
            previous.incoming += b"0 12 1 0 none\n"
            self.assertEqual(list(link.poll(now + 4.05)), [])
            self.assertTrue(previous.closed)
            self.assertEqual(list(link.poll(now + 4.1)), [Telemetry(0, "watchdog", "1.10.0", 12, 1)])

        self.assertEqual(previous.writes, [
            b"V1 OTA BEGIN 514 1.10.0\n",
            b"V1 OTA DATA " + b"ab" * 512 + b"\n",
            b"V1 OTA DATA cdef\n",
            b"V1 OTA END\n",
        ])
        self.assertEqual(updated.writes, [])
        self.assertIsNone(link.verify_until)

    def test_older_package_equal_version_and_unhealthy_controller_skip_upload(self):
        for frame in [
            b"V1 STATE 0 watchdog 1.10.0 12 1 0 none\n",
            b"V1 STATE 0 watchdog 1.11.0 12 1 0 none\n",
            b"V1 STATE - uncalibrated 1.9.0 -1 0 0 none\n",
        ]:
            with self.subTest(frame=frame):
                port = UsbPort(frame)
                link = ValveLink("test-device", FirmwareImage("1.10.0", b"image"))
                with patch("pxe_mqtt_thermostat.serial_link.serial.Serial", return_value=port):
                    self.assertEqual(len(list(link.poll(time.monotonic()))), 1)
                self.assertEqual(port.writes, [])

    def test_target_commands_require_valid_telemetry_and_stay_in_range(self):
        port = UsbPort(b"")
        link = ValveLink("test-device")
        now = time.monotonic()
        with patch("pxe_mqtt_thermostat.serial_link.serial.Serial", return_value=port):
            self.assertEqual(list(link.poll(now)), [])
            link.target(0, 1, RANGE, 12, 2)
            self.assertEqual(port.writes, [])
            port.incoming += b"V1 STATE 0 watchdog 1.0.0 12 1 0 none\n"
            self.assertEqual(list(link.poll(now + 0.5)), [Telemetry(0, "watchdog", "1.0.0", 12, 1)])
        link.target(0, 1, RANGE, 12, 2)
        with self.assertRaises(ValueError):
            link.target(600, 1, RANGE, 12, 2)
        link.stop_motion()
        link.calibrate(18, 12, 2)
        self.assertEqual(port.writes, [
            b"V1 TARGET 0 1.00 1000 76 -1 12.00 2.00\n", b"V1 STOP\n", b"V1 CALIBRATE 18 12.00 2.00\n",
        ])

    def test_rejected_chunk_never_commits_and_failed_upload_is_not_retried(self):
        frames = b"V1 STATE 0 watchdog 1.9.0 12 1 0 none\n"
        previous = UsbPort(frames, reject_data=True)
        reconnect = UsbPort(frames)
        link = ValveLink("test-device", FirmwareImage("1.10.0", b"\xab"))
        now = time.monotonic()
        with (patch("pxe_mqtt_thermostat.serial_link.serial.Serial", side_effect=[previous, reconnect]),
              self.assertLogs("pxe_mqtt_thermostat.serial_link", level="WARNING")):
            self.assertEqual(list(link.poll(now)), [])
            self.assertEqual(list(link.poll(now + 3)), [Telemetry(0, "watchdog", "1.9.0", 12, 1)])
        self.assertEqual(previous.writes, [b"V1 OTA BEGIN 1 1.10.0\n", b"V1 OTA DATA ab\n"])
        self.assertEqual(reconnect.writes, [])
