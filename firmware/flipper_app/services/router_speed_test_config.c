#include "router_speed_test_config.h"

#include "text_util.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void flippergotchi_router_speed_test_config_reset(
    FlipperGotchiRouterSpeedTestConfig* config) {
    if(!config) return;

    memset(config, 0, sizeof(*config));
    config->duration_ms = 5000;
}

static void flippergotchi_router_speed_apply(void* ctx, const char* key, const char* value) {
    FlipperGotchiRouterSpeedTestConfig* config = ctx;
    if(strcmp(key, "target_ip") == 0) {
        strlcpy(config->target_ip, value, sizeof(config->target_ip));
    } else if(strcmp(key, "udp_port") == 0) {
        config->udp_port = (uint16_t)strtoul(value, NULL, 10);
    } else if(strcmp(key, "tcp_port") == 0) {
        config->tcp_port = (uint16_t)strtoul(value, NULL, 10);
    } else if(strcmp(key, "duration_ms") == 0) {
        uint32_t duration = (uint32_t)strtoul(value, NULL, 10);
        if(duration > 0) config->duration_ms = duration;
    } else if(strcmp(key, "tcp_enabled") == 0) {
        config->tcp_enabled = flippergotchi_str_parse_bool(value);
    }
}

bool flippergotchi_router_speed_test_config_load(
    Storage* storage,
    FlipperGotchiRouterSpeedTestConfig* config) {
    if(!storage || !config) return false;
    flippergotchi_router_speed_test_config_reset(config);
    if(!flippergotchi_kv_file_load(
           storage,
           FLIPPERGOTCHI_ROUTER_SPEED_TEST_CONFIG_FILE,
           flippergotchi_router_speed_apply,
           config)) {
        return false;
    }
    config->valid = config->target_ip[0] != '\0' && config->udp_port > 0;
    return config->valid;
}

bool flippergotchi_router_speed_test_config_save(
    Storage* storage,
    const FlipperGotchiRouterSpeedTestConfig* config) {
    if(!storage || !config) return false;

    char text[160];
    int len = snprintf(
        text,
        sizeof(text),
        "target_ip=%s\nudp_port=%u\ntcp_port=%u\nduration_ms=%lu\ntcp_enabled=%s\n",
        config->target_ip,
        (unsigned int)config->udp_port,
        (unsigned int)config->tcp_port,
        (unsigned long)config->duration_ms,
        config->tcp_enabled ? "true" : "false");
    if(len <= 0 || (size_t)len >= sizeof(text)) return false;
    return flippergotchi_kv_file_save(
        storage, FLIPPERGOTCHI_ROUTER_SPEED_TEST_CONFIG_FILE, text, (size_t)len);
}
