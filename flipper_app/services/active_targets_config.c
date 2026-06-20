#include "active_targets_config.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void flippergotchi_active_targets_trim(char* text) {
    if(!text) return;

    size_t len = strlen(text);
    while(len > 0 &&
          (text[len - 1] == '\r' || text[len - 1] == '\n' || text[len - 1] == ' ' ||
           text[len - 1] == '\t')) {
        text[--len] = '\0';
    }

    size_t start = 0;
    while(text[start] == ' ' || text[start] == '\t') {
        start++;
    }
    if(start > 0) {
        memmove(text, text + start, strlen(text + start) + 1);
    }
}

void flippergotchi_active_targets_config_reset(FlipperGotchiActiveTargetsConfig* config) {
    if(!config) return;

    memset(config, 0, sizeof(*config));

    snprintf(config->primary.ssid, sizeof(config->primary.ssid), "%s", FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID);
    snprintf(
        config->primary.bssid, sizeof(config->primary.bssid), "%s", FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID);
    snprintf(
        config->primary.client_mac,
        sizeof(config->primary.client_mac),
        "%s",
        FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC);
    config->primary.channel = FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL;

    snprintf(
        config->secondary.ssid,
        sizeof(config->secondary.ssid),
        "%s",
        FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID_2);
    snprintf(
        config->secondary.bssid,
        sizeof(config->secondary.bssid),
        "%s",
        FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID_2);
    snprintf(
        config->secondary.client_mac,
        sizeof(config->secondary.client_mac),
        "%s",
        FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC_2);
    config->secondary.channel = FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL_2;
}

static void flippergotchi_active_targets_apply_value(
    FlipperGotchiActiveTargetsConfig* config,
    const char* key,
    const char* value) {
    if(!config || !key || !value) return;

    if(strcmp(key, "primary_ssid") == 0) {
        snprintf(config->primary.ssid, sizeof(config->primary.ssid), "%s", value);
    } else if(strcmp(key, "primary_bssid") == 0) {
        snprintf(config->primary.bssid, sizeof(config->primary.bssid), "%s", value);
    } else if(strcmp(key, "primary_client_mac") == 0) {
        snprintf(config->primary.client_mac, sizeof(config->primary.client_mac), "%s", value);
    } else if(strcmp(key, "primary_channel") == 0) {
        config->primary.channel = (uint8_t)strtoul(value, NULL, 10);
    } else if(strcmp(key, "secondary_ssid") == 0) {
        snprintf(config->secondary.ssid, sizeof(config->secondary.ssid), "%s", value);
    } else if(strcmp(key, "secondary_bssid") == 0) {
        snprintf(config->secondary.bssid, sizeof(config->secondary.bssid), "%s", value);
    } else if(strcmp(key, "secondary_client_mac") == 0) {
        snprintf(config->secondary.client_mac, sizeof(config->secondary.client_mac), "%s", value);
    } else if(strcmp(key, "secondary_channel") == 0) {
        config->secondary.channel = (uint8_t)strtoul(value, NULL, 10);
    }
}

bool flippergotchi_active_targets_config_load(
    Storage* storage,
    FlipperGotchiActiveTargetsConfig* config) {
    if(!storage || !config) return false;

    flippergotchi_active_targets_config_reset(config);

    File* file = storage_file_alloc(storage);
    if(!file) return false;

    bool ok = false;
    char line[160];
    if(storage_file_open(
           file,
           FLIPPERGOTCHI_ACTIVE_TARGETS_CONFIG_FILE,
           FSAM_READ,
           FSOM_OPEN_EXISTING)) {
        size_t line_len = 0;
        char ch = '\0';
        while(storage_file_read(file, &ch, 1) == 1) {
            if(ch == '\r') continue;
            if(ch != '\n' && line_len + 1 < sizeof(line)) {
                line[line_len++] = ch;
                continue;
            }

            line[line_len] = '\0';
            line_len = 0;
            flippergotchi_active_targets_trim(line);
            if(line[0] == '\0' || line[0] == '#') continue;

            char* equals = strchr(line, '=');
            if(!equals) continue;
            *equals = '\0';

            char* key = line;
            char* value = equals + 1;
            flippergotchi_active_targets_trim(key);
            flippergotchi_active_targets_trim(value);
            flippergotchi_active_targets_apply_value(config, key, value);
        }

        if(line_len > 0) {
            line[line_len] = '\0';
            flippergotchi_active_targets_trim(line);
            if(line[0] != '\0' && line[0] != '#') {
                char* equals = strchr(line, '=');
                if(equals) {
                    *equals = '\0';
                    char* key = line;
                    char* value = equals + 1;
                    flippergotchi_active_targets_trim(key);
                    flippergotchi_active_targets_trim(value);
                    flippergotchi_active_targets_apply_value(config, key, value);
                }
            }
        }

        storage_file_close(file);
        ok = true;
    }

    storage_file_free(file);
    return ok;
}

bool flippergotchi_active_targets_config_save(
    Storage* storage,
    const FlipperGotchiActiveTargetsConfig* config) {
    if(!storage || !config) return false;

    if(!storage_simply_mkdir(storage, EXT_PATH("apps_data"))) return false;
    if(!storage_simply_mkdir(storage, EXT_PATH("apps_data/flippergotchi"))) return false;

    File* file = storage_file_alloc(storage);
    if(!file) return false;

    bool ok = false;
    if(storage_file_open(
           file,
           FLIPPERGOTCHI_ACTIVE_TARGETS_CONFIG_FILE,
           FSAM_WRITE,
           FSOM_CREATE_ALWAYS)) {
        char text[512];
        int len = snprintf(
            text,
            sizeof(text),
            "primary_ssid=%s\nprimary_bssid=%s\nprimary_client_mac=%s\nprimary_channel=%u\n"
            "secondary_ssid=%s\nsecondary_bssid=%s\nsecondary_client_mac=%s\nsecondary_channel=%u\n",
            config->primary.ssid,
            config->primary.bssid,
            config->primary.client_mac,
            (unsigned int)config->primary.channel,
            config->secondary.ssid,
            config->secondary.bssid,
            config->secondary.client_mac,
            (unsigned int)config->secondary.channel);
        if(len > 0 && (size_t)len < sizeof(text)) {
            ok = storage_file_write(file, text, (size_t)len) == (size_t)len;
            if(ok) storage_file_sync(file);
        }
        storage_file_close(file);
    }

    storage_file_free(file);
    return ok;
}
