idf_component_register(SRCS "radio_kernel.c"
                       INCLUDE_DIRS "include"
                       REQUIRES radio_hal observation freertos esp_timer)
