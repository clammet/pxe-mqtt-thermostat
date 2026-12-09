"""Run the Pi thermostat daemon."""

import argparse
from dataclasses import dataclass
from datetime import datetime
import logging
from logging.handlers import SysLogHandler
import os
from pathlib import Path
import re
import signal
from threading import Event
import time
import tomllib
from zoneinfo import ZoneInfo

from .control import NUMBERS, TemperaturePID, load_settings, save_settings
from .mqtt import Broker
from .serial_link import READY, ValveLink

LOG = logging.getLogger(__name__)
HEARTBEAT = 0.5
TELEMETRY_TIMEOUT = 2.5


@dataclass(frozen=True)
class Config:
    device_id: str
    name: str
    timezone: ZoneInfo
    serial_device: Path
    host: str
    port: int
    username: str
    password: str
    tls: bool

    @classmethod
    def load(cls, path):
        with path.open("rb") as handle:
            data = tomllib.load(handle)
        device_id, name = data["device_id"], data["name"]
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", device_id) or not name.strip():
            raise ValueError("Set a unique, lowercase device_id and a nonempty name")
        mqtt = data["mqtt"]
        host, tls = mqtt["host"], mqtt.get("tls", False)
        port = mqtt.get("port", 8883 if tls else 1883)
        username, password = mqtt.get("username", ""), mqtt.get("password", "")
        if not isinstance(host, str) or not host.strip() or type(tls) is not bool:
            raise ValueError("Set an MQTT host and a boolean tls value")
        if type(port) is not int or not 1 <= port <= 65535:
            raise ValueError("Invalid MQTT port")
        if not isinstance(username, str) or not isinstance(password, str) or bool(username) != bool(password):
            raise ValueError("Supply both MQTT username and password for an authenticated broker")
        device = Path(data["serial_device"])
        if not device.is_absolute():
            device = Path(os.sep, "dev") / device
        return cls(device_id, name, ZoneInfo(data["timezone"]), device, host, port, username, password, tls)


def valve_request(settings, pid, sample, setpoint, now):
    if sample is None:
        pid.reset()
        return None, "usb_unavailable"
    if sample.status not in READY or sample.travel is None or sample.position is None:
        pid.reset()
        return None, sample.status
    if sample.temperature is None:
        pid.reset()
        return 0.0, "temperature_unavailable"
    maximum = min(settings.valve_max, sample.travel)
    if settings.valve_min > maximum:
        pid.reset()
        return 0.0, "valve_min_exceeds_travel"
    if settings.mode == "off":
        pid.reset()
        return 0.0, sample.status
    opening = pid.step(settings, setpoint, sample.temperature, now)
    return settings.valve_min + (maximum - settings.valve_min) * opening, sample.status


def run(config, settings_path, stop):
    settings = load_settings(settings_path)
    link = ValveLink(config.serial_device)
    broker = Broker(config)
    pid = TemperaturePID()
    telemetry = None
    last_frame = 0.0
    next_update = 0.0
    broker.start()
    try:
        while not stop.wait(0.05):
            clock = time.monotonic()
            for telemetry in link.poll(clock):
                last_frame = clock
            if link.port is None or clock - last_frame > TELEMETRY_TIMEOUT:
                telemetry = None
            now = datetime.now(config.timezone)
            retry_keys = set()
            for key, payload in broker.pending():
                try:
                    updated = settings.command(key, payload, now)
                    if updated != settings:
                        save_settings(settings_path, updated)
                        if settings.mode != updated.mode or any(
                            getattr(settings, field) != getattr(updated, field)
                            for field in ("kp", "ki", "kd", "valve_min", "valve_max")
                        ):
                            pid.reset()
                        settings = updated
                except (ValueError, OSError) as exc:
                    LOG.warning("Rejected MQTT %s command: %s", key, exc)
                    retry_keys.add(key)
                next_update = 0.0

            if clock < next_update:
                continue
            next_update = clock + HEARTBEAT
            setpoint = settings.setpoint(now)
            target, status = valve_request(settings, pid, telemetry, setpoint, clock)
            if target is not None:
                link.target(target, settings.speed, telemetry.travel)

            position = telemetry.position if telemetry else None
            action = "off" if settings.mode == "off" else "idle"
            if action == "idle" and position is not None and position > 0.6:
                action = "heating"
            broker.publish({
                "mode": settings.mode,
                "setpoint": round(setpoint, 1),
                "action": action,
                "temperature": telemetry.temperature if telemetry else None,
                "humidity": telemetry.humidity if telemetry else None,
                "valve_position": position,
                "valve_target": round(target, 2) if target is not None else None,
                "status": status,
                **{key: getattr(settings, key) for key in NUMBERS},
                **{f"schedule_{index}": slot for index, slot in enumerate(settings.slots, 1)},
            }, retry_keys)
    finally:
        link.close()
        broker.stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, default=Path(os.environ.get("STATE_DIRECTORY", ".")))
    parser.add_argument("--syslog", action="store_true", help="Send logs to the local syslog service")
    args = parser.parse_args()
    handler = SysLogHandler(address="/dev/log") if args.syslog else logging.StreamHandler()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s", handlers=[handler])
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    try:
        run(Config.load(args.state_dir / "config.toml"), args.state_dir / "settings.json", stop)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        LOG.error("Thermostat stopped: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
