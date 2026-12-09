idf_component_register(SRCS "main.cpp"
                       PRIV_INCLUDE_DIRS "../include"
                       PRIV_REQUIRES esp_driver_gpio esp_driver_i2c esp_driver_ledc
                                     esp_driver_usb_serial_jtag esp_timer)

# Rebuild when the optional local calibration header is added or removed.
file(GLOB calibration_header CONFIGURE_DEPENDS "../include/calibration.h")
if(calibration_header)
    target_compile_definitions(${COMPONENT_LIB} PRIVATE THERMOSTAT_HAS_CALIBRATION)
endif()
