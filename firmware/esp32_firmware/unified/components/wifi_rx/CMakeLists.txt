idf_component_register(SRCS "wifi_rx.c"
                       INCLUDE_DIRS "include"
                       REQUIRES radio_hal safety esp_wifi esp_event esp_netif lwip esp_rom esp_timer freertos mbedtls)

target_link_libraries(${COMPONENT_LIB} INTERFACE "-Wl,--wrap=wdev_funcs_init")
