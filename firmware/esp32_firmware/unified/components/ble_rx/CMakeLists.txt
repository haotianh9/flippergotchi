idf_component_register(SRCS "ble_rx.c" "ble_gatt.c"
                       INCLUDE_DIRS "include"
                       REQUIRES radio_hal safety esp_timer esp_rom freertos bt)
