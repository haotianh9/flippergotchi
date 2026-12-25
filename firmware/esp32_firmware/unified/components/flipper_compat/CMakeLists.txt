idf_component_register(SRCS "flipper_compat.c"
                       INCLUDE_DIRS "include"
                       REQUIRES radio_hal safety wifi_rx sdr_rx ble_rx dsp observation esp_rom esp_timer esp_wifi freertos)
