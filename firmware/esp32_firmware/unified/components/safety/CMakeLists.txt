idf_component_register(SRCS "fg_tx_gate.c" "fg_tx_power.c"
                       INCLUDE_DIRS "include"
                       REQUIRES esp_timer freertos esp_wifi bt)
