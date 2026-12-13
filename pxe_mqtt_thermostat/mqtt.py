"""Home Assistant MQTT discovery and broker connection."""

import json
import logging
from queue import Empty, Full, Queue
from threading import Event

import paho.mqtt.client as mqtt

from .calibration import CALIBRATION_BUTTONS
from .control import CHECKPOINT_PATTERN, DIRECTIONS, DIRECTION_SETTINGS, MAX_TEMP, MIN_TEMP, MODES, NUMBERS, SCHEDULE_SLOTS

LOG = logging.getLogger(__name__)


def discovery(device_id, name, base):
    def state(key):
        return f"{base}/state/{key}"

    def command(key):
        return f"{base}/set/{key}"

    entities = {
        "climate": ("climate", {
            "name": None,
            "modes": list(MODES),
            "mode_command_topic": command("mode"),
            "mode_state_topic": state("mode"),
            "temperature_command_topic": command("setpoint"),
            "temperature_state_topic": state("setpoint"),
            "current_temperature_topic": state("temperature"),
            "action_topic": state("action"),
            "temperature_unit": "C",
            "min_temp": MIN_TEMP,
            "max_temp": MAX_TEMP,
            "precision": 0.1,
            "temp_step": 0.1,
        }),
        "temperature": ("sensor", {
            "name": "Temperature", "unit_of_measurement": "°C",
            "device_class": "temperature", "state_class": "measurement",
        }),
        "humidity": ("sensor", {
            "name": "Humidity", "unit_of_measurement": "%",
            "device_class": "humidity", "state_class": "measurement",
        }),
        "valve_position": ("sensor", {"name": "Valve position", "unit_of_measurement": "counts"}),
        "valve_target": ("sensor", {"name": "Target valve position", "unit_of_measurement": "counts"}),
        "status": ("sensor", {"name": "Controller status", "entity_category": "diagnostic"}),
        "motor_calibration": ("sensor", {"name": "Motor calibration", "entity_category": "diagnostic"}),
        "rotor_position": ("sensor", {"name": "Rotor position", "unit_of_measurement": "counts",
                                     "entity_category": "diagnostic"}),
        "rotor_direction": ("sensor", {"name": "Rotor alignment direction", "entity_category": "diagnostic"}),
    }
    for key, spec in NUMBERS.items():
        entities[key] = ("number", {
            "name": spec.name, "min": spec.minimum, "max": spec.maximum, "step": spec.step,
            "mode": "box", "command_topic": command(key), "entity_category": "config",
        })
        if spec.unit:
            entities[key][1]["unit_of_measurement"] = spec.unit
    for key, label in DIRECTION_SETTINGS.items():
        entities[key] = ("select", {
            "name": label, "options": list(DIRECTIONS), "command_topic": command(key), "entity_category": "config",
        })
    for key, label in CALIBRATION_BUTTONS.items():
        entities[key] = ("button", {
            "name": label, "command_topic": command(key), "payload_press": "PRESS",
            "entity_category": "config", "qos": 0, "retain": False,
        })
    for slot in range(1, SCHEDULE_SLOTS + 1):
        key = f"schedule_{slot}"
        entities[key] = ("text", {
            "name": f"Schedule checkpoint {slot}", "command_topic": command(key),
            "mode": "text", "min": 0, "max": 10, "pattern": rf"^(?:disabled|{CHECKPOINT_PATTERN})?$",
        })

    for key, (component, fields) in entities.items():
        if component not in ("climate", "button"):
            fields["state_topic"] = state(key)
        yield component, key, {
            "unique_id": f"{device_id}_{key}",
            "device": {"identifiers": [device_id], "name": name, "model": "PXE MQTT Thermostat"},
            "availability_topic": f"{base}/availability",
            "qos": 1,
            **fields,
        }


class Broker:
    def __init__(self, config):
        self.config = config
        self.base = f"pxe_thermostat/{config.device_id}"
        self.availability = f"{self.base}/availability"
        self.commands = Queue(maxsize=64)
        self.refresh = Event()
        self.sent = {}
        api = getattr(mqtt, "CallbackAPIVersion", None)
        api_options = {"callback_api_version": api.VERSION2} if api else {}
        self.client = mqtt.Client(client_id=f"pxe-thermostat-{config.device_id}", **api_options)
        self.client.max_queued_messages_set(128)
        self.client.will_set(self.availability, "offline", qos=1, retain=True)
        if config.username:
            self.client.username_pw_set(config.username, config.password)
        if config.tls:
            self.client.tls_set()
        self.client.on_connect = self._connect
        self.client.on_message = self._message
        self.client.reconnect_delay_set(1, 30)

    def start(self):
        self.client.connect_async(self.config.host, self.config.port, keepalive=15)
        self.client.loop_start()

    def stop(self):
        if self.client.is_connected():
            result = self.client.publish(self.availability, "offline", qos=1, retain=True)
            if result.rc == mqtt.MQTT_ERR_SUCCESS:
                result.wait_for_publish(timeout=1)
        self.client.disconnect()
        self.client.loop_stop()

    def _connect(self, client, _userdata, _flags, reason_code, _properties=None):
        if reason_code != 0:
            LOG.warning("MQTT connection refused: %s", reason_code)
            return
        client.subscribe([(f"{self.base}/set/+", 1), ("homeassistant/status", 1)])
        self.refresh.set()
        LOG.info("Connected to MQTT broker")

    def _message(self, _client, _userdata, message):
        if message.topic == "homeassistant/status":
            if message.payload == b"online":
                self.refresh.set()
            return
        if message.retain or len(message.payload) > 80:
            return
        try:
            payload = message.payload.decode("utf-8").strip()
            self.commands.put_nowait((message.topic.rsplit("/", 1)[-1], payload))
        except UnicodeError:
            LOG.warning("Ignored invalid MQTT command encoding")
        except Full:
            LOG.warning("Ignored MQTT command because the command queue is full")

    def pending(self):
        for _ in range(self.commands.maxsize):
            try:
                yield self.commands.get_nowait()
            except Empty:
                break

    def publish(self, states, retry_keys=()):
        if not self.client.is_connected():
            return
        refresh = self.refresh.is_set()
        if refresh:
            self.refresh.clear()
            self.sent.clear()
            for component, key, payload in discovery(self.config.device_id, self.config.name, self.base):
                topic = f"homeassistant/{component}/{self.config.device_id}/{key}/config"
                if not self._send(topic, json.dumps(payload)):
                    self.refresh.set()
                    return
        for key, value in states.items():
            payload = "None" if value is None else str(value)
            if key in retry_keys or payload != self.sent.get(key):
                if self._send(f"{self.base}/state/{key}", payload):
                    self.sent[key] = payload
                elif refresh:
                    self.refresh.set()
                    return
        if refresh and not self._send(self.availability, "online"):
            self.refresh.set()

    def _send(self, topic, payload):
        return self.client.publish(topic, payload, qos=1, retain=True).rc == mqtt.MQTT_ERR_SUCCESS
