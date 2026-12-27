#pragma once

#include <furi.h>
#include <storage/storage.h>

#include <stdbool.h>
#include <stdint.h>

#define FLIPPERGOTCHI_LAB_CONFIG_FILE EXT_PATH("apps_data/flippergotchi/lab_radio.txt")

/*
 * Non-secret SD-backed configuration for standard low-power Wi-Fi/BLE/ESP-NOW
 * lab communications. Passphrases and pre-shared keys are NOT stored here:
 * Wi-Fi SSID/password live in wifi_profiles.txt, and ESP-NOW key / BLE MITM
 * passkey stay ephemeral in RAM per session.
 */
typedef struct {
    uint8_t arm_scope_index;
    uint32_t arm_duration_ms;

    uint8_t softap_channel;
    uint16_t echo_port;
    bool sta_use_tcp;
    uint8_t sta_echo_count;
    char sta_peer_ip[20];

    bool ble_auth_mitm;
    uint8_t ble_addr_type;
    char ble_peer_mac[18];

    bool espnow_enabled;
    bool espnow_listen;
    uint8_t espnow_channel;
    uint8_t espnow_count;
    char espnow_peer_mac[18];
} FlipperGotchiLabConfig;

void flippergotchi_lab_config_reset(FlipperGotchiLabConfig* config);

bool flippergotchi_lab_config_load(Storage* storage, FlipperGotchiLabConfig* config);

bool flippergotchi_lab_config_save(Storage* storage, const FlipperGotchiLabConfig* config);
