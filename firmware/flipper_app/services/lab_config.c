#include "lab_config.h"

#include "lab_radio.h"
#include "text_util.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void flippergotchi_lab_config_reset(FlipperGotchiLabConfig* config) {
    if(!config) return;
    memset(config, 0, sizeof(*config));
    config->arm_scope_index = 0U; /* std_all */
    config->arm_duration_ms = 30000U;
    config->softap_channel = 11U;
    config->echo_port = FLIPPERGOTCHI_LAB_DEFAULT_PORT;
    config->sta_use_tcp = false;
    config->sta_echo_count = 3U;
    config->sta_peer_ip[0] = '\0';
    config->ble_auth_mitm = true;
    config->ble_addr_type = 0U;
    config->ble_peer_mac[0] = '\0';
    config->espnow_enabled = false;
    config->espnow_listen = false;
    config->espnow_channel = 11U;
    config->espnow_count = 5U;
    config->espnow_peer_mac[0] = '\0';
}

static bool lab_cfg_parse_bool(const char* v) {
    return v && (strcmp(v, "1") == 0 || strcmp(v, "true") == 0 || strcmp(v, "yes") == 0);
}

static void lab_cfg_apply(FlipperGotchiLabConfig* config, const char* key, const char* value) {
    if(!config || !key || !value) return;

    if(strcmp(key, "arm_scope_index") == 0) {
        unsigned long v = strtoul(value, NULL, 10);
        if(v < flippergotchi_lab_selectable_scope_count()) {
            config->arm_scope_index = (uint8_t)v;
        }
    } else if(strcmp(key, "arm_duration_ms") == 0) {
        unsigned long v = strtoul(value, NULL, 10);
        if(v >= FLIPPERGOTCHI_LAB_ARM_MIN_MS && v <= FLIPPERGOTCHI_LAB_ARM_MAX_MS) {
            config->arm_duration_ms = (uint32_t)v;
        }
    } else if(strcmp(key, "softap_channel") == 0) {
        unsigned long v = strtoul(value, NULL, 10);
        if(v >= 1UL && v <= 13UL) config->softap_channel = (uint8_t)v;
    } else if(strcmp(key, "echo_port") == 0) {
        unsigned long v = strtoul(value, NULL, 10);
        if(v >= 1024UL && v <= 65535UL) config->echo_port = (uint16_t)v;
    } else if(strcmp(key, "sta_use_tcp") == 0) {
        config->sta_use_tcp = lab_cfg_parse_bool(value);
    } else if(strcmp(key, "sta_echo_count") == 0) {
        unsigned long v = strtoul(value, NULL, 10);
        if(v >= 1UL && v <= 10UL) config->sta_echo_count = (uint8_t)v;
    } else if(strcmp(key, "sta_peer_ip") == 0) {
        if(value[0] == '\0' || flippergotchi_lab_ipv4_valid(value)) {
            snprintf(config->sta_peer_ip, sizeof(config->sta_peer_ip), "%s", value);
        }
    } else if(strcmp(key, "ble_auth_mitm") == 0) {
        config->ble_auth_mitm = lab_cfg_parse_bool(value);
    } else if(strcmp(key, "ble_addr_type") == 0) {
        unsigned long v = strtoul(value, NULL, 10);
        config->ble_addr_type = (v != 0UL) ? 1U : 0U;
    } else if(strcmp(key, "ble_peer_mac") == 0) {
        if(value[0] == '\0' || flippergotchi_lab_mac_valid(value, false)) {
            snprintf(config->ble_peer_mac, sizeof(config->ble_peer_mac), "%s", value);
        }
    } else if(strcmp(key, "espnow_enabled") == 0) {
        config->espnow_enabled = lab_cfg_parse_bool(value);
    } else if(strcmp(key, "espnow_listen") == 0) {
        config->espnow_listen = lab_cfg_parse_bool(value);
    } else if(strcmp(key, "espnow_channel") == 0) {
        unsigned long v = strtoul(value, NULL, 10);
        if(v >= 1UL && v <= 13UL) config->espnow_channel = (uint8_t)v;
    } else if(strcmp(key, "espnow_count") == 0) {
        unsigned long v = strtoul(value, NULL, 10);
        if(v >= 1UL && v <= 10UL) config->espnow_count = (uint8_t)v;
    } else if(strcmp(key, "espnow_peer_mac") == 0) {
        if(value[0] == '\0' || flippergotchi_lab_mac_valid(value, true)) {
            snprintf(config->espnow_peer_mac, sizeof(config->espnow_peer_mac), "%s", value);
        }
    }
}

bool flippergotchi_lab_config_load(Storage* storage, FlipperGotchiLabConfig* config) {
    if(!storage || !config) return false;
    flippergotchi_lab_config_reset(config);

    File* file = storage_file_alloc(storage);
    if(!file) return false;

    bool ok = false;
    char line[128];
    if(storage_file_open(file, FLIPPERGOTCHI_LAB_CONFIG_FILE, FSAM_READ, FSOM_OPEN_EXISTING)) {
        size_t len = 0;
        char ch = '\0';
        while(storage_file_read(file, &ch, 1) == 1) {
            if(ch == '\r') continue;
            if(ch != '\n' && len + 1U < sizeof(line)) {
                line[len++] = ch;
                continue;
            }
            line[len] = '\0';
            len = 0;
            flippergotchi_str_trim(line);
            if(line[0] == '\0' || line[0] == '#') continue;
            char* eq = strchr(line, '=');
            if(!eq) continue;
            *eq = '\0';
            char* k = line;
            char* v = eq + 1;
            flippergotchi_str_trim(k);
            flippergotchi_str_trim(v);
            lab_cfg_apply(config, k, v);
        }
        if(len > 0) {
            line[len] = '\0';
            flippergotchi_str_trim(line);
            if(line[0] != '\0' && line[0] != '#') {
                char* eq = strchr(line, '=');
                if(eq) {
                    *eq = '\0';
                    char* k = line;
                    char* v = eq + 1;
                    flippergotchi_str_trim(k);
                    flippergotchi_str_trim(v);
                    lab_cfg_apply(config, k, v);
                }
            }
        }
        storage_file_close(file);
        ok = true;
    }

    storage_file_free(file);
    return ok;
}

bool flippergotchi_lab_config_save(Storage* storage, const FlipperGotchiLabConfig* config) {
    if(!storage || !config) return false;
    if(!storage_simply_mkdir(storage, EXT_PATH("apps_data"))) return false;
    if(!storage_simply_mkdir(storage, EXT_PATH("apps_data/flippergotchi"))) return false;

    File* file = storage_file_alloc(storage);
    if(!file) return false;

    bool ok = false;
    if(storage_file_open(file, FLIPPERGOTCHI_LAB_CONFIG_FILE, FSAM_WRITE, FSOM_CREATE_ALWAYS)) {
        char text[512];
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
        if(len > 0 && (size_t)len < sizeof(text)) {
            ok = storage_file_write(file, text, (size_t)len) == (size_t)len;
            if(ok) storage_file_sync(file);
        }
        storage_file_close(file);
    }

    storage_file_free(file);
    return ok;
}
