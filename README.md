# PXE MQTT Thermostat

The Raspberry Pi 2 reads room temperature and humidity from an SHT4x on its 100 kHz I²C bus. Its thermostat service uses a temperature PID to request an absolute valve encoder position over USB. The ESP32-C3 uses the valve encoder to reach that position. Home Assistant discovers the thermostat through the Mosquitto broker on Home Stack.

## Home Assistant controls

| Entity | Behavior |
| --- | --- |
| Climate | `Off` closes a commissioned valve at its closed endpoint. `Heat` uses a fixed setpoint. `Auto` follows the daily schedule. |
| Temperature and Humidity | Read-only readings from the SHT4x. The climate entity also shows the current temperature. |
| PID proportional, integral, and derivative gains | Editable gains in units of full-range valve demand per °C, per °C·second, and per °C/second, respectively. |
| Minimum and maximum encoder position | Endpoints of the usable range in raw AEAT counts from 0 to 1023. |
| Valve opening direction | `increasing` means the minimum endpoint is closed. `decreasing` means the maximum endpoint is closed. |
| Positive motor direction | Whether a positive motor velocity makes the valve encoder count `increasing` or `decreasing`. |
| Motor speed limit | Maximum motor shaft speed in rpm. Lower it to tune for quieter movement. The motor slows near the requested valve position. |
| Motor supply voltage and Drive max. voltage | Set the actual supply voltage and the maximum output of the motor speed controller. Defaults are 12 V supply and 2 V limit. Edit them in `Off`. |
| Calibrate motor and Confirm belt disconnected | Two-step motor alignment. The Motor calibration sensor displays the prompt and result. |
| Rotor position and rotor alignment direction | Read-only AS5600 counts and the direction from the saved motor alignment. |
| Schedule checkpoint 1–6 | Editable text such as `06:00 21.0` or `22:30 18.0`. Enter `disabled` to remove a checkpoint. |
| Valve position, target valve position, and controller status | Read-only feedback and diagnostics. Both positions are absolute encoder counts. |

The range runs in increasing count order from the minimum endpoint to the maximum endpoint, wrapping through zero if needed. For example, minimum `1000` and maximum `80` allow positions `1000…1023` and `0…80`. The endpoints must be distinct and at most 512 counts apart along that arc. The PID maps its demand onto the selected closed-to-open direction. The ESP32 checks that each target is inside the configured range.

In `Auto`, the service orders checkpoints by local time and interpolates between consecutive temperatures, including across midnight. A manual setpoint change in `Auto` holds until the next checkpoint. The service then resumes interpolation from that checkpoint. One checkpoint provides a constant daily target. With every slot disabled, `Auto` uses the fixed setpoint from `Heat`. The configured time zone controls the schedule. On daylight-saving changes, a repeated checkpoint runs at its first occurrence and a skipped checkpoint moves forward by the clock change.

The service starts in `Off` on its first run. It saves the mode, fixed setpoint, gains, limits, directions, motor speed and voltages, schedule, and current override to `settings.json` in its persistent state directory. Edit the endpoints, directions, and motor voltages in `Off`. Those edits and motor calibration pause valve motion until you select `Heat` or `Auto` with a valid range. For a commissioned valve, if the room sensor becomes unavailable while the ESP32 can still move the valve, the service requests closed. The ESP32 disables its motor drive after three seconds without a valid target command and latches motion faults until reset or successful motor calibration. USB or power loss can leave the valve where it stopped. The software needs a separate fail-close mechanism for installations where loss of power or control must close the valve.

[Home Assistant MQTT climate](https://www.home-assistant.io/integrations/climate.mqtt/) · [MQTT discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery)

## Wiring

Connect a Raspberry Pi 2 USB port to the ESP32-C3 board's native USB port with a USB data cable. The ESP32-C3 reads the AEAT valve encoder and sends the valve position to the Pi over USB serial.

### Raspberry Pi 2 room sensor

Place the SHT4x where it measures room air away from the Pi, motor, and valve. Connect the sensor to the Pi's 40-pin header.

| Pi physical pin | Pi signal | SHT4x connection |
| --- | --- | --- |
| 1 | 3.3 V | `VDD` or `VIN` on a breakout rated for 3.3 V |
| 3 | GPIO2 / I²C1 `SDA` | `SDA` |
| 5 | GPIO3 / I²C1 `SCL` | `SCL` |
| 6 | `GND` | `GND` |

The Pi has onboard pull-ups to 3.3 V on `SDA` and `SCL`. For the long sensor lead, route it away from the motor phase wires. [Raspberry Pi GPIO header](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#gpio-and-the-40-pin-header) · [Sensirion SHT4x datasheet](https://sensirion.com/resource/datasheet/sht4x)

The service reads address `0x44` on I²C bus 1 through the Linux `sht4x` driver. On Raspberry Pi OS, add the following to `boot/firmware/config.txt` on the Pi and reboot with the sensor connected. For PXE Fleet, use the same lines as client `boot_options`.

```ini
dtparam=i2c_arm=on,i2c_arm_baudrate=100000
dtoverlay=i2c-sensor,sht4x
```

The driver exposes `temp1_input` and `humidity1_input` under `sys/bus/i2c/devices/1-0044/hwmon/hwmon*` on the Pi. Check that the files report sensible values with the motor running. The readings are in millidegrees Celsius and thousandths of a percent relative humidity. [Raspberry Pi Device Tree configuration](https://www.raspberrypi.com/documentation/computers/configuration.html#dt-parameters) · [Linux SHT4x driver](https://docs.kernel.org/hwmon/sht4x.html)

### ESP32-C3 motor driver and rotor encoder

Use a DFRobot DRI0058 SimpleFOCmini 3-PWM driver and the FIT1035 motor. The FIT1035's AS5600 supplies rotor commutation feedback over the ESP32-C3's dedicated 400 kHz I²C bus.

| ESP32-C3 pin | Connection |
| --- | --- |
| GPIO10 | Driver `IN1` (PWM output). |
| GPIO20 | Driver `IN2` (PWM output). |
| GPIO21 | Driver `IN3` (PWM output). |
| GPIO3 | Driver `EN` (active-high output). |
| GPIO0 | AS5600 I²C `SDA` (address `0x36`). |
| GPIO1 | AS5600 I²C `SCL`. |
| 3.3 V | AS5600 power. Pull `SDA` and `SCL` up to this rail. |
| GND | Driver `GND` and AS5600 ground. |

Connect the FIT1035's three motor phases to `M1`, `M2`, and `M3` on the driver. Connect a separate, current-limited 12 V motor supply to driver `VCC` and `GND`.

The DRI0058 connects `EN` to the driver chip's internally pulled-down enable inputs. With GPIO3 wired directly to `EN`, the driver's pulldowns hold `EN` low while GPIO3 is high-impedance at reset. The firmware drives GPIO3 low as its first step. GPIO9 must be high for normal boot, which can assert a directly connected `EN` before the firmware starts. [DRI0058 schematic](https://dfimg.dfrobot.com/wiki/19354/DRI0058_simplefocmini-driver-board_schematics_V1.0.jpg) · [MS8313 datasheet](https://datasheet.lcsc.com/datasheet/pdf/547dcc9659e05f18134029041120218a.pdf?productCode=C231942#page=4) · [DRV8313 datasheet](https://www.ti.com/lit/ds/symlink/drv8313.pdf#page=3) · [ESP32-C3 boot modes and reset pin states](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32c3/schematic-checklist.html#strapping-pins)

GPIO20 and GPIO21 are UART0 RX and TX at reset. Use native USB on a board that leaves these pins free for the driver. GPIO21 can emit ROM boot messages before PWM takes over, while `EN` holds the driver disabled. [ESP32-C3 pin functions](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32c3/schematic-checklist.html#gpio)

### AEAT-6010-A06 valve encoder

Mount the AEAT-6010-A06 on the valve side of the belt. Wire its SSI signals through the Pololu 2595 level shifter. Match the AEAT pin numbers to the connector drawing. [Broadcom connector pinout](https://docs.broadcom.com/doc/AV02-0188EN#page=6)

| AEAT pin | Pololu 2595 high side | Pololu 2595 low side | ESP32-C3 or supply |
| --- | --- | --- | --- |
| 1 `VDD` | `HV` | — | Regulated 5 V to both `VDD` and `HV` |
| 2 `CSn` (chip select) | `H1` | `L1` | GPIO5 (output) |
| 3 `VSS` (ground) | — | — | ESP32-C3 `GND` and 5 V supply ground |
| 4 `CLK` (serial clock) | `H2` | `L2` | GPIO6 (output) |
| 5 `DO` (serial data) | `H3` | `L3` | GPIO7 (input) |

This wiring uses the GPIO5–GPIO7 pins that are also available for external JTAG. Use native USB for debugging. [ESP32-C3 pin functions](https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32c3/schematic-checklist.html#gpio)

Connect the Pololu `LV` pin to the ESP32-C3's 3.3 V rail. The Pololu 2595 has no ground pin. Keep the signal leads short. The Pololu's pull-ups hold `CSn` and `DO` high at idle. The firmware checks for the encoder's high-to-low transition at the start of a read. [Pololu 2595 wiring](https://www.pololu.com/product/2595) · [AEAT SSI timing](https://docs.broadcom.com/doc/AV02-0188EN#page=4)

DFRobot rates the FIT1035 at about 0.03 N·m. Check the valve's breakaway torque with the belt reduction and the configured motor voltage limit during commissioning.

[DFRobot FIT1035](https://wiki.dfrobot.com/fit1035/) · [DFRobot DRI0058](https://wiki.dfrobot.com/dri0058/) · [Broadcom AEAT-6010-A06 datasheet](https://docs.broadcom.com/doc/AV02-0188EN)

### Commission and flash the ESP32

Use a board with native ESP32-C3 USB. Install ESP-IDF 5.5 and activate its shell environment. The first build downloads SimpleFOC through the ESP-IDF Component Manager. [ESP-IDF setup guide](https://docs.espressif.com/projects/esp-idf/en/v5.5.4/esp32c3/get-started/index.html)

Set `PORT` to the board's native USB serial device and run this command from the repo root to build and flash the firmware.

```sh
(cd firmware && idf.py -B build/package -D SDKCONFIG=build/package/sdkconfig -p "$PORT" flash)
```

1. Connect the ESP32 to the Pi and use `Off` in Home Assistant. Set **Motor supply voltage** to the actual supply and verify **Drive max. voltage**. Press **Calibrate motor**.
2. When **Motor calibration** asks you to disconnect the belt, disconnect it before pressing **Confirm belt disconnected**. The confirmation expires after two minutes. The motor briefly rotates while SimpleFOC measures electrical zero and AS5600 orientation. Wait for the saved result before reconnecting the belt. Successful calibration replaces the alignment in ESP32 flash. Repeat the same two-button sequence whenever you need to realign the motor.
3. Switch off motor power and reconnect the belt while leaving the controller and encoders powered. Use **Valve position** to record the encoder counts at closed and at the maximum safe opening, accounting for rollover. With the belt attached, move the valve a short distance in the direction of increasing AEAT counts. Note the sign of the change in **Rotor position**, accounting for its own rollover. Multiply that sign by **Rotor alignment direction**. A result of +1 means the positive motor direction is `increasing`. A result of −1 means it is `decreasing`.
4. In `Off`, enter the measured endpoints and both directions. Manually position the valve within that range before powering the motor and enabling `Heat` or `Auto`. Confirm a small opening and closure on the bench.

Direct MQTT clients can publish `PRESS` to `pxe_thermostat/<device_id>/set/calibrate`, wait for the disconnect prompt on `pxe_thermostat/<device_id>/state/motor_calibration`, and then publish `PRESS` to `pxe_thermostat/<device_id>/set/confirm_calibration` after removing the belt.

The supply setting scales PWM. **Drive max. voltage** caps the speed controller's voltage command during normal motion and can be set up to the supply voltage. Start with the 2 V default and verify motor and driver heating before raising the limit. Alignment always uses the lower of 2 V and the configured limit. [SimpleFOC voltage mode](https://docs.simplefoc.com/voltage_torque_mode)

[SimpleFOC alignment and control](https://docs.simplefoc.com/foc_implementation) · [ESP32-C3 serial connections](https://docs.espressif.com/projects/esp-idf/en/latest/esp32c3/get-started/establish-serial-connection.html)

### Automatic firmware updates

The first flash installs the bootloader and two update slots as well as the
firmware. Motor alignment is saved during Home Assistant commissioning.

The Alpine bundle and Debian package include a generic ESP32-C3 application.
On USB connection, the thermostat service checks the reported firmware version
and installs the bundled image if it is newer and the valve controller is
commissioned and healthy. It tries once per service run. The valve motor is
disabled during the upload, and the valve can stay where it stopped. An
interrupted upload leaves the running image bootable. The ESP32 verifies the
new application's startup and rolls back if that check fails. Motor
calibration stays in the ESP32's NVS. The service log records the version
reported after reboot.
[ESP-IDF application update and rollback](https://docs.espressif.com/projects/esp-idf/en/release-v5.5/esp32c3/api-reference/system/ota.html)

## Deploy through PXE Fleet

1. **Select the Alpine application bundle.** The [Fleet example](deploy/fleet.yaml.example) uses the latest stable GitHub release. Fleet reads the uploaded asset's SHA-256 from release metadata and verifies the download. To use a pinned bundle, run `sh deploy/build-alpine-bundle.sh 0.1.0`, publish the resulting archive over HTTPS, and configure its URL and printed SHA-256.
2. **Configure the Fleet client.** Use the client example with your Pi 2 serial and reserved IP address. For Home Stack, add the client under `pxe_fleet.config.clients`. Enable Mosquitto and give the thermostat a dedicated MQTT account. Enable Home Assistant's MQTT integration with its own broker account.
3. **Configure the thermostat.** Copy [the configuration example](deploy/config.toml.example) to `private/<serial>/pxe-mqtt-thermostat/config.toml` under the controller's persistent storage. Give the private directory mode 0700 and the file mode 0600, owned by the controller's host account. Set the real broker credentials, time zone, and USB serial device. Use a stable `serial/by-id/…` device where available. Keep the controller reachable on TFTP, the Fleet control port (8099 by default), and the RAM image HTTPS port (8100 by default).
4. **Prepare the Pi 2 Fleet SD card.** Use PXE Fleet's Pi 2 retry loader and leave `sd_updates: true`. When preparing a new card, pass both sensor settings from `boot_options` as `--boot-option` arguments. Fleet writes an inactive slot when boot assets or options change, then uses tryboot to verify it. Kernel, initramfs, Alpine and thermostat releases come from the network.
5. **Check the running service.** Watch the Fleet rollout on the controller. Check the Pi's room readings, USB valve telemetry, and MQTT discovery before enabling Heat or Auto. On a console, OpenRC reports service status with `rc-service pxe-mqtt-thermostat status`. The RAM log is `run/fleet.log` relative to the Pi's root directory.

Alpine boots from a verified, compressed RAM image. The thermostat starts with private configuration and the last acknowledged snapshot of `settings.json`. It writes to tmpfs during control and Fleet synchronizes the latest state to the controller in the background. A loss of Home Stack after startup leaves local heating control running. Cold boot needs Fleet, and changes made while its state service is unreachable can be lost if the Pi reboots before they sync.

The Debian package builder is still available for Raspberry Pi OS deployments and local APT installations.

## Release publishing

The [release workflow](.github/workflows/release.yaml) runs tests and builds
`pxe-mqtt-thermostat-alpine.tar.gz` plus its SHA-256 file on stable tags such as
`v0.1.0`. Set the repository Actions variable `ENABLE_RELEASE_PUBLISHING` to
`true` when ready to publish. The job is skipped while the variable is unset.

The archive contains Python source, the OpenRC service, and the ESP32-C3
application. Activate ESP-IDF 5.5 before running either package builder
locally. Increment `firmware/version.txt` when releasing firmware changes.
Thermostat-only releases can keep the same firmware version. Fleet installs
Python and its dependencies for the target architecture. The published
archive is shared across architectures, and the Pi 2 deployment uses ARMv7.
Use a public release or a reachable HTTPS mirror for Fleet's downloads.

## Local development

Use Python 3.11 or newer. Install `requirements.txt` in a virtual environment. Copy the config example to `config.toml` inside a local state directory, configure the broker and serial device, and run:

```sh
python -m pxe_mqtt_thermostat --state-dir ./state
python -m unittest discover -s tests
```
