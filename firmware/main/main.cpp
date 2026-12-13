#include "calibration_store.h"
#include "firmware_update.h"
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/ledc.h"
#include "driver/usb_serial_jtag.h"
#include "esp_app_desc.h"
#include "esp_err.h"
#include "esp_rom_sys.h"
#include "esp_simplefoc.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include <algorithm>
#include <cerrno>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>

namespace {
constexpr int pwmA = 10;
constexpr int pwmB = 20;
constexpr int pwmC = 21;
constexpr gpio_num_t enablePin = GPIO_NUM_3;
constexpr gpio_num_t i2cSda = GPIO_NUM_0;
constexpr gpio_num_t i2cScl = GPIO_NUM_1;
constexpr gpio_num_t ssiCs = GPIO_NUM_5;
constexpr gpio_num_t ssiClock = GPIO_NUM_6;
constexpr gpio_num_t ssiData = GPIO_NUM_7;
constexpr uint32_t ssiPhaseDelayUs = 5;  // Allow the level shifter's pull-ups to settle.

constexpr float twoPi = 6.28318530718f;
constexpr int encoderBits = 10;
constexpr int encoderCounts = 1 << encoderBits;
constexpr float rpmToRadiansPerSecond = twoPi / 60;
constexpr float maxMotorRpm = 100.0f;
constexpr float defaultSupply = 12.0f;
constexpr float alignmentVoltageCap = 2.0f;
constexpr int travelTolerance = 6;
constexpr uint32_t commandTimeoutMs = 3000;
constexpr uint32_t stallTimeoutMs = 4000;
constexpr int i2cTimeoutMs = 3;
constexpr int serialBufferSize = 256;

Calibration calibration{};
bool calibrated = false;
FirmwareUpdate firmwareUpdate;

i2c_master_dev_handle_t rotorDevice;

void initI2c() {
    i2c_master_bus_config_t busConfig{};
    busConfig.i2c_port = I2C_NUM_0;
    busConfig.sda_io_num = i2cSda;
    busConfig.scl_io_num = i2cScl;
    busConfig.clk_source = I2C_CLK_SRC_DEFAULT;
    busConfig.glitch_ignore_cnt = 7;

    i2c_master_bus_handle_t bus;
    ESP_ERROR_CHECK(i2c_new_master_bus(&busConfig, &bus));

    i2c_device_config_t deviceConfig{};
    deviceConfig.dev_addr_length = I2C_ADDR_BIT_LEN_7;
    deviceConfig.scl_speed_hz = 400000;
    deviceConfig.device_address = 0x36;
    ESP_ERROR_CHECK(i2c_master_bus_add_device(bus, &deviceConfig, &rotorDevice));
}

void initSerial() {
    usb_serial_jtag_driver_config_t config{};
    config.tx_buffer_size = serialBufferSize;
    config.rx_buffer_size = 2 * (firmwareChunkSize + 64);
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
}

uint32_t nowMs() {
    return static_cast<uint32_t>(esp_timer_get_time() / 1000);
}

class RotorEncoder : public Sensor {
public:
    using Sensor::init;
    int count = -1;
    bool failed = false;
    bool aligning = false;

private:
    float getSensorAngle() override {
        if (aligning && failed) {
            return -1;
        }
        constexpr uint8_t statusRegister = 0x0b;  // STATUS, then the two RAW ANGLE bytes
        uint8_t data[3];
        if (i2c_master_transmit_receive(rotorDevice, &statusRegister, 1, data, sizeof(data), i2cTimeoutMs) != ESP_OK ||
            (data[0] & 0x38) != 0x20) {  // Magnet present, neither too weak nor too strong.
            if (aligning) {
                gpio_set_level(enablePin, 0);
            }
            failed = true;
            count = -1;
            return -1;
        }
        count = ((data[1] & 0x0f) << 8) | data[2];
        return count * (twoPi / 4096.0f);
    }
};

// The AEAT-6010 timing diagram shows DO high after CSn falls, then low
// on the first falling clock edge before any position bits are sent.
int readValveCount() {
    gpio_set_level(ssiCs, 0);
    esp_rom_delay_us(ssiPhaseDelayUs);
    const bool activeHigh = gpio_get_level(ssiData) == 1;
    bool startLow = false;
    int count = 0;
    for (int i = 0; i < encoderBits; ++i) {
        gpio_set_level(ssiClock, 0);
        esp_rom_delay_us(ssiPhaseDelayUs);
        if (i == 0) {
            startLow = gpio_get_level(ssiData) == 0;
        }
        gpio_set_level(ssiClock, 1);
        esp_rom_delay_us(ssiPhaseDelayUs);
        count = (count << 1) | gpio_get_level(ssiData);
    }
    gpio_set_level(ssiCs, 1);
    return activeHigh && startLow ? count : -1;
}

struct DriveRange {
    int minimum = 0;
    int maximum = 0;
    int motorSign = 0;

    int offset(int count) const {
        return (encoderCounts + count - minimum) % encoderCounts;
    }

    int travel() const { return offset(maximum); }

    bool valid() const {
        return minimum >= 0 && minimum < encoderCounts && maximum >= 0 && maximum < encoderCounts &&
               travel() > 0 && travel() <= encoderCounts / 2 && (motorSign == 1 || motorSign == -1);
    }

    bool operator==(const DriveRange &) const = default;
};

RotorEncoder rotor;
BLDCDriver3PWM driver(pwmA, pwmB, pwmC, enablePin);
BLDCMotor motor(7);

const char *fault = nullptr;
bool motorReady = false;
uint32_t lastReport = 0;
uint32_t lastValveRead = 0;
float rotorSpeed = 0;
int rawCount = -1;
bool commandActive = false;
uint32_t lastCommand = 0;
uint32_t progressAt = 0;
DriveRange driveRange;
int targetOffset = 0;
float motorRpmLimit = 1;
int progressPosition = 0;
int movementDirection = 0;
int calibrationRequest = 0;
const char *calibrationResult = "none";

void stopMotor() {
    if (motor.enabled) {
        motor.disable();
    }
    motor.current_sp = 0;
    movementDirection = 0;
    rotorSpeed = 0;
}

void trip(const char *reason) {
    fault = reason;
    commandActive = false;
    stopMotor();
}

void setMotorPower(float supply, float limit) {
    driver.voltage_power_supply = supply;
    driver.voltage_limit = supply;
    motor.updateVoltageLimit(limit);
}

bool initMotor(bool align, float supply, float limit) {
    rotor.failed = false;
    rotor.init();
    if (rotor.failed) {
        trip("rotor_fault");
        return false;
    }
    setMotorPower(supply, limit);
    // The ESP32-C3 SimpleFOC port uses LEDC timer 0 with a fixed default frequency.
    if (!driver.initialized &&
        (!driver.init() || ledc_set_freq(LEDC_LOW_SPEED_MODE, LEDC_TIMER_0, 25000) != ESP_OK)) {
        driver.initialized = false;
        trip("driver_fault");
        return false;
    }
    motor.linkDriver(&driver);
    motor.linkSensor(&rotor);
    motor.controller = MotionControlType::velocity;
    motor.voltage_sensor_align = std::min(limit, alignmentVoltageCap);
    motor.velocity_limit = maxMotorRpm * rpmToRadiansPerSecond;
    motor.PID_velocity.P = 0.5f;
    motor.PID_velocity.I = 2.0f;
    motor.PID_velocity.output_ramp = 10.0f;
    motor.LPF_velocity.Tf = 0.08f;
    if (align) {
        motor.zero_electric_angle = NOT_SET;
        motor.sensor_direction = Direction::UNKNOWN;
    } else {
        motor.zero_electric_angle = calibration.rotorElectricalZero;
        motor.sensor_direction = calibration.rotorDirection > 0 ? Direction::CW : Direction::CCW;
    }

    const bool initialized = motor.init() && motor.initFOC();
    stopMotor();
    if (rotor.failed) {
        trip("rotor_fault");
        return false;
    }
    if (!initialized || (align && !motor.pp_check_result)) {
        trip("driver_fault");
        return false;
    }
    return true;
}

void calibrateMotor(int request, float supply, float limit) {
    if (request == calibrationRequest) {
        return;
    }
    calibrationRequest = request;
    calibrationResult = "failed";
    if (commandActive) {
        return;
    }
    stopMotor();
    fault = nullptr;
    esp_task_wdt_reset();
    rotor.aligning = true;
    motorReady = initMotor(true, supply, limit);
    rotor.aligning = false;
    if (!motorReady) {
        return;
    }
    const Calibration measured{motor.zero_electric_angle, static_cast<int32_t>(motor.sensor_direction)};
    if (saveCalibration(measured) != ESP_OK) {
        motorReady = false;
        trip("calibration_fault");
        return;
    }
    calibration = measured;
    calibrated = true;
    calibrationResult = "saved";
}

bool parseNumber(const char *token, float &value) {
    if (token == nullptr) {
        return false;
    }
    char *end;
    value = strtof(token, &end);
    return end != token && *end == '\0' && std::isfinite(value);
}

bool parseInteger(const char *token, int &value) {
    if (token == nullptr) {
        return false;
    }
    char *end;
    errno = 0;
    const long parsed = strtol(token, &end, 10);
    if (end == token || *end != '\0' || errno == ERANGE ||
        parsed < std::numeric_limits<int>::min() || parsed > std::numeric_limits<int>::max()) {
        return false;
    }
    value = static_cast<int>(parsed);
    return true;
}

bool readMotorPower(char *&cursor, float &supply, float &limit) {
    return parseNumber(strtok_r(nullptr, " ", &cursor), supply) &&
           parseNumber(strtok_r(nullptr, " ", &cursor), limit) &&
           supply >= 7.4f && supply <= 16.0f && limit >= 0.1f && limit <= supply &&
           strtok_r(nullptr, " ", &cursor) == nullptr;
}

void command(char *line, uint32_t now) {
    if (strncmp(line, "V1 OTA ", 7) == 0) {
        const bool allowed = calibrated && motorReady && !fault;
        if (allowed && strncmp(line + 7, "BEGIN ", 6) == 0) {
            commandActive = false;
            stopMotor();
        }
        firmwareUpdate.command(line + 7, now, allowed);
        return;
    }
    if (firmwareUpdate.active()) {
        return;
    }
    if (strcmp(line, "V1 STOP") == 0) {
        commandActive = false;
        stopMotor();
        return;
    }
    char *cursor;
    const char *version = strtok_r(line, " ", &cursor);
    const char *verb = strtok_r(nullptr, " ", &cursor);
    if (!version || !verb || strcmp(version, "V1")) {
        return;
    }
    float supply, limit;
    if (strcmp(verb, "CALIBRATE") == 0) {
        int request;
        if (parseInteger(strtok_r(nullptr, " ", &cursor), request) && request > 0 &&
            readMotorPower(cursor, supply, limit)) {
            calibrateMotor(request, supply, limit);
        }
        return;
    }
    if (strcmp(verb, "TARGET") || !calibrated || !motorReady || fault) {
        return;
    }
    int count;
    float speed;
    DriveRange requested;
    if (!parseInteger(strtok_r(nullptr, " ", &cursor), count) ||
        !parseNumber(strtok_r(nullptr, " ", &cursor), speed) ||
        !parseInteger(strtok_r(nullptr, " ", &cursor), requested.minimum) ||
        !parseInteger(strtok_r(nullptr, " ", &cursor), requested.maximum) ||
        !parseInteger(strtok_r(nullptr, " ", &cursor), requested.motorSign) ||
        !readMotorPower(cursor, supply, limit) ||
        !requested.valid() || count < 0 || count >= encoderCounts || requested.offset(count) > requested.travel() ||
        speed < 1 || speed > maxMotorRpm) {
        return;
    }
    if (driver.voltage_power_supply != supply || motor.voltage_limit != limit) {
        stopMotor();
        setMotorPower(supply, limit);
    }
    if (driveRange != requested) {
        stopMotor();
        driveRange = requested;
    }
    targetOffset = driveRange.offset(count);
    motorRpmLimit = speed;
    lastCommand = now;
    commandActive = true;
}

void readCommands(uint32_t now) {
    static char line[2 * firmwareChunkSize + sizeof("V1 OTA DATA ")];
    static size_t length = 0;
    static bool discard = false;
    char incoming[128];
    const int count = usb_serial_jtag_read_bytes(incoming, sizeof(incoming), 0);
    for (int i = 0; i < count; ++i) {
        char byte = incoming[i];
        if (byte == '\n' || byte == '\r') {
            if (!discard && length != 0) {
                line[length] = '\0';
                command(line, now);
            }
            length = 0;
            discard = false;
        } else if (!discard) {
            if (byte == 0 || length >= sizeof(line) - 1) {
                discard = true;
            } else {
                line[length++] = byte;
            }
        }
    }
}

void adjustValve(uint32_t now) {
    if (!commandActive || now - lastCommand >= commandTimeoutMs) {
        commandActive = false;
        stopMotor();
        return;
    }
    int position = driveRange.offset(rawCount);
    if (position >= encoderCounts - travelTolerance) {
        position -= encoderCounts;
    }
    if (position > driveRange.travel() + travelTolerance) {
        trip("range_fault");
        return;
    }
    const int error = targetOffset - position;
    const bool endpoint = targetOffset == 0 || targetOffset == driveRange.travel();
    if (std::abs(error) <= (endpoint ? 0 : 1)) {
        stopMotor();
        return;
    }

    int direction = error > 0 ? 1 : -1;
    int progress = (position - progressPosition) * direction;
    if (direction != movementDirection || progress >= 2) {
        movementDirection = direction;
        progressAt = now;
        progressPosition = position;
    } else if (progress <= -4) {
        trip("direction_fault");
        return;
    } else if (now - progressAt >= stallTimeoutMs) {
        trip("stalled");
        return;
    }
    float motorRpm = std::clamp(2.0f * std::abs(error), 1.0f, motorRpmLimit);
    rotorSpeed = direction * driveRange.motorSign * motorRpm * rpmToRadiansPerSecond;
    if (!motor.enabled) {
        motor.enable();
    }
}

void observeValve() {
    rawCount = readValveCount();
    if (!calibrated || fault) {
        return;
    }
    if (rawCount < 0) {
        trip("valve_encoder");
    } else if (motorReady) {
        adjustValve(nowMs());
    }
}

void report() {
    if (!motorReady || fault) {
        rotor.update();
    }
    char count[8] = "-";
    if (rawCount >= 0 && rawCount < encoderCounts) {
        snprintf(count, sizeof(count), "%d", rawCount);
    }
    const char *status = !calibrated ? "uncalibrated" :
                         !commandActive ? "watchdog" :
                         motor.enabled ? "moving" : "ready";
    char frame[120];
    const int rotorDirection = calibrated ? static_cast<int>(calibration.rotorDirection) : 0;
    int length = snprintf(frame, sizeof(frame), "V1 STATE %s %s %s %d %d %d %s\n",
                          count, fault ? fault : status, esp_app_get_description()->version, rotor.count,
                          rotorDirection, calibrationRequest, calibrationResult);
    if (length > 0 && length < static_cast<int>(sizeof(frame))) {
        usb_serial_jtag_write_bytes(frame, length, 0);
    }
}

void controlStep() {
    uint32_t now = nowMs();
    firmwareUpdate.expire(now);
    readCommands(now);
    if (firmwareUpdate.active()) {
        return;
    }
    if (now - lastValveRead >= 10) {
        lastValveRead = now;
        observeValve();
    }
    if (calibrated && motorReady && !fault) {
        motor.loopFOC();
        if (rotor.failed) {
            trip("rotor_fault");
        } else {
            motor.move(rotorSpeed);
        }
    }
    if (now - lastReport >= 500) {
        lastReport = now;
        report();
    }
}

void configureOutput(gpio_num_t pin, int level) {
    ESP_ERROR_CHECK(gpio_set_level(pin, level));
    gpio_config_t config{};
    config.pin_bit_mask = 1ULL << pin;
    config.mode = GPIO_MODE_OUTPUT;
    ESP_ERROR_CHECK(gpio_config(&config));
}
}  // namespace

extern "C" void app_main() {
    configureOutput(enablePin, 0);
    if (loadCalibration(calibration, calibrated) != ESP_OK) {
        fault = "calibration_fault";
    }
    configureOutput(ssiCs, 1);
    configureOutput(ssiClock, 1);
    ESP_ERROR_CHECK(gpio_set_direction(ssiData, GPIO_MODE_INPUT));
    initI2c();
    initSerial();

    vTaskDelay(pdMS_TO_TICKS(60));  // AEAT-6010 power-up time
    observeValve();
    if (calibrated && !fault) {
        motorReady = initMotor(false, defaultSupply, alignmentVoltageCap);
    }
    confirmFirmware(calibrated && motorReady && !fault);
    ESP_ERROR_CHECK(esp_task_wdt_add(nullptr));

    while (true) {
        controlStep();
        esp_task_wdt_reset();
        vTaskDelay(1);
    }
}
