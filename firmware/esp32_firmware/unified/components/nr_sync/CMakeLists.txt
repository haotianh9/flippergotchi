idf_component_register(SRCS "fg_nr_sync.c" "fg_nr_mib.c"
                       INCLUDE_DIRS "include"
                       REQUIRES dsp cell_abi esp_timer esp_rom)
