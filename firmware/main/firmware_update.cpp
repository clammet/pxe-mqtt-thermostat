#include "firmware_update.h"

#include "driver/usb_serial_jtag.h"
#include "esp_app_desc.h"
#include "esp_system.h"
#include "sdkconfig.h"

#include <cstdio>
#include <cstring>

#if !CONFIG_PARTITION_TABLE_TWO_OTA || !CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE
#error "Firmware updates require the two-slot partition table and bootloader rollback"
#endif

namespace {
int hexDigit(char digit) {
    if (digit >= '0' && digit <= '9') {
        return digit - '0';
    }
    if (digit >= 'a' && digit <= 'f') {
        return digit - 'a' + 10;
    }
    return -1;
}
}

bool FirmwareUpdate::begin(const char *arguments) {
    unsigned size;
    char extra;
    const esp_partition_t *slot = esp_ota_get_next_update_partition(nullptr);
    if (sscanf(arguments, "%u %31s %c", &size, version, &extra) != 2 ||
        !slot || size == 0 || size > slot->size ||
        esp_ota_begin(slot, OTA_WITH_SEQUENTIAL_WRITES, &handle) != ESP_OK) {
        return false;
    }
    partition = slot;
    remaining = size;
    return true;
}

bool FirmwareUpdate::write(const char *hex) {
    const size_t length = strlen(hex);
    const size_t size = length / 2;
    uint8_t chunk[firmwareChunkSize];
    if (length % 2 || size == 0 || size > sizeof(chunk) || size > remaining) {
        return false;
    }
    for (size_t i = 0; i < size; ++i) {
        const int high = hexDigit(hex[2 * i]);
        const int low = hexDigit(hex[2 * i + 1]);
        if (high < 0 || low < 0) {
            return false;
        }
        chunk[i] = (high << 4) | low;
    }
    if (esp_ota_write(handle, chunk, size) != ESP_OK) {
        return false;
    }
    remaining -= size;
    return true;
}

bool FirmwareUpdate::finish() {
    if (remaining != 0) {
        return false;
    }
    const esp_partition_t *slot = partition;
    partition = nullptr;  // esp_ota_end releases the handle even on failure.
    esp_app_desc_t image;
    return esp_ota_end(handle) == ESP_OK &&
           esp_ota_get_partition_description(slot, &image) == ESP_OK &&
           strncmp(image.project_name, esp_app_get_description()->project_name,
                   sizeof(image.project_name)) == 0 &&
           strncmp(image.version, version, sizeof(image.version)) == 0 &&
           esp_ota_set_boot_partition(slot) == ESP_OK;
}

void FirmwareUpdate::abort() {
    if (active()) {
        esp_ota_abort(handle);
        partition = nullptr;
    }
}

void FirmwareUpdate::expire(uint32_t now) {
    if (active() && now - lastCommand >= 5000) {
        abort();
    }
}

void FirmwareUpdate::command(const char *line, uint32_t now, bool allowed) {
    bool ok = false;
    bool reboot = false;
    if (allowed && !active() && strncmp(line, "BEGIN ", 6) == 0) {
        ok = begin(line + 6);
    } else if (allowed && active() && strncmp(line, "DATA ", 5) == 0) {
        ok = write(line + 5);
    } else if (allowed && active() && strcmp(line, "END") == 0) {
        ok = reboot = finish();
    }
    if (!ok) {
        abort();
    }
    lastCommand = now;
    const char *reply = ok ? "V1 OTA OK\n" : "V1 OTA ERROR\n";
    usb_serial_jtag_write_bytes(reply, strlen(reply), pdMS_TO_TICKS(100));
    if (reboot) {
        usb_serial_jtag_wait_tx_done(pdMS_TO_TICKS(100));
        esp_restart();
    }
}

void confirmFirmware(bool healthy) {
    esp_ota_img_states_t state;
    if (esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK &&
        state == ESP_OTA_IMG_PENDING_VERIFY) {
        if (healthy && esp_ota_mark_app_valid_cancel_rollback() == ESP_OK) {
            return;
        }
        ESP_ERROR_CHECK(esp_ota_mark_app_invalid_rollback_and_reboot());
    }
}
