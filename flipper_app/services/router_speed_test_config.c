#include "router_speed_test_config.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void flippergotchi_router_speed_test_trim(char* text) {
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

void flippergotchi_router_speed_test_config_reset(
    FlipperGotchiRouterSpeedTestConfig* config) {
    if(!config) return;

    memset(config, 0, sizeof(*config));
    config->duration_ms = 5000;
    config->tcp_enabled = false;
    config->valid = false;
}

bool flippergotchi_router_speed_test_config_load(
    Storage* storage,
    FlipperGotchiRouterSpeedTestConfig* config) {
    if(!storage || !config) return false;

    flippergotchi_router_speed_test_config_reset(config);

    File* file = storage_file_alloc(storage);
    if(!file) return false;

    bool ok = false;
    char line[128];

    if(storage_file_open(
           file,
           FLIPPERGOTCHI_ROUTER_SPEED_TEST_CONFIG_FILE,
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
            flippergotchi_router_speed_test_trim(line);
            if(line[0] == '\0' || line[0] == '#') continue;

            char* equals = strchr(line, '=');
            if(!equals) continue;
            *equals = '\0';

            char* key = line;
            char* value = equals + 1;
            flippergotchi_router_speed_test_trim(key);
            flippergotchi_router_speed_test_trim(value);

            if(strcmp(key, "target_ip") == 0) {
                snprintf(config->target_ip, sizeof(config->target_ip), "%s", value);
            } else if(strcmp(key, "udp_port") == 0) {
                config->udp_port = (uint16_t)strtoul(value, NULL, 10);
            } else if(strcmp(key, "tcp_port") == 0) {
                config->tcp_port = (uint16_t)strtoul(value, NULL, 10);
            } else if(strcmp(key, "duration_ms") == 0) {
                uint32_t duration = (uint32_t)strtoul(value, NULL, 10);
                if(duration > 0) config->duration_ms = duration;
            } else if(strcmp(key, "tcp_enabled") == 0) {
                config->tcp_enabled = (strcmp(value, "1") == 0) ||
                                      (strcmp(value, "true") == 0) ||
                                      (strcmp(value, "yes") == 0);
            }
        }

        if(line_len > 0) {
            line[line_len] = '\0';
            flippergotchi_router_speed_test_trim(line);
            if(line[0] != '\0' && line[0] != '#') {
                char* equals = strchr(line, '=');
                if(equals) {
                    *equals = '\0';

                    char* key = line;
                    char* value = equals + 1;
                    flippergotchi_router_speed_test_trim(key);
                    flippergotchi_router_speed_test_trim(value);

                    if(strcmp(key, "target_ip") == 0) {
                        snprintf(config->target_ip, sizeof(config->target_ip), "%s", value);
                    } else if(strcmp(key, "udp_port") == 0) {
                        config->udp_port = (uint16_t)strtoul(value, NULL, 10);
                    } else if(strcmp(key, "tcp_port") == 0) {
                        config->tcp_port = (uint16_t)strtoul(value, NULL, 10);
                    } else if(strcmp(key, "duration_ms") == 0) {
                        uint32_t duration = (uint32_t)strtoul(value, NULL, 10);
                        if(duration > 0) config->duration_ms = duration;
                    } else if(strcmp(key, "tcp_enabled") == 0) {
                        config->tcp_enabled = (strcmp(value, "1") == 0) ||
                                              (strcmp(value, "true") == 0) ||
                                              (strcmp(value, "yes") == 0);
                    }
                }
            }
        }

        storage_file_close(file);
        ok = config->target_ip[0] != '\0' && config->udp_port > 0;
        config->valid = ok;
    }

    storage_file_free(file);
    return ok;
}

bool flippergotchi_router_speed_test_config_save(
    Storage* storage,
    const FlipperGotchiRouterSpeedTestConfig* config) {
    if(!storage || !config) return false;

    if(!storage_simply_mkdir(storage, EXT_PATH("apps_data"))) return false;
    if(!storage_simply_mkdir(storage, EXT_PATH("apps_data/flippergotchi"))) return false;

    File* file = storage_file_alloc(storage);
    if(!file) return false;

    bool ok = false;
    if(storage_file_open(
           file,
           FLIPPERGOTCHI_ROUTER_SPEED_TEST_CONFIG_FILE,
           FSAM_WRITE,
           FSOM_CREATE_ALWAYS)) {
        char text[256];
        int len = snprintf(
            text,
            sizeof(text),
            "target_ip=%s\nudp_port=%u\ntcp_port=%u\nduration_ms=%lu\ntcp_enabled=%s\n",
            config->target_ip,
            (unsigned int)config->udp_port,
            (unsigned int)config->tcp_port,
            (unsigned long)config->duration_ms,
            config->tcp_enabled ? "true" : "false");
        if(len > 0 && (size_t)len < sizeof(text)) {
            ok = storage_file_write(file, text, (size_t)len) == (size_t)len;
            if(ok) {
                storage_file_sync(file);
            }
        }
        storage_file_close(file);
    }

    storage_file_free(file);
    return ok;
}
