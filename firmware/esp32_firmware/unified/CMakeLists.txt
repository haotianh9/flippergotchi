# FlipperGotchi Radio OS — Unified ESP32-S3 Firmware (ESP-IDF 6.1.1)
# Profiles (enforced post-build by no_tx.cmake):
#   rx_only        : FG_LAB_TX=0, FG_LAB_SDR_TX=0 (zero TX symbols)
#   public_unified : FG_LAB_TX=1, FG_LAB_SDR_TX=0 (low-power public-IDF TX, boot DISARMED)
#   private_lab    : FG_LAB_TX=1, FG_LAB_SDR_TX=1 (bench + bounded SDR DAC TX, AUTO_ARM)
# Raw 802.11 injection, BLE ext adv, and upstream ungated DAC symbols are
# strictly forbidden in ALL build profiles.
cmake_minimum_required(VERSION 3.22)

# Keep configure offline/deterministic; no remote component manager fetches.
set(ENV{IDF_COMPONENT_MANAGER} 0)

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
idf_build_set_property(MINIMAL_BUILD ON)
project(unified_r2)

if(CONFIG_FG_LAB_TX_ENABLE)
    set(_fg_lab_tx 1)
else()
    set(_fg_lab_tx 0)
endif()

if(CONFIG_FG_LAB_TX_ENABLE AND CONFIG_FG_LAB_SDR_TX_ENABLE)
    set(_fg_lab_sdr_tx 1)
else()
    set(_fg_lab_sdr_tx 0)
endif()

# Post-build guard: enforces profile TX policy & mandatory fg_tx_gate/power symbols.
add_custom_command(TARGET ${CMAKE_PROJECT_NAME}.elf POST_BUILD
    COMMAND ${CMAKE_COMMAND} -DNM=${CMAKE_NM} -DELF=$<TARGET_FILE:${CMAKE_PROJECT_NAME}.elf>
            -DFG_LAB_TX=${_fg_lab_tx}
            -DFG_LAB_SDR_TX=${_fg_lab_sdr_tx}
            -P ${CMAKE_CURRENT_LIST_DIR}/no_tx.cmake)
