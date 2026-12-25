idf_component_register(SRCS "fg_lte_pss.c" "fg_lte_sss.c" "fg_lte_mib.c"
                       INCLUDE_DIRS "include"
                       REQUIRES dsp cell_abi esp_timer esp_rom)
