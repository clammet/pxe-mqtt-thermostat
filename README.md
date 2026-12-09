# PXE MQTT Thermostat

The Raspberry Pi 2 runs a Python thermostat service. Home Assistant discovers it through the Mosquitto broker on Home Stack. An ESP32-C3 connected to the Pi by USB reads room conditions and moves the valve. The Pi's temperature PID requests a valve angle, and the ESP32 uses the valve encoder to reach that angle.

## Home Assistant controls

| Entity | Behavior |
| --- | --- |
| Climate | `Off` closes the valve at the calibrated zero. `Heat` uses a fixed setpoint. `Auto` follows the daily schedule. |
| Temperature and Humidity | Read-only readings from the SHT4x. The climate entity also shows the current temperature. |
| PID proportional, integral, and derivative gains | Editable gains in units of full-range valve demand per °C, per °C·second, and per °C/second, respectively. |
| Minimum and maximum valve opening | Editable degrees from calibrated closed, applied in `Heat` and `Auto`. Firmware travel also caps the maximum. |
| Valve movement speed limit | Editable in valve degrees per second. The motor slows near the requested angle. |
| Schedule checkpoint 1–6 | Editable text such as `06:00 21.0` or `22:30 18.0`. Enter `disabled` to remove a checkpoint. |
| Valve opening, target valve opening, and controller status | Read-only feedback and diagnostics. |

In `Auto`, the service orders checkpoints by local time and interpolates between consecutive temperatures, including across midnight. A manual setpoint change in `Auto` holds until the next checkpoint. The service then resumes interpolation from that checkpoint. One checkpoint provides a constant daily target. With every slot disabled, `Auto` uses the fixed setpoint from `Heat`. The configured time zone controls the schedule. On daylight-saving changes, a repeated checkpoint runs at its first occurrence and a skipped checkpoint moves forward by the clock change.

The service starts in `Off` on its first run. It saves the mode, fixed setpoint, gains, limits, speed, schedule, and current override to `settings.json` in its persistent state directory. If the room sensor becomes unavailable while the ESP32 can still move the valve, the service requests closed. The ESP32 disables its motor drive after three seconds without a valid target command and latches motion faults until reset. USB or power loss can leave the valve where it stopped. The software needs a separate fail-close mechanism for installations where loss of power or control must close the valve.

[Home Assistant MQTT climate](https://www.home-assistant.io/integrations/climate.mqtt/) · [MQTT discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery)

## ESP32-C3 hardware

Connect a Raspberry Pi 2 USB port to the ESP32-C3 board's native USB port with a USB data cable. The ESP32-C3 reads the AEAT valve encoder and sends the valve position to the Pi over USB serial. The Pi's 40-pin GPIO header is unused.

### Motor driver and I²C sensors

Use a DFRobot DRI0058 SimpleFOCmini 3-PWM driver and the FIT1035 motor. Use the FIT1035's AS5600 for rotor commutation. Place the SHT4x where it measures room air away from the motor and valve.

| ESP32-C3 pin | Connection |
| --- | --- |
| GPIO4 | Driver `IN1`. |
| GPIO5 | Driver `IN2`. |
| GPIO6 | Driver `IN3`. |
| GPIO7 | Driver `EN` (active high). |
| GPIO0 | I²C `SDA` on both the AS5600 (`0x36`) and SHT4x (`0x44`). |
| GPIO1 | I²C `SCL` on both sensors. |
| 3.3 V | AS5600 and SHT4x power. Pull `SDA` and `SCL` up to this rail. |
| GND | Driver `GND` and both sensor grounds. |

Connect the FIT1035's three motor phases to `M1`, `M2`, and `M3` on the driver. Connect a separate, current-limited 12 V motor supply to driver `VCC` and `GND`.

The DRI0058 connects `EN` to the driver chip's internally pulled-down enable inputs. You can wire GPIO7 directly to `EN` and omit the external resistor. The driver's pulldowns hold `EN` low while GPIO7 is high-impedance at reset. The firmware drives GPIO7 low as its first step. A software-configured ESP32-C3 pulldown would take effect only once firmware runs. [DRI0058 schematic](https://dfimg.dfrobot.com/wiki/19354/DRI0058_simplefocmini-driver-board_schematics_V1.0.jpg) · [MS8313 datasheet](https://datasheet.lcsc.com/datasheet/pdf/547dcc9659e05f18134029041120218a.pdf?productCode=C231942#page=4) · [DRV8313 datasheet](https://www.ti.com/lit/ds/symlink/drv8313.pdf#page=3) · [ESP32-C3 reset pin states](https://documentation.espressif.com/esp32-c3_technical_reference_manual_en.pdf#page=174)

### AEAT-6010-A06 valve encoder

Mount the AEAT-6010-A06 on the valve side of the belt. Wire its SSI signals through the Pololu 2595 level shifter. Match the AEAT pin numbers to the connector drawing. [Broadcom connector pinout](https://docs.broadcom.com/doc/AV02-0188EN#page=6)

| AEAT pin | Pololu 2595 high side | Pololu 2595 low side | ESP32-C3 or supply |
| --- | --- | --- | --- |
| 1 `VDD` | `HV` | — | Regulated 5 V to both `VDD` and `HV` |
| 2 `CSn` (chip select) | `H1` | `L1` | GPIO10 (output) |
| 3 `VSS` (ground) | — | — | ESP32-C3 `GND` and 5 V supply ground |
| 4 `CLK` (serial clock) | `H2` | `L2` | GPIO21 (output) |
| 5 `DO` (serial data) | `H3` | `L3` | GPIO3 (input) |

Connect the Pololu `LV` pin to the ESP32-C3's 3.3 V rail. The Pololu 2595 has no ground pin. Keep the signal leads short. The Pololu's pull-ups hold `CSn` and `DO` high at idle. The firmware checks for the encoder's high-to-low transition at the start of a read. [Pololu 2595 wiring](https://www.pololu.com/product/2595) · [AEAT SSI timing](https://docs.broadcom.com/doc/AV02-0188EN#page=4)

DFRobot rates the FIT1035 at about 0.03 N·m. Check the valve's breakaway torque with the belt reduction and the configured motor voltage limit during commissioning.

[DFRobot FIT1035](https://wiki.dfrobot.com/fit1035/) · [DFRobot DRI0058](https://wiki.dfrobot.com/dri0058/) · [Broadcom AEAT-6010-A06 datasheet](https://docs.broadcom.com/doc/AV02-0188EN) · [Sensirion SHT4x datasheet](https://sensirion.com/media/documents/33FD6951/662A593A/HT_DS_Datasheet_SHT4x.pdf)

### Commission and flash the ESP32

Use a board with native ESP32-C3 USB. Install ESP-IDF 5.5 and activate its shell environment. The first build downloads SimpleFOC through the ESP-IDF Component Manager. [ESP-IDF setup guide](https://docs.espressif.com/projects/esp-idf/en/v5.5.4/esp32c3/get-started/index.html)

Set `PORT` to the board's native USB serial device and run this command from the repo root to build, flash, and open the monitor at 115200 baud.

```sh
idf.py -C firmware -p "$PORT" flash monitor
```

1. With the belt detached, flash the firmware with calibration disabled, which is the default. In the monitor, type `V1 CALIBRATE` and press Enter. The motor rotates briefly and the terminal prints `# FOC zero=… direction=…`. Record both values. Keep the motor wiring and rotor sensor mounting fixed after this step.
2. With motor power off, check the periodic `# ENCODERS` lines. An unplugged AEAT data lead should report `valve=-1`. With the lead connected, turn the valve by hand to record the AEAT count at closed, the direction counts change as it opens, and the usable travel in degrees. The encoder has 1024 counts per turn. Use the wrapped count difference if the travel crosses count zero.
3. With motor power cut, move the belt and valve a short distance toward open. Observe the direction of the AS5600 angle change, accounting for its wrap at one turn. Multiply that sign by the reported FOC direction to get `motorOpeningSign`. Use valve pulley teeth divided by motor pulley teeth for `motorToValveRatio` on a simple belt drive.
4. Copy `firmware/include/calibration.example.h` to `firmware/include/calibration.h`. Fill in the measured values, check the supply and voltage limit, and set `calibrated = true`. Quit the monitor with `Ctrl+]` and run the same flash command again. Confirm closure and a small opening on the bench before enabling `Heat` or `Auto`.

The firmware accepts `V1 CALIBRATE` only while calibration is disabled. After calibration, the firmware uses the recorded FOC alignment at boot and accepts valve targets from the Pi. The Pi refreshes the requested angle and speed over USB twice a second. The ESP32 reports temperature, humidity, actual angle, calibrated travel, and status on the same link. During movement it monitors the rotor encoder, valve encoder, and valve progress. The drive de-energizes at the target.

[SimpleFOC alignment and control](https://docs.simplefoc.com/foc_implementation) · [ESP32-C3 serial connections](https://docs.espressif.com/projects/esp-idf/en/latest/esp32c3/get-started/establish-serial-connection.html)

## Deploy through PXE Fleet

1. **Select the Alpine application bundle.** Home Stack and the [standalone Fleet example](deploy/fleet.yaml.example) default to the latest stable GitHub release. Fleet reads the uploaded asset's SHA-256 from release metadata and verifies the download. To use a pinned bundle, run `sh deploy/build-alpine-bundle.sh 0.1.0`, publish the resulting archive over HTTPS, and configure its URL and printed SHA-256.
2. **Configure Home Stack.** Enable Mosquitto and give the thermostat a dedicated MQTT account. Fill in the thermostat section of Home Stack's PXE Fleet configuration with the Pi 2 serial, reserved IPv4 address, and MQTT account. Home Stack installs the private `config.toml` in the Fleet controller's `private/<serial>/pxe-mqtt-thermostat` directory and enables the HTTPS port. Enable Home Assistant's MQTT integration with its own broker account.
3. **For standalone Fleet**, merge [the client example](deploy/fleet.yaml.example) and copy [the configuration example](deploy/config.toml.example) to `private/<serial>/pxe-mqtt-thermostat/config.toml` under the controller's persistent storage. Give the private directory mode 0700 and the file mode 0600, owned by the controller's host account. Set the real broker credentials, time zone, and USB serial device. Use a stable `serial/by-id/…` device where available. Keep the controller reachable on TFTP, the Fleet control port (8099 by default), and the RAM image HTTPS port (8100 by default).
4. **Prepare the Pi 2 Fleet SD card.** Use PXE Fleet's Pi 2 retry loader and leave `sd_updates: true`. The card holds firmware and U-Boot. Fleet writes an inactive slot only when those boot assets change, then uses tryboot to verify it. Kernel, initramfs, Alpine and thermostat releases come from the network.
5. **Check the running service.** Watch the Fleet rollout on the controller and validate USB telemetry, valve position, and MQTT discovery before enabling Heat or Auto. On a console, OpenRC reports service status with `rc-service pxe-mqtt-thermostat status`. The RAM log is `run/fleet.log` relative to the Pi's root directory.

Alpine boots from a verified, compressed RAM image. The thermostat starts with private configuration and the last acknowledged snapshot of `settings.json`. It writes to tmpfs during control and Fleet synchronizes the latest state to the controller in the background. A loss of Home Stack after startup leaves local heating control running. Cold boot needs Fleet, and changes made while its state service is unreachable can be lost if the Pi reboots before they sync. Existing NFS settings can seed the first snapshot when the same client serial and application name are used.

The Debian package builder is still available for Raspberry Pi OS deployments and local APT installations.

## Release publishing

The [release workflow](.github/workflows/release.yaml) runs tests and builds
`pxe-mqtt-thermostat-alpine.tar.gz` plus its SHA-256 file on stable tags such as
`v0.1.0`. Set the repository Actions variable `ENABLE_RELEASE_PUBLISHING` to
`true` when ready to publish. The job is skipped while the variable is unset.

The archive contains Python source and the OpenRC service. Fleet installs
Python and its dependencies for the target architecture. The published
archive is shared across architectures, and the Pi 2 deployment uses ARMv7.
Commission and flash the ESP32-C3 firmware separately for each valve.
Use a public release or a reachable HTTPS mirror for Fleet's downloads.

## Local development

Use Python 3.11 or newer. Install `requirements.txt` in a virtual environment. Copy the config example to `config.toml` inside a local state directory, configure the broker and serial device, and run:

```sh
python -m pxe_mqtt_thermostat --state-dir ./state
python -m unittest discover -s tests
```
