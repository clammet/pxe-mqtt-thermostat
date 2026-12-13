"""Daily schedule, persisted settings, and the temperature PID."""

from dataclasses import asdict, dataclass, replace
from datetime import datetime, time, timedelta
import json
import math
import os
from pathlib import Path
import re
import tempfile

MIN_TEMP = 5.0
MAX_TEMP = 35.0
SCHEDULE_SLOTS = 6
ENCODER_COUNTS = 1024
MAX_ENCODER_TRAVEL = ENCODER_COUNTS // 2
MAX_MOTOR_RPM = 100.0
SUPPLY_RANGE = (7.4, 16.0)
MIN_MOTOR_VOLTAGE = 0.1
MOTOR_VOLTAGES = ("supply_voltage", "motor_voltage_limit")
ENCODER_LIMITS = ("encoder_min", "encoder_max")
DIRECTION_SETTINGS = {
    "opening_direction": "Valve opening direction",
    "motor_direction": "Positive motor direction",
}
DIRECTIONS = ("increasing", "decreasing")
VALVE_GEOMETRY = (*ENCODER_LIMITS, *DIRECTION_SETTINGS)
MODES = ("off", "heat", "auto")
CHECKPOINT_PATTERN = r"([01][0-9]|2[0-3]):[0-5][0-9] [0-9]{1,2}(\.[0-9])?"


def number(value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("Expected a number")
    parsed = float(value)
    if not minimum <= parsed <= maximum:
        raise ValueError(f"Expected a number between {minimum} and {maximum}")
    return parsed


def encoder_position(value):
    parsed = number(value, 0, ENCODER_COUNTS - 1)
    if not parsed.is_integer():
        raise ValueError("Expected a whole encoder count")
    return int(parsed)


def motor_power(supply, limit):
    supply = number(supply, *SUPPLY_RANGE)
    return supply, number(limit, MIN_MOTOR_VOLTAGE, supply)


@dataclass(frozen=True)
class NumberSetting:
    name: str
    minimum: float
    maximum: float
    step: float
    unit: str | None = None


NUMBERS = {
    "kp": NumberSetting("PID proportional gain", 0, 10, 0.001),
    "ki": NumberSetting("PID integral gain", 0, 1, 0.0001),
    "kd": NumberSetting("PID derivative gain", 0, 100, 0.01),
    "encoder_min": NumberSetting("Minimum encoder position", 0, ENCODER_COUNTS - 1, 1, "counts"),
    "encoder_max": NumberSetting("Maximum encoder position", 0, ENCODER_COUNTS - 1, 1, "counts"),
    "motor_speed": NumberSetting("Motor speed limit", 1, MAX_MOTOR_RPM, 0.1, "rpm"),
    "supply_voltage": NumberSetting("Motor supply voltage", *SUPPLY_RANGE, 0.1, "V"),
    "motor_voltage_limit": NumberSetting("Drive max. voltage", MIN_MOTOR_VOLTAGE, SUPPLY_RANGE[1], 0.1, "V"),
}


def parse_checkpoint(value):
    if not isinstance(value, str):
        raise ValueError("Expected a schedule checkpoint")
    value = value.strip()
    if value in ("", "disabled"):
        return None
    if not re.fullmatch(CHECKPOINT_PATTERN, value):
        raise ValueError("Use HH:MM 21.5 or disabled")
    at, temperature = value.split()
    return time.fromisoformat(at), number(temperature, MIN_TEMP, MAX_TEMP)


def schedule_points(slots):
    points = sorted(point for slot in slots if (point := parse_checkpoint(slot)) is not None)
    if len({at for at, _ in points}) != len(points):
        raise ValueError("Schedule checkpoint times must be unique")
    return points


def schedule_window(slots, now):
    """Return the interpolated setpoint and the next checkpoint's Unix time."""
    points = schedule_points(slots)
    if not points:
        return None, None
    # First occurrence of an ambiguous local time. In a spring-forward gap,
    # the checkpoint moves forward by the offset change. If two checkpoints
    # coincide, the one due later in wall-clock order wins.
    events = {}
    for day_offset in (-1, 0, 1):
        day = now.date() + timedelta(days=day_offset)
        for at, temperature in points:
            events[datetime.combine(day, at, now.tzinfo).timestamp()] = temperature
    current = now.timestamp()
    times = sorted(events)
    previous = max(at for at in times if at <= current)
    upcoming = min(at for at in times if at > current)
    fraction = (current - previous) / (upcoming - previous)
    return events[previous] + fraction * (events[upcoming] - events[previous]), upcoming


@dataclass(frozen=True)
class Override:
    temperature: float
    until: float


@dataclass(frozen=True)
class ValveRange:
    encoder_min: int
    encoder_max: int
    opening_direction: str
    motor_direction: str

    @property
    def travel(self):
        return (self.encoder_max - self.encoder_min) % ENCODER_COUNTS

    @property
    def motor_sign(self):
        return 1 if self.motor_direction == "increasing" else -1

    def target(self, opening):
        offset = round(self.travel * clamp(opening, 0, 1))
        if self.opening_direction == "decreasing":
            offset = self.travel - offset
        return (self.encoder_min + offset) % ENCODER_COUNTS

    def is_open(self, position):
        # Compare along the configured arc and allow two counts of encoder noise.
        distance = (position - self.target(0)) % ENCODER_COUNTS
        if self.opening_direction == "decreasing":
            distance = -distance % ENCODER_COUNTS
        return 2 < distance <= self.travel + 6


@dataclass(frozen=True)
class Settings:
    mode: str = "off"
    manual_setpoint: float = 20.0
    kp: float = 0.2
    ki: float = 0.0005
    kd: float = 0.0
    encoder_min: int | None = None
    encoder_max: int | None = None
    opening_direction: str | None = None
    motor_direction: str | None = None
    valve_armed: bool = False
    motor_speed: float = 12.0
    supply_voltage: float = 12.0
    motor_voltage_limit: float = 2.0
    slots: tuple[str, ...] = ("disabled",) * SCHEDULE_SLOTS
    override: Override | None = None

    def __post_init__(self):
        if self.mode not in MODES:
            raise ValueError("Expected mode off, heat, or auto")
        number(self.manual_setpoint, MIN_TEMP, MAX_TEMP)
        for key, spec in NUMBERS.items():
            value = getattr(self, key)
            if key in ENCODER_LIMITS:
                if value is not None:
                    if type(value) is not int:
                        raise ValueError("Expected a whole encoder count")
                    encoder_position(value)
            else:
                number(value, spec.minimum, spec.maximum)
        motor_power(self.supply_voltage, self.motor_voltage_limit)
        for key in DIRECTION_SETTINGS:
            if getattr(self, key) not in (*DIRECTIONS, None):
                raise ValueError("Expected increasing or decreasing encoder counts")
        if type(self.valve_armed) is not bool or (self.valve_armed and self.valve_range is None):
            raise ValueError("An armed valve needs valid endpoints and directions")
        if len(self.slots) != SCHEDULE_SLOTS:
            raise ValueError(f"Expected {SCHEDULE_SLOTS} schedule slots")
        schedule_points(self.slots)

    @property
    def valve_range(self):
        geometry = {key: getattr(self, key) for key in VALVE_GEOMETRY}
        if any(value is None for value in geometry.values()):
            return None
        travel = ValveRange(**geometry)
        return travel if 1 <= travel.travel <= MAX_ENCODER_TRAVEL else None

    def setpoint(self, now):
        if self.mode == "auto":
            if self.override and now.timestamp() < self.override.until:
                return self.override.temperature
            scheduled, _ = schedule_window(self.slots, now)
            if scheduled is not None:
                return scheduled
        return self.manual_setpoint

    def command(self, key, value, now):
        if key == "mode":
            if value in ("heat", "auto") and not self.valve_armed:
                if self.valve_range is None:
                    raise ValueError("Set both encoder endpoints and directions before enabling the valve")
                return replace(self, mode=value, valve_armed=True, override=None)
            if value == self.mode:
                return self
            return replace(self, mode=value, override=None)
        if key == "setpoint":
            temperature = number(value, MIN_TEMP, MAX_TEMP)
            if self.mode == "auto":
                _, upcoming = schedule_window(self.slots, now)
                if upcoming is not None:
                    return replace(self, override=Override(temperature, upcoming))
            return replace(self, manual_setpoint=temperature, override=None)
        if key in (*VALVE_GEOMETRY, *MOTOR_VOLTAGES):
            if key in ENCODER_LIMITS:
                value = encoder_position(value)
            elif key in MOTOR_VOLTAGES:
                spec = NUMBERS[key]
                value = number(value, spec.minimum, spec.maximum)
            elif value not in DIRECTIONS:
                raise ValueError("Expected increasing or decreasing encoder counts")
            if value == getattr(self, key):
                return self
            if self.mode != "off":
                raise ValueError("Switch to Off before changing valve endpoints, directions, or motor voltage")
            return replace(self, **{key: value}, valve_armed=False)
        if key in NUMBERS:
            spec = NUMBERS[key]
            return replace(self, **{key: number(value, spec.minimum, spec.maximum)})
        if key.startswith("schedule_"):
            index = int(key.removeprefix("schedule_")) - 1
            if not 0 <= index < SCHEDULE_SLOTS:
                raise ValueError("Invalid schedule slot")
            point = parse_checkpoint(value)
            canonical = "disabled" if point is None else f"{point[0]:%H:%M} {point[1]:.1f}"
            if self.slots[index] == canonical:
                return self
            slots = list(self.slots)
            slots[index] = canonical
            override = self.override
            if override and now.timestamp() < override.until:
                _, upcoming = schedule_window(slots, now)
                if upcoming is not None:
                    override = replace(override, until=upcoming)
            return replace(self, slots=tuple(slots), override=override)
        raise ValueError("Unknown setting")


def load_settings(path: Path):
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return Settings()
    if not isinstance(data, dict):
        raise ValueError("Expected an object in the settings file")
    for key in NUMBERS.keys() | {"manual_setpoint"}:
        if key in data:
            if key in ENCODER_LIMITS:
                if data[key] is not None:
                    data[key] = encoder_position(data[key])
            else:
                data[key] = number(data[key], -math.inf, math.inf)
    if "slots" in data:
        if not isinstance(data["slots"], list):
            raise ValueError("Expected a list of schedule slots")
        data["slots"] = tuple(data["slots"])
    if data.get("override") is not None:
        override = data["override"]
        data["override"] = Override(
            number(override["temperature"], MIN_TEMP, MAX_TEMP),
            number(override["until"], 1, 253402300799),
        )
    return Settings(**data)


def save_settings(path: Path, settings: Settings):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as handle:
        pending = Path(handle.name)
        try:
            json.dump(asdict(settings), handle, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def clamp(value, low, high):
    return min(high, max(low, value))


class TemperaturePID:
    """Produces a fraction of the calibrated opening range."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.integral = 0.0
        self.previous = None
        self.derivative = 0.0

    def step(self, settings, setpoint, reading, now):
        error = setpoint - reading
        proportional = settings.kp * error
        if self.previous is not None:
            last_time, last_reading = self.previous
            elapsed = now - last_time
            if elapsed > 0:
                # Derivative on measurement with a five-second low-pass filter.
                rate = (reading - last_reading) / elapsed
                self.derivative += elapsed / (5 + elapsed) * (rate - self.derivative)
                base = proportional - settings.kd * self.derivative
                delta = settings.ki * error * elapsed
                output = base + self.integral
                # Integrate up to saturation, or back toward the usable range.
                if delta > 0 and output < 1:
                    self.integral += min(delta, 1 - output, 1 - self.integral)
                elif delta < 0 and output > 0:
                    self.integral += max(delta, -output, -self.integral)
        self.previous = now, reading
        return clamp(proportional + self.integral - settings.kd * self.derivative, 0, 1)
