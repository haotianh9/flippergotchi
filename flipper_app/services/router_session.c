#include "router_session.h"

#include <stdio.h>
#include <string.h>

static bool flippergotchi_router_session_contains_quote(const char* text) {
    if(!text) return false;
    while(*text) {
        if(*text == '"') return true;
        text++;
    }
    return false;
}

bool flippergotchi_router_session_can_use_wifi_api(
    const FlipperGotchiCapabilityState* capabilities) {
    return capabilities && capabilities->seen && capabilities->api_version >= 2 &&
           capabilities->wifi_session;
}

bool flippergotchi_router_session_build_connect_command(
    char* out,
    size_t out_size,
    const FlipperGotchiCapabilityState* capabilities,
    const FlipperGotchiWiFiProfile* profile) {
    if(!out || out_size == 0 || !profile) return false;
    if(flippergotchi_router_session_contains_quote(profile->ssid) ||
       flippergotchi_router_session_contains_quote(profile->password)) {
        return false;
    }

    const char* prefix = flippergotchi_router_session_can_use_wifi_api(capabilities) ?
                             "wifi -connect" :
                             "join";
    int len = snprintf(
        out, out_size, "%s -n \"%s\" -p \"%s\"", prefix, profile->ssid, profile->password);
    return len > 0 && (size_t)len < out_size;
}

bool flippergotchi_router_session_build_maintain_command(
    char* out,
    size_t out_size,
    uint32_t ping_hz,
    uint32_t rssi_hz) {
    if(!out || out_size == 0) return false;

    int len = snprintf(
        out,
        out_size,
        "wifi -maintain -ping %lu -rssi %lu",
        (unsigned long)ping_hz,
        (unsigned long)rssi_hz);
    return len > 0 && (size_t)len < out_size;
}

const char* flippergotchi_router_session_status_command(
    const FlipperGotchiCapabilityState* capabilities) {
    return flippergotchi_router_session_can_use_wifi_api(capabilities) ? "wifi -status" : "join -s";
}

const char* flippergotchi_router_session_disconnect_command(
    const FlipperGotchiCapabilityState* capabilities) {
    return flippergotchi_router_session_can_use_wifi_api(capabilities) ? "wifi -disconnect" :
                                                                         "stopscan";
}
