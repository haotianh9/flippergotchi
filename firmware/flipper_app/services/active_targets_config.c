#include "active_targets_config.h"

#include "text_util.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void flippergotchi_active_targets_config_reset(FlipperGotchiActiveTargetsConfig* config) {
    if(!config) return;

    memset(config, 0, sizeof(*config));
    strlcpy(config->primary.ssid, FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID, sizeof(config->primary.ssid));
    strlcpy(config->primary.bssid, FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID, sizeof(config->primary.bssid));
    strlcpy(
        config->primary.client_mac,
        FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC,
        sizeof(config->primary.client_mac));
    config->primary.channel = FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL;

    strlcpy(
        config->secondary.ssid,
        FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID_2,
        sizeof(config->secondary.ssid));
    strlcpy(
        config->secondary.bssid,
        FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID_2,
        sizeof(config->secondary.bssid));
    strlcpy(
        config->secondary.client_mac,
        FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC_2,
        sizeof(config->secondary.client_mac));
    config->secondary.channel = FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL_2;
    config->protocol_lab_authorized = false;
}

static void flippergotchi_active_targets_apply_value(
    void* ctx,
    const char* key,
    const char* value) {
    FlipperGotchiActiveTargetsConfig* config = ctx;
    if(!config || !key || !value) return;

    if(strcmp(key, "primary_ssid") == 0) {
        strlcpy(config->primary.ssid, value, sizeof(config->primary.ssid));
    } else if(strcmp(key, "primary_bssid") == 0) {
        strlcpy(config->primary.bssid, value, sizeof(config->primary.bssid));
    } else if(strcmp(key, "primary_client_mac") == 0) {
        strlcpy(config->primary.client_mac, value, sizeof(config->primary.client_mac));
    } else if(strcmp(key, "primary_channel") == 0) {
        config->primary.channel = (uint8_t)strtoul(value, NULL, 10);
    } else if(strcmp(key, "secondary_ssid") == 0) {
        strlcpy(config->secondary.ssid, value, sizeof(config->secondary.ssid));
    } else if(strcmp(key, "secondary_bssid") == 0) {
        strlcpy(config->secondary.bssid, value, sizeof(config->secondary.bssid));
    } else if(strcmp(key, "secondary_client_mac") == 0) {
        strlcpy(config->secondary.client_mac, value, sizeof(config->secondary.client_mac));
    } else if(strcmp(key, "secondary_channel") == 0) {
        config->secondary.channel = (uint8_t)strtoul(value, NULL, 10);
    } else if(strcmp(key, "protocol_lab_authorized") == 0) {
        config->protocol_lab_authorized = flippergotchi_str_parse_bool(value);
    }
}

bool flippergotchi_active_targets_config_load(
    Storage* storage,
    FlipperGotchiActiveTargetsConfig* config) {
    if(!storage || !config) return false;
    flippergotchi_active_targets_config_reset(config);
    return flippergotchi_kv_file_load(
        storage,
        FLIPPERGOTCHI_ACTIVE_TARGETS_CONFIG_FILE,
        flippergotchi_active_targets_apply_value,
        config);
}

bool flippergotchi_active_targets_config_save(
    Storage* storage,
    const FlipperGotchiActiveTargetsConfig* config) {
    if(!storage || !config) return false;

    char text[384];
    int len = snprintf(
        text,
        sizeof(text),
        "primary_ssid=%s\nprimary_bssid=%s\nprimary_client_mac=%s\nprimary_channel=%u\n"
        "secondary_ssid=%s\nsecondary_bssid=%s\nsecondary_client_mac=%s\nsecondary_channel=%u\n"
        "protocol_lab_authorized=%s\n",
        config->primary.ssid,
        config->primary.bssid,
        config->primary.client_mac,
        (unsigned int)config->primary.channel,
        config->secondary.ssid,
        config->secondary.bssid,
        config->secondary.client_mac,
        (unsigned int)config->secondary.channel,
        config->protocol_lab_authorized ? "1" : "0");
    if(len <= 0 || (size_t)len >= sizeof(text)) return false;
    return flippergotchi_kv_file_save(
        storage, FLIPPERGOTCHI_ACTIVE_TARGETS_CONFIG_FILE, text, (size_t)len);
}
