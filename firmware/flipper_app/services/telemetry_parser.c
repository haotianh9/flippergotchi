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

static bool flippergotchi_parse_uint_field(const char* line, const char* prefix, uint32_t* out) {
    if(!line || !prefix || !out) return false;

    const char* start = strstr(line, prefix);
    if(!start) return false;

    unsigned long value = 0;
    if(sscanf(start + strlen(prefix), "%lu", &value) != 1) return false;
    *out = (uint32_t)value;
    return true;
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
    telemetry->capability_ble = false;
    telemetry->ble_adv_count = 0;
    telemetry->ble_unique_count = 0;
    telemetry->ble_rssi_min = 0;
    telemetry->ble_rssi_max = 0;
    telemetry->ble_rssi_mean = 0;
    telemetry->cell_rat[0] = '\0';
    telemetry->cell_freq_mhz = 0;
    telemetry->cell_detected = false;
    telemetry->cell_pci = 0;
    telemetry->cell_subframe = -1;
    telemetry->cell_papr_x10 = 0;
    telemetry->cell_corr_x1000 = 0;
    telemetry->cell_bursts = 0;
    telemetry->session_active = false;
    telemetry->status[0] = '\0';
    telemetry->detail[0] = '\0';
    telemetry->ip[0] = '\0';
    telemetry->gateway[0] = '\0';
    telemetry->mgmt_frames = 0;
    telemetry->ctrl_frames = 0;
    telemetry->data_frames = 0;
    telemetry->eapol_frames = 0;
    telemetry->fcs_fail_reported = 0;
    telemetry->unique_transmitter_count = 0;
    telemetry->unique_receiver_count = 0;
    telemetry->duration_ms = 0;
    telemetry->throughput_mbps_x100 = 0;
    telemetry->bytes = 0;
    telemetry->target_port = 0;
    telemetry->loss_pct = 0;
    telemetry->rtt_ms = 0;
    telemetry->target_ip[0] = '\0';
    telemetry->result[0] = '\0';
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

static bool
    flippergotchi_telemetry_parse_active_scan(const char* line, FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "FGSCAN RESULT");
    if(!line || strncmp(line, "FGSCAN RESULT", strlen("FGSCAN RESULT")) != 0) return false;

    char type[16];
    int channel = 0;
    int rssi = 0;
    char bssid[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char ssid[FLIPPERGOTCHI_TELEMETRY_SSID_SIZE];

    if(!flippergotchi_parse_string_field(line, "TYPE:", type, sizeof(type)) ||
       strcmp(type, "ACTIVE") != 0) {
        return false;
    }

    if(!flippergotchi_parse_string_field(line, "SSID:", ssid, sizeof(ssid)) ||
       !flippergotchi_parse_string_field(line, "BSSID:", bssid, sizeof(bssid)) ||
       !flippergotchi_parse_int_field(line, "CH:", &channel) ||
       !flippergotchi_parse_int_field(line, "RSSI:", &rssi)) {
        return false;
    }

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindActiveScanAp;
    out->channel = channel;
    out->rssi = rssi;
    snprintf(out->bssid, sizeof(out->bssid), "%s", bssid);
    snprintf(out->ssid, sizeof(out->ssid), "%s", ssid);
    snprintf(out->status, sizeof(out->status), "%s", "active");
    snprintf(out->result, sizeof(out->result), "%s", "seen");
    return true;
}

static bool
    flippergotchi_telemetry_parse_packet_summary(const char* line, FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "FGPKT_SUM");
    if(!line || strncmp(line, "FGPKT_SUM", strlen("FGPKT_SUM")) != 0) return false;

    int channel = 0;
    int rssi_mean = 0;
    if(!flippergotchi_parse_int_field(line, "CH:", &channel) ||
       !flippergotchi_parse_int_field(line, "RSSI_MEAN:", &rssi_mean)) {
        return false;
    }

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindPacketSummary;
    out->channel = channel;
    out->rssi = rssi_mean;
    out->status[0] = '\0';

    int value = 0;
    if(flippergotchi_parse_int_field(line, "MGMT:", &value)) out->mgmt_frames = (uint32_t)value;
    if(flippergotchi_parse_int_field(line, "CTRL:", &value)) out->ctrl_frames = (uint32_t)value;
    if(flippergotchi_parse_int_field(line, "DATA:", &value)) out->data_frames = (uint32_t)value;
    if(flippergotchi_parse_int_field(line, "EAPOL:", &value)) out->eapol_frames = (uint32_t)value;
    if(flippergotchi_parse_int_field(line, "FCS_FAIL:", &value)) {
        out->fcs_fail_reported = (uint32_t)value;
    }
    if(flippergotchi_parse_int_field(line, "UNIQUE_TX:", &value)) {
        out->unique_transmitter_count = (uint32_t)value;
    }
    if(flippergotchi_parse_int_field(line, "UNIQUE_RX:", &value)) {
        out->unique_receiver_count = (uint32_t)value;
    }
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

static bool flippergotchi_flags_has_token(const char* line, const char* token) {
    const char* flags = strstr(line, "FLAGS:");
    if(!flags || !token) return false;
    flags += strlen("FLAGS:");
    size_t tok_len = strlen(token);
    const char* p = flags;
    while(*p != '\0' && *p != ' ' && *p != '\r' && *p != '\n') {
        const char* end = p;
        while(*end != '\0' && *end != ',' && *end != ' ' && *end != '\r' && *end != '\n') {
            end++;
        }
        if((size_t)(end - p) == tok_len && strncmp(p, token, tok_len) == 0) {
            return true;
        }
        if(*end != ',') break;
        p = end + 1;
    }
    return false;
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
    if(strstr(line, "BLE:1") != NULL) {
        out->capability_ble = true;
    } else if(strstr(line, "BLE:0") != NULL) {
        out->capability_ble = false;
    } else {
        out->capability_ble = flippergotchi_flags_has_token(line, "BLE");
    }
    snprintf(out->status, sizeof(out->status), "%s", "capability");
    return true;
}

static bool flippergotchi_telemetry_parse_ble_summary(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "BLE_SUM");
    if(!line || strncmp(line, "BLE_SUM", strlen("BLE_SUM")) != 0) return false;

    unsigned long adv = 0;
    unsigned long uniq = 0;
    int rssi_min = 0;
    int rssi_max = 0;
    int rssi_mean = 0;
    int matched = sscanf(
        line,
        "BLE_SUM ADV:%lu UNIQ:%lu RSSI_MIN:%d RSSI_MAX:%d RSSI_MEAN:%d",
        &adv,
        &uniq,
        &rssi_min,
        &rssi_max,
        &rssi_mean);
    if(matched != 5) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindBleSummary;
    out->ble_adv_count = (uint32_t)adv;
    out->ble_unique_count = (uint32_t)uniq;
    out->ble_rssi_min = rssi_min;
    out->ble_rssi_max = rssi_max;
    out->ble_rssi_mean = rssi_mean;
    out->rssi = rssi_mean;
    snprintf(out->status, sizeof(out->status), "%s", "ble_summary");
    return true;
}

static bool flippergotchi_telemetry_parse_cell_summary(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "CELL_SUM");
    if(!line || strncmp(line, "CELL_SUM", strlen("CELL_SUM")) != 0) return false;

    char rat[8];
    unsigned long freq = 0;
    int det = 0;
    int pci = 0;
    int sf = -1;
    int papr_x10 = 0;
    int corr_x1000 = 0;
    unsigned long bursts = 0;
    int matched = sscanf(
        line,
        "CELL_SUM RAT:%7s FREQ:%lu DET:%d PCI:%d SF:%d PAPR_X10:%d CORR_X1000:%d BURSTS:%lu",
        rat,
        &freq,
        &det,
        &pci,
        &sf,
        &papr_x10,
        &corr_x1000,
        &bursts);
    if(matched != 8) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindCellSummary;
    snprintf(out->cell_rat, sizeof(out->cell_rat), "%s", rat);
    out->cell_freq_mhz = (uint32_t)freq;
    out->cell_detected = det != 0;
    out->cell_pci = pci;
    out->cell_subframe = sf;
    out->cell_papr_x10 = papr_x10;
    out->cell_corr_x1000 = corr_x1000;
    out->cell_bursts = (uint32_t)bursts;
    snprintf(out->status, sizeof(out->status), "%s", "cell_summary");
    return true;
}

static bool flippergotchi_telemetry_parse_sdr_tx(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "FGSDR TX");
    if(!line || strncmp(line, "FGSDR TX", strlen("FGSDR TX")) != 0) return false;

    if(strncmp(line, "FGSDR TX ERR ", strlen("FGSDR TX ERR ")) == 0) {
        char code[24] = "";
        sscanf(line + strlen("FGSDR TX ERR "), "%23s", code);
        flippergotchi_telemetry_reset(out);
        out->valid = true;
        out->kind = FlipperGotchiTelemetryKindSdrTxSummary;
        snprintf(out->status, sizeof(out->status), "%s", "sdr_tx_err");
        snprintf(out->detail, sizeof(out->detail), "%s", code);
        return true;
    }

    unsigned long freq = 0;
    char wf[16] = "";
    unsigned long gain = 0;
    unsigned long bursts = 0;
    int pll = 0;
    long tx_us = 0;
    int matched = sscanf(
        line,
        "FGSDR TX FREQ:%lu WF:%15s GAIN:%lu BURSTS:%lu PLL:%d TX_US:%ld",
        &freq,
        wf,
        &gain,
        &bursts,
        &pll,
        &tx_us);
    if(matched < 5) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindSdrTxSummary;
    out->sdr_tx_freq_mhz = (uint32_t)freq;
    snprintf(out->sdr_tx_wf, sizeof(out->sdr_tx_wf), "%s", wf);
    out->sdr_tx_gain = (uint32_t)gain;
    out->sdr_tx_bursts = (uint32_t)bursts;
    out->sdr_tx_pll_ok = pll != 0;
    out->sdr_tx_us = (long long)tx_us;
    snprintf(out->status, sizeof(out->status), "%s", "sdr_tx_ok");
    return true;
}

static bool flippergotchi_telemetry_parse_r9_sched(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "R9_SCHED");
    if(!line || strncmp(line, "R9_SCHED", strlen("R9_SCHED")) != 0) return false;

    char pol[12] = "";
    char prof[16] = "";
    unsigned long steps = 0;
    unsigned long duty_x10 = 0;
    unsigned long ov_x10 = 0;
    unsigned long misses = 0;
    unsigned long util = 0;
    unsigned long ramp = 0;
    int guard = 0;
    int matched = sscanf(
        line,
        "R9_SCHED POL:%11s PROF:%15s STEPS:%lu DUTY_X10:%lu OV_X10:%lu MISSES:%lu UTIL:%lu RAMP:%lu GUARD:%d",
        pol,
        prof,
        &steps,
        &duty_x10,
        &ov_x10,
        &misses,
        &util,
        &ramp,
        &guard);
    if(matched < 8) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindR9SchedSummary;
    snprintf(out->r9_policy, sizeof(out->r9_policy), "%s", pol);
    snprintf(out->r9_profile, sizeof(out->r9_profile), "%s", prof);
    out->r9_steps = (uint32_t)steps;
    out->r9_duty_x10 = (uint32_t)duty_x10;
    out->r9_ov_x10 = (uint32_t)ov_x10;
    out->r9_misses = (uint32_t)misses;
    out->r9_util = (uint32_t)util;
    out->r9_ramp = (uint32_t)ramp;
    out->r9_guard_ok = guard != 0;
    snprintf(out->status, sizeof(out->status), "%s", "r9_sched_summary");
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

static bool flippergotchi_telemetry_parse_link_ping(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "LINK_PING");
    if(!line || strncmp(line, "LINK_PING", strlen("LINK_PING")) != 0) return false;

    int rtt_ms = 0;
    int loss_pct = 0;
    if(!flippergotchi_parse_int_field(line, "RTT_MS:", &rtt_ms) ||
       !flippergotchi_parse_int_field(line, "LOSS_PCT:", &loss_pct)) {
        return false;
    }

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindLinkPing;
    out->rtt_ms = (uint16_t)rtt_ms;
    out->loss_pct = (uint16_t)loss_pct;
    flippergotchi_parse_int_field(line, "RSSI:", &out->rssi);
    flippergotchi_parse_int_field(line, "CH:", &out->channel);
    flippergotchi_parse_string_field(line, "TARGET:", out->target_ip, sizeof(out->target_ip));
    snprintf(out->status, sizeof(out->status), "%s", "link_ping");
    snprintf(out->result, sizeof(out->result), "%s", loss_pct == 0 ? "ok" : "loss");
    return true;
}

static bool flippergotchi_telemetry_parse_speed_test(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = flippergotchi_find_record_start(line, "SPEED_TEST");
    if(!line || strncmp(line, "SPEED_TEST", strlen("SPEED_TEST")) != 0) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindSpeedTest;
    if(!flippergotchi_parse_string_field(line, "TEST:", out->status, sizeof(out->status)) ||
       !flippergotchi_parse_string_field(
           line, "TARGET:", out->target_ip, sizeof(out->target_ip)) ||
       !flippergotchi_parse_uint_field(line, "DURATION_MS:", &out->duration_ms) ||
       !flippergotchi_parse_uint_field(line, "BYTES:", &out->bytes) ||
       !flippergotchi_parse_uint_field(
           line, "THROUGHPUT_MBPS_X100:", &out->throughput_mbps_x100)) {
        flippergotchi_telemetry_reset(out);
        return false;
    }

    int value = 0;
    if(flippergotchi_parse_int_field(line, "PORT:", &value)) out->target_port = (uint16_t)value;
    if(flippergotchi_parse_int_field(line, "RSSI_MEAN:", &value)) out->rssi = value;
    if(flippergotchi_parse_int_field(line, "PING_RTT_MEAN_MS:", &value)) out->rtt_ms = (uint16_t)value;
    flippergotchi_parse_string_field(line, "RESULT:", out->result, sizeof(out->result));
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
    flippergotchi_parse_string_field(line, "GW:", out->gateway, sizeof(out->gateway));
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
    if(flippergotchi_telemetry_parse_ble_summary(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_cell_summary(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_sdr_tx(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_r9_sched(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_active_scan(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_packet_summary(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_rssi_link(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_link_ping(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_speed_test(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_wifi_status(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_wifi_event(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_csi_summary(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_sniffbeacon(line, telemetry)) return true;
    if(flippergotchi_telemetry_parse_list_ap(line, telemetry)) return true;

    flippergotchi_telemetry_reset(telemetry);
    return false;
}

bool flippergotchi_telemetry_line_is_candidate(const char* line) {
    if(!line) return false;

    line = flippergotchi_skip_uart_prefix(line);
    if(!line || line[0] == '\0') return false;

    /* Markers that only a real structured record carries. If one is present but
       parse_line() rejected the line, the record was malformed (truncated, bad
       field, wrong type) — a genuine parser error worth counting. */
    static const char* const markers[] = {
        "FGSCAN RESULT",
        "FGPKT_SUM",
        "CSI_SUM",
        "BLE_SUM",
        "CELL_SUM",
        "FGCAP API:",
        "RSSI_LINK",
        "LINK_PING",
        "SPEED_TEST",
        "WIFI_STATUS",
        "WIFI_EVENT",
    };
    for(size_t i = 0; i < sizeof(markers) / sizeof(markers[0]); i++) {
        if(strstr(line, markers[i])) return true;
    }
    return false;
}
