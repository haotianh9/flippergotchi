# Post-build receive-only gate for unified_r2.
# Fails if raw-IQ TX or Wi-Fi raw TX entry points are linked into the ELF.
# Note: Espressif's librftest object containing force_rx_gain also defines
# force_txon_mode (called ONLY with en=0 to disable forced TX during RX setup),
# and Espressif's closed libphy.a pulls internal tx_pwctrl_init/tx_pwctrl_init_cal
# calibration symbols even for pure WIFI_MODE_NULL promiscuous RX.
# Application/driver TX and BLE connect/adv entry points (esp_sdr_tx_*,
# esp_sdr_dac_*, force_tx_gain, rom_pbus_xpd_tx_on, esp_wifi_80211_tx,
# ble_gap_adv_start, ble_gap_ext_adv_start, ble_gap_connect) MUST NOT appear.
execute_process(COMMAND ${NM} ${ELF} OUTPUT_VARIABLE syms RESULT_VARIABLE rc)
if(NOT rc EQUAL 0)
  message(FATAL_ERROR "no_tx: nm failed on ${ELF}")
endif()
string(REGEX MATCHALL " [TtWw] (esp_sdr_dac_[a-zA-Z0-9_]+|esp_sdr_tx_[a-zA-Z0-9_]+|force_tx_gain|rom_pbus_xpd_tx_on|esp_wifi_80211_tx|ble_gap_adv_start|ble_gap_ext_adv_start|ble_gap_connect)\n" tx "${syms}")
if(tx)
  message(FATAL_ERROR "no_tx: forbidden transmit symbol(s) linked into receive-only image:${tx}")
endif()
message(STATUS "no_tx: PASS (no forbidden TX entry points in ${ELF})")
