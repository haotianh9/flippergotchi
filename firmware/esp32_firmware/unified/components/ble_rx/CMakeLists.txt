idf_component_register(SRCS "ble_rx.c"
                       INCLUDE_DIRS "include"
                       REQUIRES radio_hal esp_timer freertos bt)
