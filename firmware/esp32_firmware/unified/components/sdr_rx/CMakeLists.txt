idf_component_register(SRCS "sdr_rx.c" "sdr_tx.c"
                       INCLUDE_DIRS "include"
                       REQUIRES radio_hal safety dsp cell_pss nr_sync heap soc esp_phy esp_hw_support esp_rom esp_timer freertos)

# Enforce link-time guard so static sections never enter the 192 KiB S3 dump banks.
target_link_options(${COMPONENT_LIB} INTERFACE "-T${CMAKE_CURRENT_LIST_DIR}/radio_guard.ld")
