#include "sdr_session.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const char* find_record(const char* line, const char* marker) {
    /* Match marker anywhere in line (handles UART prompt/boot-log prefixes
       like "> FGCAP ..." or "I (196) ... Calling aFGCAP ..."). Enforce a
       trailing token boundary (' ' or '\0') and reject uppercase/underscore
       prefixes (e.g. "FOO_FGCAP" or "MYFGCAP") while keeping the known
       lowercase concatenated IDF log quirk ("Calling aFGCAP"). */
    if(!line || !marker) return NULL;
    size_t n = strlen(marker);
    const char* search = line;
    while((search = strstr(search, marker)) != NULL) {
        bool trail_ok = (search[n] == ' ' || search[n] == '\0');
        bool lead_ok =
            (search == line) ||
            (search[-1] != '_' && !(search[-1] >= 'A' && search[-1] <= 'Z'));
        if(trail_ok && lead_ok) return search;
        search += 1;
    }
    return NULL;
}

static const char* find_value(const char* line, const char* key) {
    /* key is "KEY:"; returns pointer just past the colon, or NULL. */
    const char* p = strstr(line, key);
    return p ? p + strlen(key) : NULL;
}

static bool read_u32(const char* line, const char* key, uint32_t* out) {
    const char* v = find_value(line, key);
    if(!v) return false;
    char* end = NULL;
    unsigned long n = strtoul(v, &end, 10);
    if(end == v) return false;
    *out = (uint32_t)n;
    return true;
}

static int hex_nibble(char c) {
    if(c >= '0' && c <= '9') return c - '0';
    if(c >= 'a' && c <= 'f') return c - 'a' + 10;
    if(c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

size_t sdr_session_cmd_cap(char* out, size_t cap) {
    int n = snprintf(out, cap, "fgcap\n");
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0;
}

size_t sdr_session_cmd_status(char* out, size_t cap) {
    int n = snprintf(out, cap, "fgradio status\n");
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0;
}

size_t sdr_session_cmd_config(
    char* out,
    size_t cap,
    int freq_mhz,
    int rate_msps,
    int fft_bins,
    int avg,
    const char* gain) {
    int n = snprintf(
        out,
        cap,
        "fgsdr config -freq %d -rate %d -fft %d -avg %d%s%s\n",
        freq_mhz,
        rate_msps,
        fft_bins,
        avg,
        gain ? " -gain " : "",
        gain ? gain : "");
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0;
}

size_t sdr_session_cmd_spectrum(char* out, size_t cap, uint32_t ms) {
    int n = snprintf(out, cap, "fgsdr spectrum %lu\n", (unsigned long)ms);
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0;
}

size_t sdr_session_cmd_power(char* out, size_t cap, uint32_t ms) {
    int n = snprintf(out, cap, "fgsdr power %lu\n", (unsigned long)ms);
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0;
}

size_t sdr_session_cmd_snapshot(char* out, size_t cap, uint32_t samples) {
    int n = snprintf(out, cap, "fgsdr snapshot %lu\n", (unsigned long)samples);
    return (n > 0 && (size_t)n < cap) ? (size_t)n : 0;
}

bool sdr_session_parse_fgcap(const char* line, SdrSessionCapability* out) {
    if(!line || !out) return false;
    const char* rec = find_record(line, "FGCAP");
    if(!rec) return false;
    uint32_t sdr = 0, lte = 0, ble = 0;
    bool ok = read_u32(rec, "SDR:", &sdr);
    (void)read_u32(rec, "LTE_RX:", &lte);
    (void)read_u32(rec, "BLE:", &ble);
    out->sdr = sdr != 0;
    out->lte_rx = lte != 0;
    out->ble = ble != 0;
    return ok;
}

bool sdr_session_parse_config(const char* line, SdrSessionCapability* out) {
    if(!line || !out) return false;
    const char* rec = find_record(line, "FGSDR CONFIG");
    if(!rec) return false;
    uint32_t freq = 0, rate = 0, fft = 0, avg = 0;
    if(!read_u32(rec, "FREQ:", &freq) || !read_u32(rec, "RATE:", &rate) ||
       !read_u32(rec, "FFT:", &fft) || !read_u32(rec, "AVG:", &avg))
        return false;
    out->freq_mhz = freq;
    out->rate_msps = rate;
    out->fft_bins = fft;
    out->avg = avg;
    return true;
}

bool sdr_session_parse_spectrum(const char* line, SdrSpectrumFrame* out) {
    if(!line || !out) return false;
    const char* rec = find_record(line, "FGSDR SPECTRUM");
    if(!rec) return false;
    uint32_t seq = 0, bins = 0, rate = 0, freq = 0;
    if(!read_u32(rec, "SEQ:", &seq) || !read_u32(rec, "BINS:", &bins) ||
       !read_u32(rec, "RATE:", &rate) || !read_u32(rec, "FREQ:", &freq))
        return false;
    if(bins == 0 || bins > SDR_SESSION_MAX_BINS) return false;
    const char* data = find_value(rec, "DATA:");
    if(!data) return false;
    for(uint32_t j = 0; j < bins; j++) {
        int hi = hex_nibble(data[2 * j]);
        int lo = hex_nibble(data[2 * j + 1]);
        if(hi < 0 || lo < 0) return false;
        out->codes[j] = (uint8_t)((hi << 4) | lo);
    }
    out->seq = seq;
    out->bins = (uint16_t)bins;
    out->rate_msps = rate;
    out->freq_mhz = freq;
    return true;
}

bool sdr_session_parse_power(const char* line, SdrPowerReading* out) {
    if(!line || !out) return false;
    const char* rec = find_record(line, "FGSDR POWER");
    if(!rec) return false;
    return read_u32(rec, "MEAN:", &out->mean) && read_u32(rec, "PEAK:", &out->peak);
}

bool sdr_session_is_done(const char* line, bool* ok) {
    if(!line) return false;
    if(find_record(line, "FGRADIO DONE")) {
        if(ok) *ok = true;
        return true;
    }
    if(find_record(line, "FGRADIO ERR") || find_record(line, "FGSDR ERR")) {
        if(ok) *ok = false;
        return true;
    }
    return false;
}
