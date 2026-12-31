idf_component_register(SRCS "fg_tx_gate.c" "fg_tx_power.c" "fg_fault_diag.c"
                       INCLUDE_DIRS "include"
                       REQUIRES esp_timer esp_system esp_rom freertos esp_wifi bt radio_hal
                       PRIV_REQUIRES xtensa)

target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=esp_panic_handler")
