#include "router_session.h"

#include "app_config.h"

#include <stdio.h>
#include <string.h>

static bool flippergotchi_router_session_contains_quote(const char* text) {
    return text && strchr(text, '"') != NULL;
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

bool flippergotchi_router_session_build_ping_command(
    char* out,
    size_t out_size,
    const char* target,
    uint32_t count) {
    if(!out || out_size == 0 || !target || target[0] == '\0') return false;

    int len = snprintf(
        out,
        out_size,
        "wifi -ping -target %s -count %lu",
        target,
        (unsigned long)(count == 0 ? 1 : count));
    return len > 0 && (size_t)len < out_size;
}

bool flippergotchi_router_session_build_throughput_command(
    char* out,
    size_t out_size,
    const char* proto,
    const char* target_ip,
    uint16_t port,
    uint32_t duration_ms) {
    if(!out || out_size == 0 || !proto || !target_ip || target_ip[0] == '\0' || port == 0) {
        return false;
    }

    int len = snprintf(
        out,
        out_size,
        "wifi -throughput -proto %s -target %s -port %u -duration %lu",
        proto,
        target_ip,
        port,
        (unsigned long)duration_ms);
    return len > 0 && (size_t)len < out_size;
}

const char* flippergotchi_router_session_status_command(
    const FlipperGotchiCapabilityState* capabilities) {
    return flippergotchi_router_session_can_use_wifi_api(capabilities) ?
               "wifi -status" :
               FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_COMMAND;
}

const char* flippergotchi_router_session_disconnect_command(
    const FlipperGotchiCapabilityState* capabilities) {
    return flippergotchi_router_session_can_use_wifi_api(capabilities) ? "wifi -disconnect" :
                                                                         FLIPPERGOTCHI_STOP_COMMAND;
}
