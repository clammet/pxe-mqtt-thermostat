#pragma once

#include "esp_err.h"

#include <cstdint>

struct Calibration {
    float rotorElectricalZero;
    int32_t rotorDirection;
};

esp_err_t loadCalibration(Calibration &calibration, bool &calibrated);
esp_err_t saveCalibration(const Calibration &calibration);
