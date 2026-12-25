idf_component_register(SRCS "radio_hal.c"
                       INCLUDE_DIRS "include"
                       REQUIRES freertos heap esp_timer esp_psram soc)
