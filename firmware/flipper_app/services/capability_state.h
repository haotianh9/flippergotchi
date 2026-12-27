#pragma once

#include <furi.h>

#include "action_registry.h"
#include "telemetry_parser.h"

typedef struct {
    bool seen;
    uint8_t api_version;
    bool csi;
    bool wifi_session;
    bool link_rssi;
    bool raw_csi;
    /** Phase 2 ESP-SDR bridge (`FGCAP ... SDR:1`). */
    bool sdr;
    /** Unified Radio OS passive BLE observer (`FGCAP ... BLE:1`). */
    bool ble;
    /** Unified Radio OS RC1: backend reports compile-time RX-only profile. */
    bool rx_only;
    /** Unified Radio OS RC1: standard low-power Lab TX compiled (not rx_only). */
    bool lab_tx;
    /** Unified Radio OS RC1: BLE GATT server/client compiled on S3 backend. */
    bool ble_gatt;
    /** Unified Radio OS RC1: Wi-Fi SoftAP lab service compiled on S3 backend. */
    bool wifi_softap;
    /** Unified Radio OS RC1: optional ESP-NOW peer exchange compiled on S3 backend. */
    bool espnow;
} FlipperGotchiCapabilityState;

void flippergotchi_capability_state_update_sdr(
    FlipperGotchiCapabilityState* state,
    bool sdr);

void flippergotchi_capability_state_update_ble(
    FlipperGotchiCapabilityState* state,
    bool ble);

void flippergotchi_capability_state_update_lab(
    FlipperGotchiCapabilityState* state,
    bool rx_only,
    bool lab_tx,
    bool ble_gatt,
    bool wifi_softap,
    bool espnow);

void flippergotchi_capability_state_reset(FlipperGotchiCapabilityState* state);

void flippergotchi_capability_state_update_from_telemetry(
    FlipperGotchiCapabilityState* state,
    const FlipperGotchiTelemetry* telemetry);

bool flippergotchi_capability_state_supports(
    const FlipperGotchiCapabilityState* state,
    uint32_t capability_flags);
