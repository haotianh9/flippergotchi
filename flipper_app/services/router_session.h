#pragma once

#include <furi.h>

#include "capability_state.h"
#include "wifi_profiles.h"

bool flippergotchi_router_session_can_use_wifi_api(
    const FlipperGotchiCapabilityState* capabilities);

bool flippergotchi_router_session_build_connect_command(
    char* out,
    size_t out_size,
    const FlipperGotchiCapabilityState* capabilities,
    const FlipperGotchiWiFiProfile* profile);

bool flippergotchi_router_session_build_maintain_command(
    char* out,
    size_t out_size,
    uint32_t ping_hz,
    uint32_t rssi_hz);

const char* flippergotchi_router_session_status_command(
    const FlipperGotchiCapabilityState* capabilities);

const char* flippergotchi_router_session_disconnect_command(
    const FlipperGotchiCapabilityState* capabilities);
