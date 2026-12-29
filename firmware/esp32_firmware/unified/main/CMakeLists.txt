idf_component_register(SRCS "app_main.c" "iq_transport.c"
                       INCLUDE_DIRS "."
                       REQUIRES radio_hal safety radio_kernel dsp observation ble_rx cell_abi cell_pss nr_sync wifi_rx sdr_rx flipper_compat nvs_flash esp_driver_uart esp_driver_usb_serial_jtag esp_timer esp_system esp_wifi soc log freertos)
