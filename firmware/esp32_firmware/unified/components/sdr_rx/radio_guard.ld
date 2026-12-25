/*
 * FlipperGotchi Radio OS — ESP32-S3 fixed SRAM dump-bank linker assertions.
 * Reserves the three 64 KiB dump banks (0x3fcb0000..0x3fce0000 DRAM alias,
 * 0x403a0000..0x403d0000 IRAM alias) against static placement.
 * Hardware layout matches ESPARGOS/esp-sdr sram_guard.ld & NoModem radio_guard.ld.
 */
ASSERT(_iram_end <= 0x403a0000, "unified sdr_rx: IRAM alias reaches S3 dump banks")
ASSERT(_data_end <= 0x3fcb0000, "unified sdr_rx: .data reaches S3 dump banks")
ASSERT(_bss_end <= 0x3fcb0000, "unified sdr_rx: .bss reaches S3 dump banks")
