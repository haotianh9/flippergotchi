#include "wifi_profiles.h"

#include "storage_log.h"

#include <stdio.h>
#include <string.h>

#define FLIPPERGOTCHI_WIFI_PROFILE_LINE_SIZE (264)
#define FLIPPERGOTCHI_WIFI_PROFILE_ESC_SIZE (130)

struct FlipperGotchiWiFiProfiles {
    Storage* storage;
    FlipperGotchiWiFiProfile profiles[FLIPPERGOTCHI_WIFI_PROFILE_MAX];
    size_t count;
    int32_t selected_index;
};

static bool flippergotchi_wifi_profiles_unescape(
    const char* src,
    char* dest,
    size_t dest_size);

static bool flippergotchi_wifi_profiles_split_line(
    char* line,
    char** ssid_part,
    char** password_part);

static void flippergotchi_wifi_profiles_try_parse_line(
    FlipperGotchiWiFiProfiles* profiles,
    char* line_buf,
    size_t line_len) {
    if(!profiles || !line_buf) return;

    if(line_len < 3 || profiles->count >= FLIPPERGOTCHI_WIFI_PROFILE_MAX ||
       (line_buf[0] != '0' && line_buf[0] != '1') || line_buf[1] != '|') {
        return;
    }

    char* ssid_part = NULL;
    char* password_part = NULL;
    if(!flippergotchi_wifi_profiles_split_line(line_buf + 2, &ssid_part, &password_part)) {
        return;
    }

    FlipperGotchiWiFiProfile* profile = &profiles->profiles[profiles->count];
    if(flippergotchi_wifi_profiles_unescape(ssid_part, profile->ssid, sizeof(profile->ssid)) &&
       flippergotchi_wifi_profiles_unescape(
           password_part, profile->password, sizeof(profile->password))) {
        if(line_buf[0] == '1') {
            profiles->selected_index = (int32_t)profiles->count;
        }
        profiles->count++;
    }
}

static void flippergotchi_wifi_profiles_reset(FlipperGotchiWiFiProfiles* profiles) {
    if(!profiles) return;

    memset(profiles->profiles, 0, sizeof(profiles->profiles));
    profiles->count = 0;
    profiles->selected_index = -1;
}

static bool flippergotchi_wifi_profiles_escape(
    const char* src,
    char* dest,
    size_t dest_size) {
    if(!dest || dest_size == 0) return false;

    size_t out = 0;
    for(size_t i = 0; src && src[i] != '\0'; i++) {
        char c = src[i];
        const char* replacement = NULL;
        switch(c) {
        case '\\':
            replacement = "\\\\";
            break;
        case '|':
            replacement = "\\|";
            break;
        case '\n':
            replacement = "\\n";
            break;
        case '\r':
            replacement = "\\r";
            break;
        case '\t':
            replacement = "\\t";
            break;
        default:
            break;
        }

        if(replacement) {
            size_t len = strlen(replacement);
            if(out + len + 1 >= dest_size) return false;
            memcpy(dest + out, replacement, len);
            out += len;
        } else {
            if(out + 2 >= dest_size) return false;
            dest[out++] = c;
        }
    }

    dest[out] = '\0';
    return true;
}

static bool flippergotchi_wifi_profiles_unescape(
    const char* src,
    char* dest,
    size_t dest_size) {
    if(!dest || dest_size == 0) return false;

    size_t out = 0;
    for(size_t i = 0; src && src[i] != '\0'; i++) {
        char c = src[i];
        if(c == '\\' && src[i + 1] != '\0') {
            i++;
            switch(src[i]) {
            case '\\':
            case '|':
                c = src[i];
                break;
            case 'n':
                c = '\n';
                break;
            case 'r':
                c = '\r';
                break;
            case 't':
                c = '\t';
                break;
            default:
                c = src[i];
                break;
            }
        }

        if(out + 1 >= dest_size) return false;
        dest[out++] = c;
    }

    dest[out] = '\0';
    return true;
}

static bool flippergotchi_wifi_profiles_split_line(
    char* line,
    char** ssid_part,
    char** password_part) {
    if(!line || !ssid_part || !password_part) return false;

    bool escaped = false;
    char* separator = NULL;
    for(char* cursor = line; *cursor != '\0'; cursor++) {
        if(escaped) {
            escaped = false;
            continue;
        }
        if(*cursor == '\\') {
            escaped = true;
            continue;
        }
        if(*cursor == '|') {
            separator = cursor;
            break;
        }
    }

    if(!separator) return false;

    *separator = '\0';
    *ssid_part = line;
    *password_part = separator + 1;
    return true;
}

static bool flippergotchi_wifi_profiles_save(FlipperGotchiWiFiProfiles* profiles) {
    if(!profiles || !profiles->storage) return false;

    if(!storage_simply_mkdir(profiles->storage, EXT_PATH("apps_data"))) return false;
    if(!storage_simply_mkdir(profiles->storage, FLIPPERGOTCHI_APP_FOLDER)) return false;

    File* file = storage_file_alloc(profiles->storage);
    if(!file) return false;

    if(!storage_file_open(
           file, FLIPPERGOTCHI_WIFI_PROFILES_FILE, FSAM_WRITE, FSOM_CREATE_ALWAYS)) {
        storage_file_free(file);
        return false;
    }

    char ssid_buf[FLIPPERGOTCHI_WIFI_PROFILE_ESC_SIZE];
    char password_buf[FLIPPERGOTCHI_WIFI_PROFILE_ESC_SIZE];
    char line_buf[FLIPPERGOTCHI_WIFI_PROFILE_LINE_SIZE];
    bool ok = true;

    for(size_t i = 0; i < profiles->count; i++) {
        if(!flippergotchi_wifi_profiles_escape(
               profiles->profiles[i].ssid, ssid_buf, sizeof(ssid_buf)) ||
           !flippergotchi_wifi_profiles_escape(
               profiles->profiles[i].password, password_buf, sizeof(password_buf))) {
            ok = false;
            break;
        }

        int len = snprintf(
            line_buf,
            sizeof(line_buf),
            "%c|%s|%s\n",
            profiles->selected_index == (int32_t)i ? '1' : '0',
            ssid_buf,
            password_buf);
        if(len <= 0 || (size_t)len >= sizeof(line_buf) ||
           storage_file_write(file, line_buf, len) != (size_t)len) {
            ok = false;
            break;
        }
    }

    if(ok) storage_file_sync(file);
    storage_file_close(file);
    storage_file_free(file);
    return ok;
}

FlipperGotchiWiFiProfiles* flippergotchi_wifi_profiles_alloc(Storage* storage) {
    if(!storage) return NULL;

    FlipperGotchiWiFiProfiles* profiles = malloc(sizeof(FlipperGotchiWiFiProfiles));
    if(!profiles) return NULL;

    profiles->storage = storage;
    flippergotchi_wifi_profiles_reset(profiles);
    return profiles;
}

void flippergotchi_wifi_profiles_free(FlipperGotchiWiFiProfiles* profiles) {
    if(!profiles) return;
    free(profiles);
}

bool flippergotchi_wifi_profiles_load(FlipperGotchiWiFiProfiles* profiles) {
    if(!profiles || !profiles->storage) return false;

    flippergotchi_wifi_profiles_reset(profiles);

    if(!storage_file_exists(profiles->storage, FLIPPERGOTCHI_WIFI_PROFILES_FILE)) {
        return flippergotchi_wifi_profiles_save(profiles);
    }

    File* file = storage_file_alloc(profiles->storage);
    if(!file) return false;

    if(!storage_file_open(
           file, FLIPPERGOTCHI_WIFI_PROFILES_FILE, FSAM_READ, FSOM_OPEN_EXISTING)) {
        storage_file_free(file);
        return false;
    }

    char line_buf[FLIPPERGOTCHI_WIFI_PROFILE_LINE_SIZE];
    size_t line_len = 0;
    uint8_t ch = 0;
    while(storage_file_read(file, &ch, 1) == 1) {
        if(ch == '\r') continue;

        if(ch == '\n') {
            line_buf[line_len] = '\0';
            flippergotchi_wifi_profiles_try_parse_line(profiles, line_buf, line_len);
            line_len = 0;
            continue;
        }

        if(line_len + 1 < sizeof(line_buf)) {
            line_buf[line_len++] = (char)ch;
        }
    }

    if(line_len > 0) {
        line_buf[line_len] = '\0';
        flippergotchi_wifi_profiles_try_parse_line(profiles, line_buf, line_len);
    }

    storage_file_close(file);
    storage_file_free(file);

    if(profiles->count > 0 && profiles->selected_index < 0) {
        profiles->selected_index = 0;
    }

    return true;
}

size_t flippergotchi_wifi_profiles_count(const FlipperGotchiWiFiProfiles* profiles) {
    return profiles ? profiles->count : 0;
}

const FlipperGotchiWiFiProfile* flippergotchi_wifi_profiles_get(
    const FlipperGotchiWiFiProfiles* profiles,
    size_t index) {
    if(!profiles || index >= profiles->count) return NULL;
    return &profiles->profiles[index];
}

int32_t flippergotchi_wifi_profiles_selected_index(const FlipperGotchiWiFiProfiles* profiles) {
    return profiles ? profiles->selected_index : -1;
}

const FlipperGotchiWiFiProfile* flippergotchi_wifi_profiles_selected(
    const FlipperGotchiWiFiProfiles* profiles) {
    if(!profiles || profiles->selected_index < 0 ||
       (size_t)profiles->selected_index >= profiles->count) {
        return NULL;
    }

    return &profiles->profiles[profiles->selected_index];
}

bool flippergotchi_wifi_profiles_select(FlipperGotchiWiFiProfiles* profiles, size_t index) {
    if(!profiles || index >= profiles->count) return false;

    profiles->selected_index = (int32_t)index;
    return flippergotchi_wifi_profiles_save(profiles);
}

bool flippergotchi_wifi_profiles_add(
    FlipperGotchiWiFiProfiles* profiles,
    const char* ssid,
    const char* password,
    bool select_after_add) {
    if(!profiles || !ssid || profiles->count >= FLIPPERGOTCHI_WIFI_PROFILE_MAX) return false;

    FlipperGotchiWiFiProfile* profile = &profiles->profiles[profiles->count];
    strlcpy(profile->ssid, ssid, sizeof(profile->ssid));
    strlcpy(profile->password, password ? password : "", sizeof(profile->password));
    if(select_after_add || profiles->selected_index < 0) {
        profiles->selected_index = (int32_t)profiles->count;
    }
    profiles->count++;
    return flippergotchi_wifi_profiles_save(profiles);
}

bool flippergotchi_wifi_profiles_update(
    FlipperGotchiWiFiProfiles* profiles,
    size_t index,
    const char* ssid,
    const char* password) {
    if(!profiles || index >= profiles->count || !ssid) return false;

    strlcpy(profiles->profiles[index].ssid, ssid, sizeof(profiles->profiles[index].ssid));
    strlcpy(
        profiles->profiles[index].password,
        password ? password : "",
        sizeof(profiles->profiles[index].password));
    return flippergotchi_wifi_profiles_save(profiles);
}

bool flippergotchi_wifi_profiles_remove(FlipperGotchiWiFiProfiles* profiles, size_t index) {
    if(!profiles || index >= profiles->count) return false;

    for(size_t i = index; i + 1 < profiles->count; i++) {
        profiles->profiles[i] = profiles->profiles[i + 1];
    }
    memset(&profiles->profiles[profiles->count - 1], 0, sizeof(profiles->profiles[0]));
    profiles->count--;

    if(profiles->count == 0) {
        profiles->selected_index = -1;
    } else if(profiles->selected_index >= (int32_t)profiles->count) {
        profiles->selected_index = (int32_t)profiles->count - 1;
    } else if((size_t)profiles->selected_index > index) {
        profiles->selected_index--;
    } else if((size_t)profiles->selected_index == index) {
        profiles->selected_index = index >= profiles->count ? (int32_t)profiles->count - 1 :
                                                             (int32_t)index;
    }

    return flippergotchi_wifi_profiles_save(profiles);
}
