#include "capability_state.h"

void flippergotchi_capability_state_reset(FlipperGotchiCapabilityState* state) {
    if(!state) return;

    state->seen = false;
    state->api_version = 1;
    state->csi = false;
    state->wifi_session = false;
    state->link_rssi = false;
    state->raw_csi = false;
    state->sdr = false;
    state->ble = false;
    state->rx_only = false;
    state->lab_tx = false;
    state->ble_gatt = false;
    state->wifi_softap = false;
    state->espnow = false;
}

void flippergotchi_capability_state_update_sdr(
    FlipperGotchiCapabilityState* state,
    bool sdr) {
    if(!state) return;
    state->seen = true;
    state->sdr = sdr;
}

void flippergotchi_capability_state_update_ble(
    FlipperGotchiCapabilityState* state,
    bool ble) {
    if(!state) return;
    state->seen = true;
    state->ble = ble;
}

void flippergotchi_capability_state_update_lab(
    FlipperGotchiCapabilityState* state,
    bool rx_only,
    bool lab_tx,
    bool ble_gatt,
    bool wifi_softap,
    bool espnow) {
    if(!state) return;
    state->seen = true;
    state->rx_only = rx_only;
    /* Fail-closed: rx_only overrides any TX capability flag. */
    state->lab_tx = (!rx_only) && lab_tx;
    state->ble_gatt = state->lab_tx && ble_gatt;
    state->wifi_softap = state->lab_tx && wifi_softap;
    state->espnow = state->lab_tx && espnow;
}

void flippergotchi_capability_state_update_from_telemetry(
    FlipperGotchiCapabilityState* state,
    const FlipperGotchiTelemetry* telemetry) {
    if(!state || !telemetry || telemetry->kind != FlipperGotchiTelemetryKindCapabilities) return;

    state->seen = true;
    state->api_version = telemetry->api_version > 0 ? (uint8_t)telemetry->api_version : 1;
    state->csi = telemetry->capability_csi;
    state->wifi_session = telemetry->capability_wifi_session;
    state->link_rssi = telemetry->capability_link_rssi;
    state->raw_csi = telemetry->capability_raw_csi;
    if(telemetry->capability_ble) {
        state->ble = true;
    }
}

bool flippergotchi_capability_state_supports(
    const FlipperGotchiCapabilityState* state,
    uint32_t capability_flags) {
    if(!state || capability_flags == 0U) return true;

    if((capability_flags & FlipperGotchiActionCapCsi) && !state->csi) return false;
    if((capability_flags & FlipperGotchiActionCapWifiSession) && !state->wifi_session) return false;
    if((capability_flags & FlipperGotchiActionCapLinkRssi) && !state->link_rssi) return false;
    if((capability_flags & FlipperGotchiActionCapRawCsi) && !state->raw_csi) return false;
    if((capability_flags & FlipperGotchiActionCapSdr) && !state->sdr) return false;
    if((capability_flags & FlipperGotchiActionCapBle) && !state->ble) return false;
    if((capability_flags & FlipperGotchiActionCapLabTx) && (state->rx_only || !state->lab_tx)) {
        return false;
    }
    if((capability_flags & FlipperGotchiActionCapBleGatt) &&
       (state->rx_only || !state->lab_tx || !state->ble_gatt)) {
        return false;
    }
    if((capability_flags & FlipperGotchiActionCapWifiSoftAp) &&
       (state->rx_only || !state->lab_tx || !state->wifi_softap)) {
        return false;
    }
    if((capability_flags & FlipperGotchiActionCapEspNow) &&
       (state->rx_only || !state->lab_tx || !state->espnow)) {
        return false;
    }

    return true;
}
