#include "telemetry_parser.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static bool flippergotchi_is_hex_digit(char c) {
    return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'F') || (c >= 'a' && c <= 'f');
}

static bool flippergotchi_is_hex_byte_token(const char* token) {
    return token && strlen(token) == 2 && flippergotchi_is_hex_digit(token[0]) &&
           flippergotchi_is_hex_digit(token[1]);
}

static bool flippergotchi_parse_int_field(const char* line, const char* prefix, int* out) {
    if(!line || !prefix || !out) return false;

    const char* start = strstr(line, prefix);
    if(!start) return false;

    return sscanf(start + strlen(prefix), "%d", out) == 1;
}

static bool flippergotchi_parse_string_field(
    const char* line,
    const char* prefix,
    char* out,
    size_t out_size) {
    if(!line || !prefix || !out || out_size == 0) return false;

    const char* start = strstr(line, prefix);
    if(!start) return false;

    start += strlen(prefix);
    char quote = '\0';
    if(*start == '"' || *start == '\'') {
        quote = *start;
        start++;
    }

    size_t len = 0;
    while(start[len] != '\0') {
        if(quote != '\0') {
            if(start[len] == quote) break;
        } else if(start[len] == ' ' || start[len] == '\r' || start[len] == '\n') {
            break;
        }
        len++;
    }

    if(len >= out_size) len = out_size - 1;
    memcpy(out, start, len);
    out[len] = '\0';
    return len > 0;
}

static const char* flippergotchi_skip_uart_prefix(const char* line) {
    if(!line) return line;

    while(*line == ' ' || *line == '\t' || *line == '>') {
        line++;
    }

    return line;
}

static const char* flippergotchi_find_record_start(const char* line, const char* marker) {
    if(!line || !marker || marker[0] == '\0') return NULL;

    const char* trimmed = flippergotchi_skip_uart_prefix(line);
    const char* found = strstr(trimmed, marker);
    return found ? found : trimmed;
}

void flippergotchi_telemetry_reset(FlipperGotchiTelemetry* telemetry) {
    if(!telemetry) return;

    telemetry->valid = false;
    telemetry->kind = FlipperGotchiTelemetryKindUnknown;
    telemetry->channel = 0;
    telemetry->rssi = 0;
    telemetry->bssid[0] = '\0';
    telemetry->ssid[0] = '\0';
    telemetry->csi_len = 0;
    telemetry->csi_amp_mean_x100 = 0;
    telemetry->csi_amp_std_x100 = 0;
    telemetry->noise_floor = 0;
    telemetry->csi_first_word_invalid = false;
    telemetry->csi_source[0] = '\0';
    telemetry->api_version = 0;
    telemetry->capability_csi = false;
    telemetry->capability_wifi_session = false;
    telemetry->capability_link_rssi = false;
    telemetry->capability_raw_csi = false;
    telemetry->session_active = false;
    telemetry->status[0] = '\0';
    telemetry->detail[0] = '\0';
    telemetry->ip[0] = '\0';
}

static void flippergotchi_copy_trimmed_ssid(char* dest, size_t dest_size, const char* src) {
    if(dest_size == 0) return;

    size_t len = strlen(src);
    while(len > 0 && (src[len - 1] == '\r' || src[len - 1] == '\n' || src[len - 1] == ' ')) {
        len--;
    }

    if(len >= dest_size) len = dest_size - 1;
    memcpy(dest, src, len);
    dest[len] = '\0';
}

static void flippergotchi_strip_trailing_beacon_bytes(char* ssid) {
    char* second_space = strrchr(ssid, ' ');
    if(!second_space) return;

    const char* second_token = second_space + 1;
    *second_space = '\0';

    char* first_space = strrchr(ssid, ' ');
    if(!first_space) {
        *second_space = ' ';
        return;
    }

    const char* first_token = first_space + 1;
    if(flippergotchi_is_hex_byte_token(first_token) &&
       flippergotchi_is_hex_byte_token(second_token)) {
        *first_space = '\0';
    } else {
        *second_space = ' ';
    }
}

static bool
    flippergotchi_telemetry_parse_sniffbeacon(const char* line, FlipperGotchiTelemetry* out) {
    int rssi = 0;
    int channel = 0;
    char bssid[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];

    const char* essid = strstr(line, " ESSID: ");
    if(!essid) return false;

    int matched = sscanf(line, "%d Ch: %d %17s", &rssi, &channel, bssid);
    if(matched != 3) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindBeacon;
    out->rssi = rssi;
    out->channel = channel;
    snprintf(out->bssid, sizeof(out->bssid), "%s", bssid);
    flippergotchi_copy_trimmed_ssid(out->ssid, sizeof(out->ssid), essid + strlen(" ESSID: "));
    flippergotchi_strip_trailing_beacon_bytes(out->ssid);
    return true;
}

static bool flippergotchi_telemetry_parse_list_ap(const char* line, FlipperGotchiTelemetry* out) {
    const char* channel_start = strstr(line, "[CH:");
    if(!channel_start) return false;

    const char* channel_end = strchr(channel_start, ']');
    if(!channel_end || channel_end[1] != ' ') return false;

    char line_copy[128];
    snprintf(line_copy, sizeof(line_copy), "%s", line);

    char* selected_suffix = strstr(line_copy, " (selected)");
    if(selected_suffix) {
        *selected_suffix = '\0';
    }

    channel_start = strstr(line_copy, "[CH:");
    channel_end = strchr(channel_start, ']');

    const char* ssid_start = channel_end + 2;
    const char* last_space = strrchr(ssid_start, ' ');
    if(!last_space) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindScanAp;
    out->channel = atoi(channel_start + strlen("[CH:"));
    out->rssi = atoi(last_space + 1);
    size_t ssid_len = (size_t)(last_space - ssid_start);
    if(ssid_len >= sizeof(out->ssid)) ssid_len = sizeof(out->ssid) - 1;
    memcpy(out->ssid, ssid_start, ssid_len);
    out->ssid[ssid_len] = '\0';

    return true;
}

static bool flippergotchi_telemetry_parse_csi_summary(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "CSI_SUM");
    if(!line || strncmp(line, "CSI_SUM", strlen("CSI_SUM")) != 0) return false;

    int channel = 0;
    int rssi = 0;
    int csi_len = 0;
    int amp_mean_x100 = 0;
    int amp_std_x100 = 0;
    char mac[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];

    int matched = sscanf(
        line,
        "CSI_SUM CH:%d RSSI:%d MAC:%17s LEN:%d AMP_MEAN_X100:%d AMP_STD_X100:%d",
        &channel,
        &rssi,
        mac,
        &csi_len,
        &amp_mean_x100,
        &amp_std_x100);
    if(matched != 6) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindCsiSummary;
    out->channel = channel;
    out->rssi = rssi;
    out->csi_len = csi_len;
    out->csi_amp_mean_x100 = amp_mean_x100;
    out->csi_amp_std_x100 = amp_std_x100;
    snprintf(out->bssid, sizeof(out->bssid), "%s", mac);

    int noise_floor = 0;
    if(flippergotchi_parse_int_field(line, "NF:", &noise_floor)) {
        out->noise_floor = noise_floor;
    }

    int first_word_invalid = 0;
    if(flippergotchi_parse_int_field(line, "FWI:", &first_word_invalid)) {
        out->csi_first_word_invalid = first_word_invalid != 0;
    }

    if(!flippergotchi_parse_string_field(
           line, "SRC:", out->csi_source, sizeof(out->csi_source))) {
        snprintf(out->csi_source, sizeof(out->csi_source), "%s", "legacy");
    }

    return true;
}

static bool flippergotchi_telemetry_parse_fgcap(const char* line, FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "FGCAP API:");
    if(!line || strncmp(line, "FGCAP API:", strlen("FGCAP API:")) != 0) return false;

    int api_version = 0;
    if(sscanf(line, "FGCAP API:%d", &api_version) != 1) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindCapabilities;
    out->api_version = api_version;
    out->capability_csi = strstr(line, "CSI") != NULL;
    out->capability_wifi_session = strstr(line, "WIFI_SESSION") != NULL;
    out->capability_link_rssi = strstr(line, "LINK_RSSI") != NULL;
    out->capability_raw_csi = strstr(line, "RAW_CSI") != NULL;
    snprintf(out->status, sizeof(out->status), "%s", "capability");
    return true;
}

static bool flippergotchi_telemetry_parse_rssi_link(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "RSSI_LINK");
    if(!line || strncmp(line, "RSSI_LINK", strlen("RSSI_LINK")) != 0) return false;

    int rssi = 0;
    if(sscanf(line, "RSSI_LINK RSSI:%d", &rssi) != 1) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindLinkRssi;
    out->rssi = rssi;
    flippergotchi_parse_int_field(line, "CH:", &out->channel);
    flippergotchi_parse_string_field(line, "SSID:", out->ssid, sizeof(out->ssid));
    flippergotchi_parse_string_field(line, "IP:", out->ip, sizeof(out->ip));
    snprintf(out->status, sizeof(out->status), "%s", "link");
    out->session_active = true;
    return true;
}

static bool flippergotchi_telemetry_parse_wifi_status(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "WIFI_STATUS");
    if(!line || strncmp(line, "WIFI_STATUS", strlen("WIFI_STATUS")) != 0) return false;

    char state[FLIPPERGOTCHI_TELEMETRY_STATUS_SIZE];
    if(!flippergotchi_parse_string_field(line, "STATE:", state, sizeof(state))) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindWifiStatus;
    snprintf(out->status, sizeof(out->status), "%s", state);
    flippergotchi_parse_string_field(line, "SSID:", out->ssid, sizeof(out->ssid));
    flippergotchi_parse_string_field(line, "IP:", out->ip, sizeof(out->ip));
    flippergotchi_parse_int_field(line, "CH:", &out->channel);
    flippergotchi_parse_int_field(line, "RSSI:", &out->rssi);
    int session_active = 0;
    if(flippergotchi_parse_int_field(line, "SESSION:", &session_active)) {
        out->session_active = session_active != 0;
    }
    return true;
}

static bool flippergotchi_telemetry_parse_wifi_event(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "WIFI_EVENT");
    if(!line || strncmp(line, "WIFI_EVENT", strlen("WIFI_EVENT")) != 0) return false;

    char event_name[FLIPPERGOTCHI_TELEMETRY_STATUS_SIZE];
    if(!flippergotchi_parse_string_field(line, "EVENT:", event_name, sizeof(event_name))) {
        return false;
    }

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindWifiEvent;
    snprintf(out->status, sizeof(out->status), "%s", event_name);
    flippergotchi_parse_string_field(line, "SSID:", out->ssid, sizeof(out->ssid));
    flippergotchi_parse_string_field(line, "DETAIL:", out->detail, sizeof(out->detail));
    flippergotchi_parse_int_field(line, "CH:", &out->channel);
    flippergotchi_parse_int_field(line, "RSSI:", &out->rssi);
    return true;
}

bool flippergotchi_telemetry_parse_line(const char* line, FlipperGotchiTelemetry* telemetry) {
    if(!line || !telemetry) return false;

    line = flippergotchi_skip_uart_prefix(line);
    if(!line || line[0] == '\0') {
        flippergotchi_telemetry_reset(telemetry);
        return false;
    }

    if(flippergotchi_telemetry_parse_fgcap(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_rssi_link(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_wifi_status(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_wifi_event(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_csi_summary(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_sniffbeacon(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_list_ap(line, telemetry)) return true;

    flippergotchi_telemetry_reset(telemetry);
    return false;
}
