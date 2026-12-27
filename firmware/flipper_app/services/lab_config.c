#include "lab_config.h"

#include "lab_radio.h"
#include "text_util.h"

#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void flippergotchi_lab_config_reset(FlipperGotchiLabConfig* config) {
    if(!config) return;
    memset(config, 0, sizeof(*config));
    config->arm_duration_ms = 30000U;
    config->softap_channel = 11U;
    config->echo_port = FLIPPERGOTCHI_LAB_DEFAULT_PORT;
    config->sta_echo_count = 3U;
    config->ble_auth_mitm = true;
    config->espnow_channel = 11U;
    config->espnow_count = 5U;
}

typedef enum {
    LabCfgBool = 0,
    LabCfgU8,
    LabCfgU16,
    LabCfgU32,
    LabCfgIpv4,
    LabCfgMacAny,
    LabCfgMacUni,
} LabCfgKind;

typedef struct {
    const char* key;
    uint16_t off;
    uint8_t kind;
    uint8_t size;
    uint16_t lo;
    uint16_t hi;
} LabCfgField;

static void lab_cfg_apply(void* ctx, const char* key, const char* value) {
    if(!ctx || !key || !value) return;

    static const LabCfgField fields[] = {
        {"arm_scope_index", (uint16_t)offsetof(FlipperGotchiLabConfig, arm_scope_index), LabCfgU8, 0, 0, 6},
        {"arm_duration_ms", (uint16_t)offsetof(FlipperGotchiLabConfig, arm_duration_ms), LabCfgU32, 0, FLIPPERGOTCHI_LAB_ARM_MIN_MS, FLIPPERGOTCHI_LAB_ARM_MAX_MS},
        {"softap_channel", (uint16_t)offsetof(FlipperGotchiLabConfig, softap_channel), LabCfgU8, 0, 1, 13},
        {"echo_port", (uint16_t)offsetof(FlipperGotchiLabConfig, echo_port), LabCfgU16, 0, 1024, 65535},
        {"sta_use_tcp", (uint16_t)offsetof(FlipperGotchiLabConfig, sta_use_tcp), LabCfgBool, 0, 0, 0},
        {"sta_echo_count", (uint16_t)offsetof(FlipperGotchiLabConfig, sta_echo_count), LabCfgU8, 0, 1, 10},
        {"sta_peer_ip", (uint16_t)offsetof(FlipperGotchiLabConfig, sta_peer_ip), LabCfgIpv4, (uint8_t)sizeof(((FlipperGotchiLabConfig*)0)->sta_peer_ip), 0, 0},
        {"ble_auth_mitm", (uint16_t)offsetof(FlipperGotchiLabConfig, ble_auth_mitm), LabCfgBool, 0, 0, 0},
        {"ble_addr_type", (uint16_t)offsetof(FlipperGotchiLabConfig, ble_addr_type), LabCfgU8, 0, 0, 1},
        {"ble_peer_mac", (uint16_t)offsetof(FlipperGotchiLabConfig, ble_peer_mac), LabCfgMacAny, (uint8_t)sizeof(((FlipperGotchiLabConfig*)0)->ble_peer_mac), 0, 0},
        {"espnow_enabled", (uint16_t)offsetof(FlipperGotchiLabConfig, espnow_enabled), LabCfgBool, 0, 0, 0},
        {"espnow_listen", (uint16_t)offsetof(FlipperGotchiLabConfig, espnow_listen), LabCfgBool, 0, 0, 0},
        {"espnow_channel", (uint16_t)offsetof(FlipperGotchiLabConfig, espnow_channel), LabCfgU8, 0, 1, 13},
        {"espnow_count", (uint16_t)offsetof(FlipperGotchiLabConfig, espnow_count), LabCfgU8, 0, 1, 10},
        {"espnow_peer_mac", (uint16_t)offsetof(FlipperGotchiLabConfig, espnow_peer_mac), LabCfgMacUni, (uint8_t)sizeof(((FlipperGotchiLabConfig*)0)->espnow_peer_mac), 0, 0},
    };

    for(size_t i = 0; i < COUNT_OF(fields); i++) {
        const LabCfgField* f = &fields[i];
        if(strcmp(key, f->key) != 0) continue;
        uint8_t* p = (uint8_t*)ctx + f->off;
        unsigned long v = strtoul(value, NULL, 10);
        if(f->kind == LabCfgBool) {
            bool b = flippergotchi_str_parse_bool(value);
            memcpy(p, &b, sizeof(b));
        } else if(f->kind == LabCfgU8) {
            if(i == 0U && v >= flippergotchi_lab_selectable_scope_count()) return;
            if(i == 8U) v = (v != 0UL) ? 1UL : 0UL;
            if(v >= f->lo && v <= f->hi) {
                uint8_t v8 = (uint8_t)v;
                memcpy(p, &v8, sizeof(v8));
            }
        } else if(f->kind == LabCfgU16) {
            if(v >= f->lo && v <= f->hi) {
                uint16_t v16 = (uint16_t)v;
                memcpy(p, &v16, sizeof(v16));
            }
        } else if(f->kind == LabCfgU32) {
            if(v >= f->lo && v <= f->hi) {
                uint32_t v32 = (uint32_t)v;
                memcpy(p, &v32, sizeof(v32));
            }
        } else {
            bool ok = (value[0] == '\0') ||
                      (f->kind == LabCfgIpv4 ?
                           flippergotchi_lab_ipv4_valid(value) :
                           flippergotchi_lab_mac_valid(value, f->kind == LabCfgMacUni));
            if(ok) strlcpy((char*)p, value, f->size);
        }
        return;
    }
}

bool flippergotchi_lab_config_load(Storage* storage, FlipperGotchiLabConfig* config) {
    if(!storage || !config) return false;
    flippergotchi_lab_config_reset(config);
    return flippergotchi_kv_file_load(storage, FLIPPERGOTCHI_LAB_CONFIG_FILE, lab_cfg_apply, config);
}

bool flippergotchi_lab_config_save(Storage* storage, const FlipperGotchiLabConfig* config) {
    if(!storage || !config) return false;
    char text[320];
    int len = snprintf(
        text,
        sizeof(text),
        "arm_scope_index=%u\n"
        "arm_duration_ms=%lu\n"
        "softap_channel=%u\n"
        "echo_port=%u\n"
        "sta_use_tcp=%u\n"
        "sta_echo_count=%u\n"
        "sta_peer_ip=%s\n"
        "ble_auth_mitm=%u\n"
        "ble_addr_type=%u\n"
        "ble_peer_mac=%s\n"
        "espnow_enabled=%u\n"
        "espnow_listen=%u\n"
        "espnow_channel=%u\n"
        "espnow_count=%u\n"
        "espnow_peer_mac=%s\n",
        (unsigned int)config->arm_scope_index,
        (unsigned long)config->arm_duration_ms,
        (unsigned int)config->softap_channel,
        (unsigned int)config->echo_port,
        config->sta_use_tcp ? 1U : 0U,
        (unsigned int)config->sta_echo_count,
        config->sta_peer_ip,
        config->ble_auth_mitm ? 1U : 0U,
        (unsigned int)config->ble_addr_type,
        config->ble_peer_mac,
        config->espnow_enabled ? 1U : 0U,
        config->espnow_listen ? 1U : 0U,
        (unsigned int)config->espnow_channel,
        (unsigned int)config->espnow_count,
        config->espnow_peer_mac);
    if(len <= 0 || (size_t)len >= sizeof(text)) return false;
    return flippergotchi_kv_file_save(storage, FLIPPERGOTCHI_LAB_CONFIG_FILE, text, (size_t)len);
}
