idf_component_register(SRCS "main.cpp" "calibration.cpp" "firmware_update.cpp"
                       PRIV_REQUIRES esp_driver_gpio esp_driver_i2c esp_driver_ledc
                                     esp_driver_usb_serial_jtag esp_timer app_update nvs_flash)
