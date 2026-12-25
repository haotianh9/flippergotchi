idf_component_register(SRCS "ble_rx.c"
                       INCLUDE_DIRS "include"
                       REQUIRES radio_hal safety esp_timer freertos bt)
