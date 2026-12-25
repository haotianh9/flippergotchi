# Post-build TX gate for unified_r2.
# ALWAYS forbids raw SDR DAC TX and raw 802.11 injection entry points in every
# profile (Field and Lab).
# When FG_LAB_TX is OFF (Field receive-only build): ALSO forbids
#   esp_wifi_connect, ble_gap_adv_start, ble_gap_ext_adv_start, ble_gap_connect.
# When FG_LAB_TX is ON (Lab fail-closed TX build): STILL forbids
#   ble_gap_ext_adv_start, ble_gap_connect, AND asserts that fg_tx_gate_arm and
#   fg_tx_gate_check ARE linked into the image.
execute_process(COMMAND ${NM} ${ELF} OUTPUT_VARIABLE syms RESULT_VARIABLE rc)
if(NOT rc EQUAL 0)
  message(FATAL_ERROR "no_tx: nm failed on ${ELF}")
endif()

# Always forbidden across ALL profiles (Field and Lab).
string(REGEX MATCHALL " [TtWw] (esp_sdr_dac_[a-zA-Z0-9_]+|esp_sdr_tx_[a-zA-Z0-9_]+|force_tx_gain|rom_pbus_xpd_tx_on|esp_wifi_80211_tx)\n" always_tx "${syms}")
if(always_tx)
  message(FATAL_ERROR "no_tx: forbidden raw/injection TX symbol(s) linked:${always_tx}")
endif()

if(FG_LAB_TX)
  string(REGEX MATCHALL " [TtWw] (ble_gap_ext_adv_start|ble_gap_connect)\n" lab_bad "${syms}")
  if(lab_bad)
    message(FATAL_ERROR "no_tx: forbidden lab symbol(s) linked:${lab_bad}")
  endif()
  string(REGEX MATCH " [Tt] fg_tx_gate_arm\n" has_arm "${syms}")
  string(REGEX MATCH " [Tt] fg_tx_gate_check\n" has_chk "${syms}")
  if(NOT has_arm OR NOT has_chk)
    message(FATAL_ERROR "no_tx: lab build missing mandatory fg_tx_gate_arm/fg_tx_gate_check symbols")
  endif()
  message(STATUS "no_tx: PASS [LAB] (0 raw/injection/connect TX symbols; fg_tx_gate linked in ${ELF})")
else()
  string(REGEX MATCHALL " [TtWw] (esp_wifi_connect|ble_gap_adv_start|ble_gap_ext_adv_start|ble_gap_connect)\n" field_tx "${syms}")
  if(field_tx)
    message(FATAL_ERROR "no_tx: forbidden transmit symbol(s) linked into receive-only image:${field_tx}")
  endif()
  message(STATUS "no_tx: PASS (no forbidden TX entry points in ${ELF})")
endif()
