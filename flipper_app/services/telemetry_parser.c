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

static const char* flippergotchi_skip_uart_prefix(const char* line) {
    if(!line) return line;

    while(*line == ' ' || *line == '\t' || *line == '>') {
        line++;
    }

    return line;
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

    return true;
}

bool flippergotchi_telemetry_parse_line(const char* line, FlipperGotchiTelemetry* telemetry) {
    if(!line || !telemetry) return false;

    line = flippergotchi_skip_uart_prefix(line);
    if(!line || line[0] == '\0') {
        flippergotchi_telemetry_reset(telemetry);
        return false;
    }

    if(flippergotchi_telemetry_parse_csi_summary(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_sniffbeacon(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_list_ap(line, telemetry)) return true;

    flippergotchi_telemetry_reset(telemetry);
    return false;
}
