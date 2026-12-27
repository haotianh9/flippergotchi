#include "telemetry_parser.h"

#include "app_config.h"

#include <stddef.h>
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
    start += strlen(prefix);
    char* end = NULL;
    long v = strtol(start, &end, 10);
    if(end == start) return false;
    *out = (int)v;
    return true;
}

static bool flippergotchi_parse_uint_field(const char* line, const char* prefix, uint32_t* out) {
    if(!line || !prefix || !out) return false;
    const char* start = strstr(line, prefix);
    if(!start) return false;
    start += strlen(prefix);
    char* end = NULL;
    unsigned long v = strtoul(start, &end, 10);
    if(end == start) return false;
    *out = (uint32_t)v;
    return true;
}

typedef enum {
    TeleKvInt = 0,
    TeleKvU16,
    TeleKvU32,
    TeleKvBool,
    TeleKvStr,
} TeleKvType;

typedef struct {
    const char* prefix;
    uint16_t off;
    uint8_t type_req; /* bits 0..3: TeleKvType, bit 7: required */
    uint8_t size;
} TeleKvField;

#define TKV_REQ (0x80U)
#define TKV_INT(f, p, req)  {p, (uint16_t)offsetof(FlipperGotchiTelemetry, f), (uint8_t)(TeleKvInt | ((req) ? TKV_REQ : 0U)), 0}
#define TKV_U16(f, p, req)  {p, (uint16_t)offsetof(FlipperGotchiTelemetry, f), (uint8_t)(TeleKvU16 | ((req) ? TKV_REQ : 0U)), 0}
#define TKV_U32(f, p, req)  {p, (uint16_t)offsetof(FlipperGotchiTelemetry, f), (uint8_t)(TeleKvU32 | ((req) ? TKV_REQ : 0U)), 0}
#define TKV_BOOL(f, p, req) {p, (uint16_t)offsetof(FlipperGotchiTelemetry, f), (uint8_t)(TeleKvBool | ((req) ? TKV_REQ : 0U)), 0}
#define TKV_STR(f, p, req) \
    {p, (uint16_t)offsetof(FlipperGotchiTelemetry, f), (uint8_t)(TeleKvStr | ((req) ? TKV_REQ : 0U)), (uint8_t)sizeof(((FlipperGotchiTelemetry*)0)->f)}

static const char* telemetry_match_record(const char* line, const char* marker);

static bool flippergotchi_parse_string_field(
    const char* line,
    const char* prefix,
    char* out,
    size_t out_size);

static bool telemetry_apply_kv(
    const char* line,
    FlipperGotchiTelemetry* out,
    const TeleKvField* fields,
    size_t count) {
    uint8_t* base = (uint8_t*)out;
    for(size_t i = 0; i < count; i++) {
        const TeleKvField* f = &fields[i];
        uint8_t type = f->type_req & 0x0FU;
        uint8_t* p = base + f->off;
        bool ok = false;
        if(type == TeleKvStr) {
            ok = flippergotchi_parse_string_field(line, f->prefix, (char*)p, f->size);
        } else if(type == TeleKvU32) {
            uint32_t u = 0;
            ok = flippergotchi_parse_uint_field(line, f->prefix, &u);
            if(ok) memcpy(p, &u, sizeof(u));
        } else {
            int iv = 0;
            ok = flippergotchi_parse_int_field(line, f->prefix, &iv);
            if(ok) {
                if(type == TeleKvInt) {
                    memcpy(p, &iv, sizeof(iv));
                } else if(type == TeleKvU16) {
                    uint16_t v16 = (uint16_t)iv;
                    memcpy(p, &v16, sizeof(v16));
                } else {
                    bool b = (iv != 0);
                    memcpy(p, &b, sizeof(b));
                }
            }
        }
        if((f->type_req & TKV_REQ) && !ok) return false;
    }
    return true;
}

static bool telemetry_begin_kv(
    const char* line,
    const char* marker,
    FlipperGotchiTelemetryKind kind,
    const TeleKvField* fields,
    size_t count,
    FlipperGotchiTelemetry* out) {
    line = telemetry_match_record(line, marker);
    if(!line) return false;
    flippergotchi_telemetry_reset(out);
    if(!telemetry_apply_kv(line, out, fields, count)) {
        flippergotchi_telemetry_reset(out);
        return false;
    }
    out->valid = true;
    out->kind = kind;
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

static const char* telemetry_match_record(const char* line, const char* marker) {
    line = flippergotchi_find_record_start(line, marker);
    if(!line || strncmp(line, marker, strlen(marker)) != 0) return NULL;
    return line;
}

void flippergotchi_telemetry_reset(FlipperGotchiTelemetry* telemetry) {
    if(!telemetry) return;

    memset(telemetry, 0, sizeof(*telemetry));
    telemetry->cell_subframe = -1;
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
    strlcpy(out->bssid, bssid, sizeof(out->bssid));
    flippergotchi_copy_trimmed_ssid(out->ssid, sizeof(out->ssid), essid + strlen(" ESSID: "));
    flippergotchi_strip_trailing_beacon_bytes(out->ssid);
    return true;
}

static bool flippergotchi_telemetry_parse_list_ap(const char* line, FlipperGotchiTelemetry* out) {
    const char* channel_start = strstr(line, "[CH:");
    if(!channel_start) return false;

    const char* channel_end = strchr(channel_start, ']');
    if(!channel_end || channel_end[1] != ' ') return false;

    const char* ssid_start = channel_end + 2;
    const char* sel = strstr(ssid_start, " (selected)");
    const char* end = sel ? sel : (ssid_start + strlen(ssid_start));
    const char* last_space = NULL;
    for(const char* p = end; p > ssid_start; p--) {
        if(p[-1] == ' ') {
            last_space = p - 1;
            break;
        }
    }
    if(!last_space) return false;

    flippergotchi_telemetry_reset(out);
    out->valid = true;
    out->kind = FlipperGotchiTelemetryKindScanAp;
    out->channel = atoi(channel_start + 4);
    out->rssi = atoi(last_space + 1);
    size_t ssid_len = (size_t)(last_space - ssid_start);
    if(ssid_len >= sizeof(out->ssid)) ssid_len = sizeof(out->ssid) - 1;
    memcpy(out->ssid, ssid_start, ssid_len);
    out->ssid[ssid_len] = '\0';
    return true;
}

static bool
    flippergotchi_telemetry_parse_active_scan(const char* line, FlipperGotchiTelemetry* out) {
    line = telemetry_match_record(line, "FGSCAN RESULT");
    if(!line) return false;

    char type[16];
    if(!flippergotchi_parse_string_field(line, "TYPE:", type, sizeof(type)) ||
       strcmp(type, "ACTIVE") != 0) {
        return false;
    }

    static const TeleKvField fields[] = {
        TKV_STR(ssid, "SSID:", true),
        TKV_STR(bssid, "BSSID:", true),
        TKV_INT(channel, "CH:", true),
        TKV_INT(rssi, "RSSI:", true),
    };
    if(!telemetry_begin_kv(
           line, "FGSCAN RESULT", FlipperGotchiTelemetryKindActiveScanAp, fields, COUNT_OF(fields), out)) {
        return false;
    }
    strlcpy(out->status, "active", sizeof(out->status));
    strlcpy(out->result, "seen", sizeof(out->result));
    return true;
}

static bool
    flippergotchi_telemetry_parse_packet_summary(const char* line, FlipperGotchiTelemetry* out) {
    static const TeleKvField fields[] = {
        TKV_INT(channel, "CH:", true),
        TKV_INT(rssi, "RSSI_MEAN:", true),
        TKV_U32(mgmt_frames, "MGMT:", false),
        TKV_U32(ctrl_frames, "CTRL:", false),
        TKV_U32(data_frames, "DATA:", false),
        TKV_U32(eapol_frames, "EAPOL:", false),
        TKV_U32(fcs_fail_reported, "FCS_FAIL:", false),
        TKV_U32(unique_transmitter_count, "UNIQUE_TX:", false),
        TKV_U32(unique_receiver_count, "UNIQUE_RX:", false),
    };
    return telemetry_begin_kv(
        line, "FGPKT_SUM", FlipperGotchiTelemetryKindPacketSummary, fields, COUNT_OF(fields), out);
}

static bool flippergotchi_telemetry_parse_csi_summary(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = telemetry_match_record(line, "CSI_SUM");
    if(!line) return false;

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
    strlcpy(out->bssid, mac, sizeof(out->bssid));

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
        strlcpy(out->csi_source, "legacy", sizeof(out->csi_source));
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
    strlcpy(out->status, "capability", sizeof(out->status));
    return true;
}

static bool flippergotchi_telemetry_parse_ble_summary(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = telemetry_match_record(line, "BLE_SUM");
    if(!line) return false;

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
    strlcpy(out->status, "ble_summary", sizeof(out->status));
    return true;
}

static bool flippergotchi_telemetry_parse_cell_summary(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = telemetry_match_record(line, "CELL_SUM");
    if(!line) return false;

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
    strlcpy(out->cell_rat, rat, sizeof(out->cell_rat));
    out->cell_freq_mhz = (uint32_t)freq;
    out->cell_detected = det != 0;
    out->cell_pci = pci;
    out->cell_subframe = sf;
    out->cell_papr_x10 = papr_x10;
    out->cell_corr_x1000 = corr_x1000;
    out->cell_bursts = (uint32_t)bursts;
    strlcpy(out->status, "cell_summary", sizeof(out->status));
    return true;
}

#if !FLIPPERGOTCHI_PUBLIC_RELEASE
static bool flippergotchi_telemetry_parse_sdr_tx(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = telemetry_match_record(line, "FGSDR TX");
    if(!line) return false;

    if(strncmp(line, "FGSDR TX ERR ", strlen("FGSDR TX ERR ")) == 0) {
        char code[24] = "";
        sscanf(line + strlen("FGSDR TX ERR "), "%23s", code);
        flippergotchi_telemetry_reset(out);
        out->valid = true;
        out->kind = FlipperGotchiTelemetryKindSdrTxSummary;
        strlcpy(out->status, "sdr_tx_err", sizeof(out->status));
        strlcpy(out->detail, code, sizeof(out->detail));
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
    strlcpy(out->sdr_tx_wf, wf, sizeof(out->sdr_tx_wf));
    out->sdr_tx_gain = (uint32_t)gain;
    out->sdr_tx_bursts = (uint32_t)bursts;
    out->sdr_tx_pll_ok = pll != 0;
    out->sdr_tx_us = (long long)tx_us;
    strlcpy(out->status, "sdr_tx_ok", sizeof(out->status));
    return true;
}
#endif

static bool flippergotchi_telemetry_parse_r9_sched(
    const char* line,
    FlipperGotchiTelemetry* out) {
    line = telemetry_match_record(line, "R9_SCHED");
    if(!line) return false;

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
    strlcpy(out->r9_policy, pol, sizeof(out->r9_policy));
    strlcpy(out->r9_profile, prof, sizeof(out->r9_profile));
    out->r9_steps = (uint32_t)steps;
    out->r9_duty_x10 = (uint32_t)duty_x10;
    out->r9_ov_x10 = (uint32_t)ov_x10;
    out->r9_misses = (uint32_t)misses;
    out->r9_util = (uint32_t)util;
    out->r9_ramp = (uint32_t)ramp;
    out->r9_guard_ok = guard != 0;
    strlcpy(out->status, "r9_sched_summary", sizeof(out->status));
    return true;
}

static bool flippergotchi_telemetry_parse_rssi_link(
    const char* line,
    FlipperGotchiTelemetry* out) {
    static const TeleKvField fields[] = {
        TKV_INT(rssi, "RSSI:", true),
        TKV_INT(channel, "CH:", false),
        TKV_STR(ssid, "SSID:", false),
        TKV_STR(ip, "IP:", false),
    };
    if(!telemetry_begin_kv(
           line, "RSSI_LINK", FlipperGotchiTelemetryKindLinkRssi, fields, COUNT_OF(fields), out)) {
        return false;
    }
    strlcpy(out->status, "link", sizeof(out->status));
    out->session_active = true;
    return true;
}

static bool flippergotchi_telemetry_parse_link_ping(
    const char* line,
    FlipperGotchiTelemetry* out) {
    static const TeleKvField fields[] = {
        TKV_U16(rtt_ms, "RTT_MS:", true),
        TKV_U16(loss_pct, "LOSS_PCT:", true),
        TKV_INT(rssi, "RSSI:", false),
        TKV_INT(channel, "CH:", false),
        TKV_STR(target_ip, "TARGET:", false),
    };
    if(!telemetry_begin_kv(
           line, "LINK_PING", FlipperGotchiTelemetryKindLinkPing, fields, COUNT_OF(fields), out)) {
        return false;
    }
    strlcpy(out->status, "link_ping", sizeof(out->status));
    strlcpy(out->result, out->loss_pct == 0 ? "ok" : "loss", sizeof(out->result));
    return true;
}

static bool flippergotchi_telemetry_parse_speed_test(
    const char* line,
    FlipperGotchiTelemetry* out) {
    static const TeleKvField fields[] = {
        TKV_STR(status, "TEST:", true),
        TKV_STR(target_ip, "TARGET:", true),
        TKV_U32(duration_ms, "DURATION_MS:", true),
        TKV_U32(bytes, "BYTES:", true),
        TKV_U32(throughput_mbps_x100, "THROUGHPUT_MBPS_X100:", true),
        TKV_U16(target_port, "PORT:", false),
        TKV_INT(rssi, "RSSI_MEAN:", false),
        TKV_U16(rtt_ms, "PING_RTT_MEAN_MS:", false),
        TKV_STR(result, "RESULT:", false),
    };
    return telemetry_begin_kv(
        line, "SPEED_TEST", FlipperGotchiTelemetryKindSpeedTest, fields, COUNT_OF(fields), out);
}

static bool flippergotchi_telemetry_parse_wifi_status(
    const char* line,
    FlipperGotchiTelemetry* out) {
    static const TeleKvField fields[] = {
        TKV_STR(status, "STATE:", true),
        TKV_STR(ssid, "SSID:", false),
        TKV_STR(ip, "IP:", false),
        TKV_STR(gateway, "GW:", false),
        TKV_INT(channel, "CH:", false),
        TKV_INT(rssi, "RSSI:", false),
        TKV_BOOL(session_active, "SESSION:", false),
    };
    return telemetry_begin_kv(
        line, "WIFI_STATUS", FlipperGotchiTelemetryKindWifiStatus, fields, COUNT_OF(fields), out);
}

static bool flippergotchi_telemetry_parse_wifi_event(
    const char* line,
    FlipperGotchiTelemetry* out) {
    static const TeleKvField fields[] = {
        TKV_STR(status, "EVENT:", true),
        TKV_STR(ssid, "SSID:", false),
        TKV_STR(detail, "DETAIL:", false),
        TKV_INT(channel, "CH:", false),
        TKV_INT(rssi, "RSSI:", false),
    };
    return telemetry_begin_kv(
        line, "WIFI_EVENT", FlipperGotchiTelemetryKindWifiEvent, fields, COUNT_OF(fields), out);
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
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    if(flippergotchi_telemetry_parse_sdr_tx(line, telemetry)) return true;
#endif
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
