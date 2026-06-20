#pragma once

#include <furi.h>
#include <storage/storage.h>

#define FLIPPERGOTCHI_ROUTER_SPEED_TEST_CONFIG_FILE \
    EXT_PATH("apps_data/flippergotchi/router_speed_test.txt")
#define FLIPPERGOTCHI_ROUTER_SPEED_TEST_IP_SIZE (20)

typedef struct {
    char target_ip[FLIPPERGOTCHI_ROUTER_SPEED_TEST_IP_SIZE];
    uint16_t udp_port;
    uint16_t tcp_port;
    uint32_t duration_ms;
    bool tcp_enabled;
    bool valid;
} FlipperGotchiRouterSpeedTestConfig;

void flippergotchi_router_speed_test_config_reset(
    FlipperGotchiRouterSpeedTestConfig* config);

bool flippergotchi_router_speed_test_config_load(
    Storage* storage,
    FlipperGotchiRouterSpeedTestConfig* config);

bool flippergotchi_router_speed_test_config_save(
    Storage* storage,
    const FlipperGotchiRouterSpeedTestConfig* config);
