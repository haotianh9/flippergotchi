#pragma once

#include <furi.h>
#include <storage/storage.h>

#define FLIPPERGOTCHI_WIFI_PROFILES_FILE EXT_PATH("apps_data/flippergotchi/wifi_profiles.txt")
#define FLIPPERGOTCHI_WIFI_PROFILE_MAX (8)
#define FLIPPERGOTCHI_WIFI_SSID_SIZE (64)
#define FLIPPERGOTCHI_WIFI_PASSWORD_SIZE (64)

typedef struct {
    char ssid[FLIPPERGOTCHI_WIFI_SSID_SIZE];
    char password[FLIPPERGOTCHI_WIFI_PASSWORD_SIZE];
} FlipperGotchiWiFiProfile;

typedef struct FlipperGotchiWiFiProfiles FlipperGotchiWiFiProfiles;

FlipperGotchiWiFiProfiles* flippergotchi_wifi_profiles_alloc(Storage* storage);

void flippergotchi_wifi_profiles_free(FlipperGotchiWiFiProfiles* profiles);

bool flippergotchi_wifi_profiles_load(FlipperGotchiWiFiProfiles* profiles);

size_t flippergotchi_wifi_profiles_count(const FlipperGotchiWiFiProfiles* profiles);

const FlipperGotchiWiFiProfile* flippergotchi_wifi_profiles_get(
    const FlipperGotchiWiFiProfiles* profiles,
    size_t index);

int32_t flippergotchi_wifi_profiles_selected_index(const FlipperGotchiWiFiProfiles* profiles);

const FlipperGotchiWiFiProfile* flippergotchi_wifi_profiles_selected(
    const FlipperGotchiWiFiProfiles* profiles);

bool flippergotchi_wifi_profiles_select(FlipperGotchiWiFiProfiles* profiles, size_t index);

bool flippergotchi_wifi_profiles_add(
    FlipperGotchiWiFiProfiles* profiles,
    const char* ssid,
    const char* password,
    bool select_after_add);

bool flippergotchi_wifi_profiles_update(
    FlipperGotchiWiFiProfiles* profiles,
    size_t index,
    const char* ssid,
    const char* password);

bool flippergotchi_wifi_profiles_remove(FlipperGotchiWiFiProfiles* profiles, size_t index);
