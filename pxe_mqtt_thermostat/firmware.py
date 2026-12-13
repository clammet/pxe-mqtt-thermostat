"""The packaged ESP32 application image and its USB upload protocol."""

from dataclasses import dataclass
import logging
from pathlib import Path
import re
import time

LOG = logging.getLogger(__name__)
CHUNK_SIZE = 512
MAX_IMAGE_SIZE = 1024 * 1024  # ESP-IDF's CONFIG_PARTITION_TABLE_TWO_OTA slot size


def version_number(version):
    if len(version) > 31 or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version):
        raise ValueError("Invalid firmware version")
    return tuple(int(part) for part in version.split("."))


@dataclass(frozen=True)
class FirmwareImage:
    version: str
    data: bytes

    @classmethod
    def load(cls, directory=Path(__file__).parent):
        version_path = directory / "firmware.version"
        image_path = directory / "firmware.bin"
        if not version_path.exists() and not image_path.exists():
            return None
        try:
            version = version_path.read_text(encoding="ascii").strip()
            version_number(version)
            with image_path.open("rb") as image:
                data = image.read(MAX_IMAGE_SIZE + 1)
            if not 0 < len(data) <= MAX_IMAGE_SIZE:
                raise ValueError("Unexpected firmware image size")
        except (OSError, ValueError) as exc:
            LOG.warning("Packaged firmware unavailable: %s", exc)
            return None
        return cls(version, data)

    def install(self, port, read_frames, stop):
        transfer_deadline = time.monotonic() + 240

        def send(frame):
            if stop.is_set():
                raise OSError("Firmware upload interrupted")
            if time.monotonic() >= transfer_deadline:
                raise TimeoutError("ESP32 firmware upload timed out")
            if port.write(frame) != len(frame):
                raise OSError("Incomplete firmware USB write")
            deadline = min(transfer_deadline, time.monotonic() + 4)
            while not stop.is_set() and time.monotonic() < deadline:
                for reply in read_frames():
                    if reply == b"V1 OTA OK":
                        return
                    if reply == b"V1 OTA ERROR":
                        raise OSError("The ESP32 rejected the firmware update")
                stop.wait(0.002)
            if stop.is_set():
                raise OSError("Firmware upload interrupted")
            raise TimeoutError("No firmware update acknowledgement from the ESP32")

        send(f"V1 OTA BEGIN {len(self.data)} {self.version}\n".encode("ascii"))
        for offset in range(0, len(self.data), CHUNK_SIZE):
            chunk = self.data[offset:offset + CHUNK_SIZE]
            send(b"V1 OTA DATA " + chunk.hex().encode("ascii") + b"\n")
        send(b"V1 OTA END\n")
