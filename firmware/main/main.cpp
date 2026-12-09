#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "driver/ledc.h"
#include "driver/usb_serial_jtag.h"
#include "esp_err.h"
#include "esp_rom_sys.h"
#include "esp_simplefoc.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#ifdef THERMOSTAT_HAS_CALIBRATION
#include "calibration.h"
#else
#include "calibration.example.h"
#endif

namespace {
constexpr int pwmA = 4;
constexpr int pwmB = 5;
constexpr int pwmC = 6;
constexpr gpio_num_t enablePin = GPIO_NUM_7;
constexpr gpio_num_t i2cSda = GPIO_NUM_0;
constexpr gpio_num_t i2cScl = GPIO_NUM_1;
constexpr gpio_num_t ssiCs = GPIO_NUM_10;
constexpr gpio_num_t ssiClock = GPIO_NUM_21;
constexpr gpio_num_t ssiData = GPIO_NUM_3;
constexpr uint32_t ssiPhaseDelayUs = 5;  // Allow the level shifter's pull-ups to settle.

constexpr float twoPi = 6.28318530718f;
constexpr float degreesToRadians = twoPi / 360.0f;
constexpr float maxValveSpeed = 30.0f;
constexpr float positionTolerance = 0.6f;
constexpr float travelTolerance = 2.0f;
constexpr uint32_t commandTimeoutMs = 3000;
constexpr uint32_t stallTimeoutMs = 4000;
constexpr int i2cTimeoutMs = 3;
constexpr int serialBufferSize = 256;

constexpr bool isSign(int value) {
    return value == -1 || value == 1;
}

static_assert(supplyVolts >= 7.4f && supplyVolts <= 16.0f, "Check the FIT1035 supply voltage");
static_assert(motorVoltageLimit > 0 && motorVoltageLimit <= supplyVolts, "Invalid motor voltage limit");
static_assert(!calibrated || (
    valveClosedCount >= 0 && valveClosedCount < 1024 &&
    isSign(valveOpeningCountSign) && isSign(motorOpeningSign) &&
    isSign(rotorDirection) && rotorElectricalZero >= 0 && rotorElectricalZero < twoPi &&
    valveTravelDeg >= 1 && valveTravelDeg <= 180 && motorToValveRatio > 0
), "Complete the mechanical and electrical calibration before enabling motion");

i2c_master_dev_handle_t rotorDevice;
i2c_master_dev_handle_t roomDevice;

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
    deviceConfig.device_address = 0x44;
    ESP_ERROR_CHECK(i2c_master_bus_add_device(bus, &deviceConfig, &roomDevice));
}

void initSerial() {
    usb_serial_jtag_driver_config_t config{};
    config.tx_buffer_size = serialBufferSize;
    config.rx_buffer_size = serialBufferSize;
    ESP_ERROR_CHECK(usb_serial_jtag_driver_install(&config));
}

uint32_t nowMs() {
    return static_cast<uint32_t>(esp_timer_get_time() / 1000);
}

class RotorEncoder : public Sensor {
public:
    using Sensor::init;
    bool healthy = false;
    bool failed = false;

private:
    float getSensorAngle() override {
        constexpr uint8_t statusRegister = 0x0b;  // STATUS, then the two RAW ANGLE bytes
        uint8_t data[3];
        healthy = i2c_master_transmit_receive(rotorDevice, &statusRegister, 1, data,
                                               sizeof(data), i2cTimeoutMs) == ESP_OK;
        if (!healthy) {
            failed = true;
            return -1;
        }
        healthy = (data[0] & 0x38) == 0x20;  // Magnet present, neither too weak nor too strong
        failed |= !healthy;
        return healthy ? (((data[1] & 0x0f) << 8) | data[2]) * (twoPi / 4096.0f) : -1;
    }
};

class RoomSensor {
public:
    float temperature = NAN;
    float humidity = NAN;

    void poll(uint32_t now) {
        if (now - started < (waiting ? 10u : 1000u)) {
            return;
        }
        if (!waiting) {
            started = now;
            constexpr uint8_t measure = 0xfd;
            waiting = i2c_master_transmit(roomDevice, &measure, 1, i2cTimeoutMs) == ESP_OK;
            if (!waiting) {
                temperature = humidity = NAN;
            }
            return;
        }

        waiting = false;
        uint8_t data[6];
        if (i2c_master_receive(roomDevice, data, sizeof(data), i2cTimeoutMs) != ESP_OK ||
            crc(data) != data[2] || crc(data + 3) != data[5]) {
            temperature = humidity = NAN;
            return;
        }
        temperature = -45.0f + 175.0f * ((data[0] << 8) | data[1]) / 65535.0f;
        humidity = std::clamp(-6.0f + 125.0f * ((data[3] << 8) | data[4]) / 65535.0f, 0.0f, 100.0f);
    }

private:
    uint32_t started = 0;
    bool waiting = false;

    static uint8_t crc(const uint8_t *bytes) {
        uint8_t result = 0xff;
        for (int i = 0; i < 2; ++i) {
            result ^= bytes[i];
            for (int bit = 0; bit < 8; ++bit) {
                result = (result & 0x80) ? ((result << 1) ^ 0x31) : (result << 1);
            }
        }
        return result;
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
    for (int i = 0; i < 10; ++i) {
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

float valveDegrees(int count) {
    int delta = (1024 + valveOpeningCountSign * (count - valveClosedCount)) % 1024;
    if (delta > 768) {
        delta -= 1024;
    }
    return delta * (360.0f / 1024.0f);
}

RotorEncoder rotor;
RoomSensor room;
BLDCDriver3PWM driver(pwmA, pwmB, pwmC, enablePin);
BLDCMotor motor(7);

const char *fault = nullptr;
bool motorReady = false;
uint32_t lastReport = 0;
uint32_t lastValveRead = 0;
float position = NAN;
float rotorSpeed = 0;
int rawCount = -1;
bool commandActive = false;
uint32_t lastCommand = 0;
uint32_t progressAt = 0;
float target = 0;
float speedLimit = 1;
float progressPosition = 0;
int movementDirection = 0;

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

bool initMotor(bool align) {
    rotor.failed = false;
    rotor.init();
    if (rotor.failed) {
        trip("rotor_fault");
        return false;
    }
    driver.voltage_power_supply = supplyVolts;
    driver.voltage_limit = supplyVolts;
    // The ESP32-C3 SimpleFOC port uses LEDC timer 0 with a fixed default frequency.
    if (!driver.init() || ledc_set_freq(LEDC_LOW_SPEED_MODE, LEDC_TIMER_0, 25000) != ESP_OK) {
        trip("driver_fault");
        return false;
    }
    motor.linkDriver(&driver);
    motor.linkSensor(&rotor);
    motor.controller = MotionControlType::velocity;
    motor.voltage_limit = motorVoltageLimit;
    motor.voltage_sensor_align = motorVoltageLimit;
    motor.velocity_limit = maxValveSpeed * degreesToRadians * motorToValveRatio;
    motor.PID_velocity.P = 0.5f;
    motor.PID_velocity.I = 2.0f;
    motor.PID_velocity.output_ramp = 10.0f;
    motor.LPF_velocity.Tf = 0.08f;
    if (!align) {
        motor.zero_electric_angle = rotorElectricalZero;
        motor.sensor_direction = rotorDirection > 0 ? Direction::CW : Direction::CCW;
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

bool parseNumber(const char *token, float &value) {
    if (token == nullptr) {
        return false;
    }
    char *end;
    value = strtof(token, &end);
    return end != token && *end == '\0' && std::isfinite(value);
}

void command(char *line, uint32_t now) {
    if (fault) {
        return;
    }
    if (!calibrated) {
        if (!motorReady && strcmp(line, "V1 CALIBRATE") == 0) {
            motorReady = initMotor(true);
            if (motorReady) {
                char frame[48];
                int length = snprintf(frame, sizeof(frame), "# FOC zero=%.7f direction=%d\n",
                                      motor.zero_electric_angle, static_cast<int>(motor.sensor_direction));
                if (length > 0 && length < static_cast<int>(sizeof(frame))) {
                    usb_serial_jtag_write_bytes(frame, length, 0);
                }
            }
        }
        return;
    }
    if (!motorReady) {
        return;
    }
    char *cursor;
    const char *version = strtok_r(line, " ", &cursor);
    const char *verb = strtok_r(nullptr, " ", &cursor);
    if (!version || !verb || strcmp(version, "V1") || strcmp(verb, "TARGET")) {
        return;
    }
    float angle, speed;
    if (!parseNumber(strtok_r(nullptr, " ", &cursor), angle) ||
        !parseNumber(strtok_r(nullptr, " ", &cursor), speed) ||
        strtok_r(nullptr, " ", &cursor) || angle < 0 || angle > valveTravelDeg + 0.0051f ||
        speed < 1 || speed > maxValveSpeed) {
        return;
    }
    target = std::min(angle, valveTravelDeg);
    speedLimit = speed;
    lastCommand = now;
    commandActive = true;
}

void readCommands(uint32_t now) {
    static char line[80];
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
    float error = target - position;
    const float tolerance = target == 0 ? 0.18f : positionTolerance;
    if (std::fabs(error) <= tolerance) {
        stopMotor();
        return;
    }

    int direction = error > 0 ? 1 : -1;
    float progress = (position - progressPosition) * direction;
    if (direction != movementDirection || progress >= 0.7f) {
        movementDirection = direction;
        progressAt = now;
        progressPosition = position;
    } else if (progress < -1.3f) {
        trip("direction_fault");
        return;
    } else if (now - progressAt >= stallTimeoutMs) {
        trip("stalled");
        return;
    }
    float degreesPerSecond = std::clamp(2.0f * std::fabs(error), 1.0f, speedLimit);
    rotorSpeed = direction * motorOpeningSign * degreesPerSecond * degreesToRadians * motorToValveRatio;
    if (!motor.enabled) {
        motor.enable();
    }
}

void observeValve() {
    rawCount = readValveCount();
    position = calibrated && rawCount >= 0 ? valveDegrees(rawCount) : NAN;
    if (!calibrated || fault) {
        return;
    }
    if (!std::isfinite(position)) {
        trip("valve_encoder");
    } else if (position < -travelTolerance || position > valveTravelDeg + travelTolerance) {
        trip("range_fault");
    } else if (motorReady) {
        adjustValve(nowMs());
    }
}

void encodeReading(char (&buffer)[20], float value) {
    if (std::isfinite(value)) {
        snprintf(buffer, sizeof(buffer), "%.2f", value);
    } else {
        strcpy(buffer, "-");
    }
}

void report() {
    char temp[20], humidity[20], angle[20], travel[20];
    encodeReading(temp, room.temperature);
    encodeReading(humidity, room.humidity);
    encodeReading(angle, position);
    encodeReading(travel, calibrated ? valveTravelDeg : NAN);
    const char *status = !calibrated ? "uncalibrated" :
                         !commandActive ? "watchdog" :
                         motor.enabled ? "moving" : "ready";
    char frame[120];
    int length = snprintf(frame, sizeof(frame), "V1 STATE %s %s %s %s %s\n",
                          temp, humidity, angle, travel, fault ? fault : status);
    if (length > 0 && length < static_cast<int>(sizeof(frame))) {
        usb_serial_jtag_write_bytes(frame, length, 0);
    }
    if (!calibrated) {
        rotor.update();
        length = snprintf(frame, sizeof(frame), "# ENCODERS valve=%d rotor_rad=%.4f\n", rawCount,
                          rotor.healthy ? rotor.getMechanicalAngle() : NAN);
        if (length > 0 && length < static_cast<int>(sizeof(frame))) {
            usb_serial_jtag_write_bytes(frame, length, 0);
        }
    }
}

void controlStep() {
    uint32_t now = nowMs();
    readCommands(now);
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
    room.poll(now);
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
    configureOutput(ssiCs, 1);
    configureOutput(ssiClock, 1);
    ESP_ERROR_CHECK(gpio_set_direction(ssiData, GPIO_MODE_INPUT));
    initI2c();
    initSerial();

    vTaskDelay(pdMS_TO_TICKS(60));  // AEAT-6010 power-up time
    observeValve();
    if (calibrated) {
        if (!fault) {
            motorReady = initMotor(false);
        }
        ESP_ERROR_CHECK(esp_task_wdt_add(nullptr));
    }

    while (true) {
        controlStep();
        if (calibrated) {
            esp_task_wdt_reset();
        }
        vTaskDelay(1);
    }
}
