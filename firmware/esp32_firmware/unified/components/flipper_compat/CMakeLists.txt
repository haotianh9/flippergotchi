idf_component_register(SRCS "flipper_compat.c"
                       INCLUDE_DIRS "include"
                       REQUIRES radio_hal wifi_rx sdr_rx dsp esp_rom esp_timer esp_wifi freertos)
