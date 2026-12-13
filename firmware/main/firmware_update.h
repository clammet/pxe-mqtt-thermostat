#pragma once

#include "esp_ota_ops.h"

#include <cstddef>
#include <cstdint>

// One line and one acknowledgement at a time over the existing USB link.
constexpr size_t firmwareChunkSize = 512;

class FirmwareUpdate {
public:
    bool active() const { return partition != nullptr; }
    void command(const char *line, uint32_t now, bool allowed);
    void expire(uint32_t now);

private:
    bool begin(const char *arguments);
    bool write(const char *hex);
    bool finish();
    void abort();

    const esp_partition_t *partition = nullptr;
    esp_ota_handle_t handle = 0;
    size_t remaining = 0;
    uint32_t lastCommand = 0;
    char version[sizeof(esp_app_desc_t::version)]{};
};

void confirmFirmware(bool healthy);
