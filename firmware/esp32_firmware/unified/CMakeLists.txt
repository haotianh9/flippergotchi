# FlipperGotchi Radio OS — Unified ESP32-S3 Firmware (ESP-IDF 6.1.1)
# Field profile: strictly receive-only. Lab profile: fail-closed public-IDF TX gate.
# Raw SDR DAC TX and raw 802.11 injection are strictly forbidden in ALL profiles.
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

# Post-build guard: enforces receive-only (Field) or gated public-IDF TX (Lab).
add_custom_command(TARGET ${CMAKE_PROJECT_NAME}.elf POST_BUILD
    COMMAND ${CMAKE_COMMAND} -DNM=${CMAKE_NM} -DELF=$<TARGET_FILE:${CMAKE_PROJECT_NAME}.elf>
            -DFG_LAB_TX=${_fg_lab_tx}
            -P ${CMAKE_CURRENT_LIST_DIR}/no_tx.cmake)
