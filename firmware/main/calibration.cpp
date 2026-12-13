#include "calibration_store.h"
#include "nvs.h"
#include "nvs_flash.h"

namespace {
constexpr char calibrationNamespace[] = "thermostat";
constexpr char calibrationKey[] = "motor-alignment";

bool validCalibration(const Calibration &calibration) {
    return (calibration.rotorDirection == -1 || calibration.rotorDirection == 1) &&
           calibration.rotorElectricalZero >= 0 && calibration.rotorElectricalZero < 6.28318530718f;
}
}

esp_err_t loadCalibration(Calibration &calibration, bool &calibrated) {
    calibrated = false;
    esp_err_t result = nvs_flash_init();
    if (result != ESP_OK) {
        return result;
    }
    nvs_handle_t store;
    result = nvs_open(calibrationNamespace, NVS_READONLY, &store);
    if (result == ESP_ERR_NVS_NOT_FOUND) {
        return ESP_OK;
    }
    if (result != ESP_OK) {
        return result;
    }
    Calibration stored{};
    size_t size = sizeof(stored);
    result = nvs_get_blob(store, calibrationKey, &stored, &size);
    nvs_close(store);
    if (result == ESP_ERR_NVS_NOT_FOUND) {
        return ESP_OK;
    }
    if (result != ESP_OK) {
        return result;
    }
    if (size != sizeof(stored) || !validCalibration(stored)) {
        return ESP_ERR_INVALID_STATE;
    }
    calibration = stored;
    calibrated = true;
    return ESP_OK;
}

esp_err_t saveCalibration(const Calibration &calibration) {
    if (!validCalibration(calibration)) {
        return ESP_ERR_INVALID_ARG;
    }
    nvs_handle_t store;
    esp_err_t result = nvs_open(calibrationNamespace, NVS_READWRITE, &store);
    if (result != ESP_OK) {
        return result;
    }
    result = nvs_set_blob(store, calibrationKey, &calibration, sizeof(calibration));
    if (result == ESP_OK) {
        result = nvs_commit(store);
    }
    nvs_close(store);
    return result;
}
