# FlipperGotchi Radio OS — Minimal R2 Coexistence Proof (ESP32-S3, ESP-IDF 6.1.1)
# Strictly receive-only: public-IDF Wi-Fi promiscuous RX + raw-IQ burst RX.
# No cellular TX, no Wi-Fi TX/deauth.
cmake_minimum_required(VERSION 3.22)

# Keep configure offline/deterministic; no remote component manager fetches.
set(ENV{IDF_COMPONENT_MANAGER} 0)

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
idf_build_set_property(MINIMAL_BUILD ON)
project(unified_r2)

# Post-build guard: fail the build if any TX entry point is linked into the image.
add_custom_command(TARGET ${CMAKE_PROJECT_NAME}.elf POST_BUILD
    COMMAND ${CMAKE_COMMAND} -DNM=${CMAKE_NM} -DELF=$<TARGET_FILE:${CMAKE_PROJECT_NAME}.elf>
            -P ${CMAKE_CURRENT_LIST_DIR}/no_tx.cmake)
