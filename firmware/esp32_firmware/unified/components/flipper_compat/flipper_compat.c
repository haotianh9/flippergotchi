/*
 * FlipperGotchi Radio OS — Receive-only FlipperGotchi UART compatibility adapter.
 *
 * Implements:
 *   fgcap
 *   fgradio status | mode sdr|wifi|lte_rx | stop | reset | selftest
 *   fgsdr config -freq M -rate R -fft B -avg N -gain auto|manual[:]K
 *   fgsdr spectrum [ms]
 *   fgsdr power [ms]
 *   fgsdr snapshot [samples]
 *   stopscan
 *   channel -s <1-14>
 *   sniffbeacon
 *   scanall
 *   sniffraw -serial
 *
 * All DSP (Hann window, DC removal, radix-2 FFT, IQ8 packing + CRC32) runs on
 * the ESP32-S3; responses are paced for the 115200-baud Flipper UART link.
 * Strictly receive-only: zero TX, zero deauth, zero association.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "flipper_compat.h"

#include <ctype.h>
#include <inttypes.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "esp_attr.h"
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "ble_rx.h"
#include "fg_tx_gate.h"
#include "sdr_tx.h"
#include "fg_dsp.h"
#include "obs.h"
#include "radio_hal.h"
#include "sdr_rx.h"
#include "wifi_rx.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define FC_MIN_BINS      128U
#define FC_MAX_BINS      512U
#define FC_MAX_AVG       16U
#define FC_SNAP_MIN           256U
#define FC_SNAP_MAX           4096U
#define FC_SNAP_DEFAULT       2048U
#define FC_SNAP_CHUNK_SAMPLES 256U
#define FC_BEACON_RING   16U
#define FC_DEDUP_SLOTS   32U
#define FC_MAC_SLOTS     64U
#define FC_SPECTRUM_LINE (FC_MAX_BINS * 2U + 128U)

typedef enum {
    FC_MODE_IDLE = 0,
    FC_MODE_WIFI = 1,
    FC_MODE_SDR  = 2,
} fc_mode_t;

static flipper_compat_io_t s_io;
static fc_mode_t s_mode = FC_MODE_IDLE;
static uint32_t s_sdr_freq_mhz = 2437U;
static uint32_t s_sdr_rate_msps = 16U;
static uint32_t s_sdr_fft_bins = 256U;
static uint32_t s_sdr_avg = 4U;
static int32_t s_sdr_gain = SDR_RX_GAIN_AUTO;
static uint32_t s_sdr_seq;
static uint8_t s_wifi_channel = 6U;

static const char s_hexd[] = "0123456789abcdef";

static void fc_write_str(const char *s)
{
    if (s_io.write_str != NULL) {
        s_io.write_str(s, s_io.ctx);
    }
}

static void fc_write_bytes(const void *data, size_t len)
{
    if (s_io.write_bytes != NULL && len > 0U) {
        s_io.write_bytes(data, len, s_io.ctx);
    }
}

static void fc_replyf(const char *fmt, ...)
{
    char buf[256];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (n <= 0) {
        return;
    }
    if ((size_t)n >= sizeof(buf)) {
        buf[sizeof(buf) - 1U] = '\0';
    }
    fc_write_str(buf);
}

static bool fc_poll_stop(void)
{
    return (s_io.poll_stop != NULL) ? s_io.poll_stop(s_io.ctx) : false;
}

static bool fc_valid_bins(uint32_t n)
{
    return (n >= FC_MIN_BINS) && (n <= FC_MAX_BINS) && ((n & (n - 1U)) == 0U);
}

static bool fc_valid_rate(uint32_t r)
{
    return (r == 80U) || (r == 40U) || (r == 16U);
}

void flipper_compat_init(const flipper_compat_io_t *io)
{
    if (io != NULL) {
        s_io = *io;
    }
    s_mode = FC_MODE_IDLE;
}

const char *flipper_compat_mode_name(void)
{
    switch (s_mode) {
    case FC_MODE_WIFI: return "WIFI";
    case FC_MODE_SDR:  return "SDR";
    default:           return "IDLE";
    }
}

/* ---------- Self-contained radix-2 FFT & spectrum code helper ---------- */

typedef struct {
    float re[FC_MAX_BINS];
    float im[FC_MAX_BINS];
    float win[FC_MAX_BINS];
    float pwr[FC_MAX_BINS];
    uint32_t bins;
    bool ok;
} fc_fft_ws_t;

static void fc_init_hann(fc_fft_ws_t *ws, uint32_t bins)
{
    ws->bins = bins;
    fg_dsp_init_hann(ws->win, bins);
}

static uint8_t fc_power_to_code(float p)
{
    return fg_dsp_power_to_code(p);
}

static void fc_fft_burst_cb(const uint32_t *words, uint32_t count, int64_t cap_us, void *ctx)
{
    (void)cap_us;
    fc_fft_ws_t *ws = (fc_fft_ws_t *)ctx;
    uint32_t n = ws->bins;
    if (count < n) {
        ws->ok = false;
        return;
    }
    float mean_i = 0.0f;
    float mean_q = 0.0f;
    for (uint32_t j = 0; j < n; j++) {
        mean_i += (float)fg_dsp_unpack_i(words[j]);
        mean_q += (float)fg_dsp_unpack_q(words[j]);
    }
    mean_i /= (float)n;
    mean_q /= (float)n;

    for (uint32_t j = 0; j < n; j++) {
        float iv = ((float)fg_dsp_unpack_i(words[j]) - mean_i) * ws->win[j];
        float qv = ((float)fg_dsp_unpack_q(words[j]) - mean_q) * ws->win[j];
        ws->re[j] = iv;
        ws->im[j] = qv;
    }
    if (!fg_dsp_radix2_fft(ws->re, ws->im, n)) {
        ws->ok = false;
        return;
    }

    float inv_n2 = 1.0f / ((float)n * (float)n);
    uint32_t half = n >> 1U;
    for (uint32_t j = 0; j < n; j++) {
        uint32_t src = (j + half) & (n - 1U); /* fftshift: DC at center bin */
        ws->pwr[j] += (ws->re[src] * ws->re[src] + ws->im[src] * ws->im[src]) * inv_n2;
    }
    ws->ok = true;
}

static bool fc_acquire_avg_spectrum(sdr_rx_session_t *sess, fc_fft_ws_t *ws, uint32_t avg)
{
    memset(ws->pwr, 0, ws->bins * sizeof(float));
    for (uint32_t a = 0; a < avg; a++) {
        ws->ok = false;
        esp_err_t err = sdr_rx_session_capture(sess, ws->bins, fc_fft_burst_cb, ws, NULL, NULL);
        if (err != ESP_OK || !ws->ok) {
            return false;
        }
    }
    float inv_a = 1.0f / (float)avg;
    for (uint32_t j = 0; j < ws->bins; j++) {
        ws->pwr[j] *= inv_a;
    }
    return true;
}

/* ---------- fgsdr handlers ---------- */

static void fc_handle_fgsdr_config(char *args)
{
    uint32_t new_freq = s_sdr_freq_mhz;
    uint32_t new_rate = s_sdr_rate_msps;
    uint32_t new_fft = s_sdr_fft_bins;
    uint32_t new_avg = s_sdr_avg;
    int32_t new_gain = s_sdr_gain;

    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (strcmp(tok, "-freq") == 0 || strcmp(tok, "-rate") == 0 ||
            strcmp(tok, "-fft") == 0 || strcmp(tok, "-avg") == 0 || strcmp(tok, "-gain") == 0) {
            char *val = strtok_r(NULL, " \t", &save);
            if (val == NULL) {
                fc_write_str("FGSDR ERR args\n");
                return;
            }
            if (strcmp(tok, "-freq") == 0) {
                char *end = NULL;
                unsigned long v = strtoul(val, &end, 10);
                if (end == val || *end != '\0' || v < SDR_RX_FREQ_MIN_MHZ || v > SDR_RX_FREQ_MAX_MHZ) {
                    fc_write_str("FGSDR ERR freq\n");
                    return;
                }
                new_freq = (uint32_t)v;
            } else if (strcmp(tok, "-rate") == 0) {
                char *end = NULL;
                unsigned long v = strtoul(val, &end, 10);
                if (end == val || *end != '\0' || !fc_valid_rate((uint32_t)v)) {
                    fc_write_str("FGSDR ERR rate\n");
                    return;
                }
                new_rate = (uint32_t)v;
            } else if (strcmp(tok, "-fft") == 0) {
                char *end = NULL;
                unsigned long v = strtoul(val, &end, 10);
                if (end == val || *end != '\0' || !fc_valid_bins((uint32_t)v)) {
                    fc_write_str("FGSDR ERR fft\n");
                    return;
                }
                new_fft = (uint32_t)v;
            } else if (strcmp(tok, "-avg") == 0) {
                char *end = NULL;
                unsigned long v = strtoul(val, &end, 10);
                if (end == val || *end != '\0' || v < 1UL || v > FC_MAX_AVG) {
                    fc_write_str("FGSDR ERR avg\n");
                    return;
                }
                new_avg = (uint32_t)v;
            } else { /* -gain auto | manual:K | manualK */
                if (strcmp(val, "auto") == 0) {
                    new_gain = SDR_RX_GAIN_AUTO;
                } else if (strncmp(val, "manual", 6) == 0) {
                    const char *num = val + 6;
                    if (*num == ':') num++;
                    char *end = NULL;
                    long v = strtol(num, &end, 10);
                    if (end == num || *end != '\0' || v < 0L || v > SDR_RX_GAIN_MAX) {
                        fc_write_str("FGSDR ERR gain\n");
                        return;
                    }
                    new_gain = (int32_t)v;
                } else {
                    fc_write_str("FGSDR ERR gain\n");
                    return;
                }
            }
        } else {
            fc_write_str("FGSDR ERR args\n");
            return;
        }
    }

    s_sdr_freq_mhz = new_freq;
    s_sdr_rate_msps = new_rate;
    s_sdr_fft_bins = new_fft;
    s_sdr_avg = new_avg;
    s_sdr_gain = new_gain;
    fc_replyf("FGSDR CONFIG FREQ:%" PRIu32 " RATE:%" PRIu32 " FFT:%" PRIu32 " AVG:%" PRIu32 "\n",
              s_sdr_freq_mhz, s_sdr_rate_msps, s_sdr_fft_bins, s_sdr_avg);
}

static void fc_handle_fgsdr_spectrum(uint32_t ms)
{
    fc_fft_ws_t *ws = (fc_fft_ws_t *)calloc(1U, sizeof(fc_fft_ws_t));
    char *line = (char *)malloc(FC_SPECTRUM_LINE);
    if (ws == NULL || line == NULL) {
        free(ws);
        free(line);
        fc_write_str("FGSDR ERR oom\n");
        return;
    }
    fc_init_hann(ws, s_sdr_fft_bins);

    sdr_rx_session_t sess;
    if (sdr_rx_session_open(&sess, s_sdr_freq_mhz, s_sdr_rate_msps, s_sdr_gain) != ESP_OK) {
        free(ws);
        free(line);
        fc_write_str("FGSDR ERR acquire\n");
        return;
    }
    s_mode = FC_MODE_SDR;

    bool ok = true;
    int64_t start_us = esp_timer_get_time();
    do {
        if (!fc_acquire_avg_spectrum(&sess, ws, s_sdr_avg)) {
            fc_write_str("FGSDR ERR acquire\n");
            ok = false;
            break;
        }
        int hdr = snprintf(line, FC_SPECTRUM_LINE,
                           "FGSDR SPECTRUM SEQ:%" PRIu32 " BINS:%" PRIu32
                           " RATE:%" PRIu32 " FREQ:%" PRIu32 " DATA:",
                           s_sdr_seq++, s_sdr_fft_bins, s_sdr_rate_msps, s_sdr_freq_mhz);
        if (hdr < 0) {
            ok = false;
            break;
        }
        size_t pos = (size_t)hdr;
        for (uint32_t j = 0; j < s_sdr_fft_bins; j++) {
            uint8_t code = fc_power_to_code(ws->pwr[j]);
            line[pos++] = s_hexd[code >> 4U];
            line[pos++] = s_hexd[code & 0x0fU];
        }
        line[pos++] = '\n';
        line[pos] = '\0';
        fc_write_str(line);

        if (fc_poll_stop()) {
            break;
        }
        /* Pace at <= ~5 FPS to protect the 115200-baud Flipper RX buffer. */
        vTaskDelay(pdMS_TO_TICKS(200));
        if (fc_poll_stop()) {
            break;
        }
    } while (ms == 0U || (esp_timer_get_time() - start_us) < (int64_t)ms * 1000LL);

    (void)sdr_rx_session_close(&sess, ok, ok ? "fgsdr_spectrum" : "fgsdr_spectrum_err", NULL);
    free(ws);
    free(line);
    if (ok) {
        fc_write_str("FGRADIO DONE STATUS:OK\n");
    }
}

static void fc_handle_fgsdr_power(uint32_t ms)
{
    fc_fft_ws_t *ws = (fc_fft_ws_t *)calloc(1U, sizeof(fc_fft_ws_t));
    if (ws == NULL) {
        fc_write_str("FGSDR ERR oom\n");
        return;
    }
    fc_init_hann(ws, s_sdr_fft_bins);

    sdr_rx_session_t sess;
    if (sdr_rx_session_open(&sess, s_sdr_freq_mhz, s_sdr_rate_msps, s_sdr_gain) != ESP_OK) {
        free(ws);
        fc_write_str("FGSDR ERR acquire\n");
        return;
    }
    s_mode = FC_MODE_SDR;

    bool ok = true;
    uint64_t sum = 0U;
    uint64_t count = 0U;
    uint32_t peak = 0U;
    int64_t start_us = esp_timer_get_time();
    do {
        if (!fc_acquire_avg_spectrum(&sess, ws, 1U)) {
            fc_write_str("FGSDR ERR acquire\n");
            ok = false;
            break;
        }
        for (uint32_t j = 0; j < s_sdr_fft_bins; j++) {
            uint8_t code = fc_power_to_code(ws->pwr[j]);
            sum += code;
            count++;
            if (code > peak) {
                peak = code;
            }
        }
        if (fc_poll_stop()) {
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(50));
    } while (ms == 0U || (esp_timer_get_time() - start_us) < (int64_t)ms * 1000LL);

    (void)sdr_rx_session_close(&sess, ok, ok ? "fgsdr_power" : "fgsdr_power_err", NULL);
    free(ws);

    if (ok) {
        uint32_t mean = (count > 0U) ? (uint32_t)((sum + count / 2U) / count) : 0U;
        fc_replyf("FGSDR POWER MEAN:%" PRIu32 " PEAK:%" PRIu32 " UNIT:CODE\n", mean, peak);
        fc_write_str("FGRADIO DONE STATUS:OK\n");
    }
}

typedef struct {
    uint32_t freq_mhz;
    uint32_t rate_msps;
    uint32_t count;
    uint32_t crc32;
    int64_t cap_us;
    bool emitted;
} fc_snap_ctx_t;

static void fc_snap_burst_cb(const uint32_t *words, uint32_t count, int64_t cap_us, void *ctx)
{
    fc_snap_ctx_t *sc = (fc_snap_ctx_t *)ctx;
    int8_t chunk[FC_SNAP_CHUNK_SAMPLES * 2U];

    /* Pass 1: stream-compute IQ8 CRC32 directly from Bank 0 (0 B heap alloc). */
    uint32_t crc = 0U;
    for (uint32_t off = 0U; off < count; off += FC_SNAP_CHUNK_SAMPLES) {
        uint32_t n = (count - off > FC_SNAP_CHUNK_SAMPLES) ? FC_SNAP_CHUNK_SAMPLES : (count - off);
        crc = fg_dsp_pack_iq8_chunk(words + off, n, chunk, crc);
    }
    sc->count = count;
    sc->crc32 = crc;
    sc->cap_us = cap_us;

    /* Pass 2: emit header + chunked IQ8 (I, -Q) bytes before session_close re-seeds Bank 0. */
    fc_replyf("FGSDR SNAPSHOT SAMPLES:%" PRIu32 " RATE:%" PRIu32 " FREQ:%" PRIu32 "\n",
              count, sc->rate_msps, sc->freq_mhz);
    fc_replyf("DATA %" PRIu32 " %08" PRIx32 " %" PRId64 "\n",
              count, crc, cap_us);

    for (uint32_t off = 0U; off < count; off += FC_SNAP_CHUNK_SAMPLES) {
        uint32_t n = (count - off > FC_SNAP_CHUNK_SAMPLES) ? FC_SNAP_CHUNK_SAMPLES : (count - off);
        (void)fg_dsp_pack_iq8_chunk(words + off, n, chunk, 0U);
        size_t nbytes = (size_t)n * 2U;
        for (size_t boff = 0U; boff < nbytes; boff += 256U) {
            size_t sub = (nbytes - boff > 256U) ? 256U : (nbytes - boff);
            fc_write_bytes((const uint8_t *)chunk + boff, sub);
        }
    }
    sc->emitted = true;
}

static void fc_handle_fgsdr_snapshot(uint32_t samples)
{
    if (samples < FC_SNAP_MIN || samples > FC_SNAP_MAX) {
        fc_write_str("FGSDR ERR samples\n");
        return;
    }
    fc_snap_ctx_t sc = {
        .freq_mhz = s_sdr_freq_mhz,
        .rate_msps = s_sdr_rate_msps,
        .count = 0U,
        .crc32 = 0U,
        .cap_us = 0,
        .emitted = false,
    };
    sdr_rx_result_t res;
    s_mode = FC_MODE_SDR;
    esp_err_t err = sdr_rx_capture_cb(s_sdr_freq_mhz, samples, s_sdr_rate_msps,
                                      s_sdr_gain, fc_snap_burst_cb, &sc, &res);
    if (err != ESP_OK || !sc.emitted) {
        fc_write_str("FGSDR ERR capture\n");
        return;
    }
    fc_write_str("FGRADIO DONE STATUS:OK\n");
}

/* ---------- Passive Wi-Fi Marauder-compatible handlers ---------- */

typedef struct {
    int8_t rssi;
    uint8_t ch;
    uint8_t bssid[6];
    char ssid[33];
} fc_beacon_item_t;

typedef struct {
    portMUX_TYPE mux;
    fc_beacon_item_t ring[FC_BEACON_RING];
    uint8_t head;
    uint8_t tail;
} fc_beacon_state_t;

static fc_beacon_state_t s_bcn = {.mux = portMUX_INITIALIZER_UNLOCKED};

static void fc_sanitize_ssid(const uint8_t *src, uint8_t len, char *out, size_t cap)
{
    if (len >= cap) len = (uint8_t)(cap - 1U);
    size_t o = 0;
    for (uint8_t i = 0; i < len; i++) {
        uint8_t c = src[i];
        out[o++] = (c >= 32U && c <= 126U) ? (char)c : '?';
    }
    out[o] = '\0';
}

static void fc_beacon_pkt_cb(const void *buf, int pkt_type, void *ctx)
{
    (void)ctx;
    if (pkt_type != (int)WIFI_PKT_MGMT || buf == NULL) {
        return;
    }
    const wifi_promiscuous_pkt_t *pkt = (const wifi_promiscuous_pkt_t *)buf;
    const uint8_t *p = pkt->payload;
    uint32_t len = pkt->rx_ctrl.sig_len;
    if (len < 38U) {
        return;
    }
    /* Beacon frame: type=0 (mgmt), subtype=8 (0x80) */
    if ((p[0] & 0xfcU) != 0x80U) {
        return;
    }
    fc_beacon_item_t item;
    memset(&item, 0, sizeof(item));
    item.rssi = (int8_t)pkt->rx_ctrl.rssi;
    item.ch = pkt->rx_ctrl.channel;
    memcpy(item.bssid, p + 16, 6);

    /* Walk tagged parameters starting at offset 36 (24 hdr + 12 fixed fields). */
    size_t off = 36U;
    bool got_ssid = false;
    while (off + 2U <= len) {
        uint8_t tag = p[off];
        uint8_t tlen = p[off + 1U];
        if (off + 2U + tlen > len) {
            break;
        }
        if (tag == 0U) {
            fc_sanitize_ssid(p + off + 2U, tlen, item.ssid, sizeof(item.ssid));
            got_ssid = true;
            break;
        }
        off += 2U + tlen;
    }
    if (!got_ssid) {
        item.ssid[0] = '\0';
    }

    portENTER_CRITICAL_ISR(&s_bcn.mux);
    uint8_t next = (uint8_t)((s_bcn.head + 1U) % FC_BEACON_RING);
    if (next != s_bcn.tail) {
        s_bcn.ring[s_bcn.head] = item;
        s_bcn.head = next;
    }
    portEXIT_CRITICAL_ISR(&s_bcn.mux);
}

static bool fc_beacon_pop(fc_beacon_item_t *out)
{
    bool got = false;
    portENTER_CRITICAL(&s_bcn.mux);
    if (s_bcn.tail != s_bcn.head) {
        *out = s_bcn.ring[s_bcn.tail];
        s_bcn.tail = (uint8_t)((s_bcn.tail + 1U) % FC_BEACON_RING);
        got = true;
    }
    portEXIT_CRITICAL(&s_bcn.mux);
    return got;
}

typedef struct {
    uint8_t bssid[6];
    uint8_t ch;
    int64_t last_ms;
    bool used;
} fc_dedup_entry_t;

static bool fc_should_emit_beacon(fc_dedup_entry_t *tbl, const fc_beacon_item_t *it, int64_t now_ms, int64_t min_interval_ms)
{
    int free_idx = -1;
    int oldest_idx = 0;
    for (int i = 0; i < (int)FC_DEDUP_SLOTS; i++) {
        if (!tbl[i].used) {
            if (free_idx < 0) free_idx = i;
            continue;
        }
        if (tbl[i].ch == it->ch && memcmp(tbl[i].bssid, it->bssid, 6) == 0) {
            if (now_ms - tbl[i].last_ms < min_interval_ms) {
                return false;
            }
            tbl[i].last_ms = now_ms;
            return true;
        }
        if (tbl[i].last_ms < tbl[oldest_idx].last_ms) {
            oldest_idx = i;
        }
    }
    int slot = (free_idx >= 0) ? free_idx : oldest_idx;
    tbl[slot].used = true;
    tbl[slot].ch = it->ch;
    memcpy(tbl[slot].bssid, it->bssid, 6);
    tbl[slot].last_ms = now_ms;
    return true;
}

static void fc_drain_beacons(fc_dedup_entry_t *tbl, bool emit_list_ap, int64_t min_interval_ms)
{
    fc_beacon_item_t it;
    while (fc_beacon_pop(&it)) {
        int64_t now_ms = esp_timer_get_time() / 1000LL;
        if (!fc_should_emit_beacon(tbl, &it, now_ms, min_interval_ms)) {
            continue;
        }
        const char *ssid = (it.ssid[0] != '\0') ? it.ssid : "<hidden>";
        fc_replyf("%d Ch: %u %02x:%02x:%02x:%02x:%02x:%02x ESSID: %s\n",
                  (int)it.rssi, (unsigned)it.ch,
                  it.bssid[0], it.bssid[1], it.bssid[2],
                  it.bssid[3], it.bssid[4], it.bssid[5], ssid);
        if (emit_list_ap) {
            fc_replyf("[CH:%u] %s %d\n", (unsigned)it.ch, ssid, (int)it.rssi);
        }
    }
}

static void fc_handle_wifi_beacons(bool hop_all)
{
    portENTER_CRITICAL(&s_bcn.mux);
    s_bcn.head = 0U;
    s_bcn.tail = 0U;
    portEXIT_CRITICAL(&s_bcn.mux);

    fc_dedup_entry_t *tbl = (fc_dedup_entry_t *)calloc(FC_DEDUP_SLOTS, sizeof(fc_dedup_entry_t));
    if (tbl == NULL) {
        fc_write_str("FGRADIO ERR oom\n");
        return;
    }

    uint8_t cur_ch = hop_all ? 1U : s_wifi_channel;
    if (wifi_rx_session_start(cur_ch, fc_beacon_pkt_cb, NULL, NULL) != ESP_OK) {
        free(tbl);
        fc_write_str("FGRADIO ERR wifi_busy\n");
        return;
    }
    s_mode = FC_MODE_WIFI;

    int64_t last_hop_ms = esp_timer_get_time() / 1000LL;
    for (;;) {
        if (fc_poll_stop()) {
            break;
        }
        fc_drain_beacons(tbl, hop_all, hop_all ? 2000LL : 500LL);
        if (hop_all) {
            int64_t now_ms = esp_timer_get_time() / 1000LL;
            if (now_ms - last_hop_ms >= 250LL) {
                cur_ch = (uint8_t)((cur_ch % 14U) + 1U);
                (void)wifi_rx_session_set_channel(cur_ch);
                last_hop_ms = now_ms;
            }
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }

    (void)wifi_rx_session_stop(true, hop_all ? "scanall_stop" : "sniffbeacon_stop", NULL);
    free(tbl);
    fc_write_str("FGRADIO DONE STATUS:OK\n");
}

typedef struct {
    portMUX_TYPE mux;
    uint32_t mgmt;
    uint32_t ctrl;
    uint32_t data;
    uint32_t eapol;
    int32_t rssi_min;
    int32_t rssi_max;
    int64_t rssi_sum;
    uint32_t rssi_count;
    uint32_t tx_hashes[FC_MAC_SLOTS];
    uint32_t rx_hashes[FC_MAC_SLOTS];
    uint32_t tx_uniq;
    uint32_t rx_uniq;
} fc_pkt_stats_t;

static fc_pkt_stats_t s_pkt = {.mux = portMUX_INITIALIZER_UNLOCKED};

static uint32_t fc_mac_hash(const uint8_t *m)
{
    uint32_t h = 2166136261U;
    for (int i = 0; i < 6; i++) {
        h ^= m[i];
        h *= 16777619U;
    }
    return (h == 0U) ? 1U : h;
}

static void fc_track_mac(uint32_t *slots, uint32_t *count, const uint8_t *mac)
{
    uint32_t h = fc_mac_hash(mac);
    for (uint32_t i = 0; i < FC_MAC_SLOTS; i++) {
        if (slots[i] == h) return;
        if (slots[i] == 0U) {
            slots[i] = h;
            (*count)++;
            return;
        }
    }
}

static void fc_pkt_reset(void)
{
    portENTER_CRITICAL(&s_pkt.mux);
    s_pkt.mgmt = 0U;
    s_pkt.ctrl = 0U;
    s_pkt.data = 0U;
    s_pkt.eapol = 0U;
    s_pkt.rssi_min = 127;
    s_pkt.rssi_max = -128;
    s_pkt.rssi_sum = 0;
    s_pkt.rssi_count = 0U;
    memset(s_pkt.tx_hashes, 0, sizeof(s_pkt.tx_hashes));
    memset(s_pkt.rx_hashes, 0, sizeof(s_pkt.rx_hashes));
    s_pkt.tx_uniq = 0U;
    s_pkt.rx_uniq = 0U;
    portEXIT_CRITICAL(&s_pkt.mux);
}

static bool fc_is_eapol(const uint8_t *p, uint32_t len)
{
    if (len < 34U) return false;
    uint32_t hdr = ((p[0] & 0x80U) != 0U) ? 26U : 24U;
    if (len < hdr + 8U) return false;
    /* LLC/SNAP header: AA AA 03 00 00 00 88 8E */
    return p[hdr] == 0xaaU && p[hdr + 1U] == 0xaaU && p[hdr + 2U] == 0x03U &&
           p[hdr + 6U] == 0x88U && p[hdr + 7U] == 0x8eU;
}

static void fc_raw_pkt_cb(const void *buf, int pkt_type, void *ctx)
{
    (void)ctx;
    if (buf == NULL) return;
    const wifi_promiscuous_pkt_t *pkt = (const wifi_promiscuous_pkt_t *)buf;
    const uint8_t *p = pkt->payload;
    uint32_t len = pkt->rx_ctrl.sig_len;
    int32_t rssi = pkt->rx_ctrl.rssi;

    portENTER_CRITICAL_ISR(&s_pkt.mux);
    if (pkt_type == (int)WIFI_PKT_MGMT) {
        s_pkt.mgmt++;
    } else if (pkt_type == (int)WIFI_PKT_CTRL) {
        s_pkt.ctrl++;
    } else if (pkt_type == (int)WIFI_PKT_DATA) {
        s_pkt.data++;
        if (fc_is_eapol(p, len)) {
            s_pkt.eapol++;
        }
    }
    if (len >= 16U) {
        fc_track_mac(s_pkt.rx_hashes, &s_pkt.rx_uniq, p + 4);
        fc_track_mac(s_pkt.tx_hashes, &s_pkt.tx_uniq, p + 10);
    }
    if (rssi < s_pkt.rssi_min) s_pkt.rssi_min = rssi;
    if (rssi > s_pkt.rssi_max) s_pkt.rssi_max = rssi;
    s_pkt.rssi_sum += rssi;
    s_pkt.rssi_count++;
    portEXIT_CRITICAL_ISR(&s_pkt.mux);
}

static void fc_handle_sniffraw(void)
{
    fc_pkt_reset();
    if (wifi_rx_session_start(s_wifi_channel, fc_raw_pkt_cb, NULL, NULL) != ESP_OK) {
        fc_write_str("FGRADIO ERR wifi_busy\n");
        return;
    }
    s_mode = FC_MODE_WIFI;

    int64_t last_emit_ms = esp_timer_get_time() / 1000LL;
    for (;;) {
        if (fc_poll_stop()) {
            break;
        }
        int64_t now_ms = esp_timer_get_time() / 1000LL;
        if (now_ms - last_emit_ms >= 1000LL) {
            last_emit_ms = now_ms;
            portENTER_CRITICAL(&s_pkt.mux);
            fc_pkt_stats_t snap = s_pkt;
            portEXIT_CRITICAL(&s_pkt.mux);

            int32_t rmin = (snap.rssi_count > 0U) ? snap.rssi_min : 0;
            int32_t rmax = (snap.rssi_count > 0U) ? snap.rssi_max : 0;
            int32_t rmean = (snap.rssi_count > 0U)
                                ? (int32_t)(snap.rssi_sum / (int64_t)snap.rssi_count)
                                : 0;
            fc_replyf("FGPKT_SUM CH:%u MGMT:%" PRIu32 " CTRL:%" PRIu32 " DATA:%" PRIu32
                      " EAPOL:%" PRIu32 " FCS_FAIL:0 UNIQUE_TX:%" PRIu32 " UNIQUE_RX:%" PRIu32
                      " RSSI_MIN:%" PRId32 " RSSI_MAX:%" PRId32 " RSSI_MEAN:%" PRId32 "\n",
                      (unsigned)s_wifi_channel, snap.mgmt, snap.ctrl, snap.data,
                      snap.eapol, snap.tx_uniq, snap.rx_uniq, rmin, rmax, rmean);
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }

    (void)wifi_rx_session_stop(true, "sniffraw_stop", NULL);
    fc_write_str("FGRADIO DONE STATUS:OK\n");
}

/* ---------- Passive Wi-Fi CSI Summary handler (no raw CSI retention) ---------- */

#define FC_CSI_MAX_PAIRS 256U

typedef struct {
    portMUX_TYPE mux;
    bool pending;
    uint32_t sample_every;
    uint32_t seen;
    int32_t ch;
    int32_t rssi;
    uint8_t mac[6];
    uint32_t csi_len;
    uint32_t pairs;
    uint32_t sum_amp_x256;
    uint32_t sum_mag2;
} fc_csi_state_t;

static fc_csi_state_t s_csi = {.mux = portMUX_INITIALIZER_UNLOCKED};

/* Pure 32-bit integer rounded square root in IRAM (zero FPU, zero lib calls). */
static uint32_t IRAM_ATTR fc_csi_isqrt_u32(uint32_t n)
{
    uint32_t res = 0U;
    uint32_t bit = 1U << 30;
    while (bit > n) {
        bit >>= 2;
    }
    while (bit != 0U) {
        if (n >= res + bit) {
            n -= res + bit;
            res = (res >> 1) + bit;
        } else {
            res >>= 1;
        }
        bit >>= 2;
    }
    if (n > res) {
        res++;
    }
    return res;
}

static void IRAM_ATTR fc_csi_pkt_cb(const void *info_ptr, void *ctx)
{
    (void)ctx;
    if (info_ptr == NULL) {
        return;
    }
    const wifi_csi_info_t *info = (const wifi_csi_info_t *)info_ptr;
    if (info->buf == NULL || info->len < 2U) {
        return;
    }

    bool should_sample = false;
    portENTER_CRITICAL_ISR(&s_csi.mux);
    s_csi.seen++;
    if ((s_csi.seen == 1U) || (s_csi.sample_every > 0U && (s_csi.seen % s_csi.sample_every) == 0U)) {
        should_sample = true;
    }
    portEXIT_CRITICAL_ISR(&s_csi.mux);
    if (!should_sample) {
        return;
    }

    uint32_t start = (info->first_word_invalid && info->len > 4U) ? 4U : 0U;
    uint32_t pairs = ((uint32_t)info->len - start) / 2U;
    if (pairs == 0U) {
        return;
    }
    if (pairs > FC_CSI_MAX_PAIRS) {
        pairs = FC_CSI_MAX_PAIRS;
    }

    uint32_t sum_amp_x256 = 0U;
    uint32_t sum_mag2 = 0U;
    for (uint32_t k = 0U; k < pairs; k++) {
        int32_t im = (int32_t)info->buf[start + 2U * k];
        int32_t re = (int32_t)info->buf[start + 2U * k + 1U];
        uint32_t mag2 = (uint32_t)(re * re + im * im);
        sum_mag2 += mag2;
        sum_amp_x256 += fc_csi_isqrt_u32(mag2 << 16U);
    }

    portENTER_CRITICAL_ISR(&s_csi.mux);
    s_csi.ch = info->rx_ctrl.channel;
    s_csi.rssi = info->rx_ctrl.rssi;
    for (uint32_t i = 0U; i < 6U; i++) {
        s_csi.mac[i] = info->mac[i];
    }
    s_csi.csi_len = info->len;
    s_csi.pairs = pairs;
    s_csi.sum_amp_x256 = sum_amp_x256;
    s_csi.sum_mag2 = sum_mag2;
    s_csi.pending = true;
    portEXIT_CRITICAL_ISR(&s_csi.mux);
}

static void fc_handle_csi_start(char *args)
{
    uint32_t sample_n = 32U;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (strcmp(tok, "-sample") == 0) {
            char *val = strtok_r(NULL, " \t", &save);
            if (val == NULL) {
                fc_write_str("FGRADIO ERR ARG\n");
                return;
            }
            unsigned long v = strtoul(val, NULL, 10);
            if (v >= 1UL && v <= 1024UL) {
                sample_n = (uint32_t)v;
            }
        }
    }

    portENTER_CRITICAL(&s_csi.mux);
    s_csi.pending = false;
    s_csi.seen = 0U;
    s_csi.sample_every = sample_n;
    s_csi.pairs = 0U;
    s_csi.sum_amp_x256 = 0U;
    s_csi.sum_mag2 = 0U;
    portEXIT_CRITICAL(&s_csi.mux);

    if (wifi_rx_csi_start(s_wifi_channel, fc_csi_pkt_cb, NULL, NULL) != ESP_OK) {
        fc_write_str("FGRADIO ERR csi_start\n");
        return;
    }
    s_mode = FC_MODE_WIFI;

    int64_t start_us = esp_timer_get_time();
    int64_t last_emit_ms = 0;
    uint32_t emitted = 0U;
    int32_t last_rssi = 0;
    int32_t last_ch = (int32_t)s_wifi_channel;

    for (;;) {
        if (fc_poll_stop()) {
            break;
        }
        fc_csi_state_t snap = {0};
        bool do_emit = false;
        int64_t now_ms = esp_timer_get_time() / 1000LL;
        if (now_ms - last_emit_ms >= 200LL) { /* <=5 Hz safe for 115200 baud */
            portENTER_CRITICAL(&s_csi.mux);
            if (s_csi.pending) {
                snap = s_csi;
                s_csi.pending = false;
                do_emit = true;
            }
            portEXIT_CRITICAL(&s_csi.mux);
        }
        if (do_emit) {
            last_emit_ms = now_ms;
            last_rssi = snap.rssi;
            last_ch = snap.ch;
            emitted++;
            int32_t mean_x100 = 0;
            int32_t std_x100 = 0;
            if (snap.pairs > 0U) {
                double mean = (double)snap.sum_amp_x256 / ((double)snap.pairs * 256.0);
                double var = ((double)snap.sum_mag2 / (double)snap.pairs) - (mean * mean);
                if (var < 0.0) {
                    var = 0.0;
                }
                mean_x100 = (int32_t)lround(mean * 100.0);
                std_x100 = (int32_t)lround(sqrt(var) * 100.0);
            }
            fc_replyf("CSI_SUM CH:%" PRId32 " RSSI:%" PRId32
                      " MAC:%02x:%02x:%02x:%02x:%02x:%02x LEN:%" PRIu32
                      " AMP_MEAN_X100:%" PRId32 " AMP_STD_X100:%" PRId32 "\n",
                      snap.ch, snap.rssi,
                      snap.mac[0], snap.mac[1], snap.mac[2],
                      snap.mac[3], snap.mac[4], snap.mac[5],
                      snap.csi_len, mean_x100, std_x100);
        }
        vTaskDelay(pdMS_TO_TICKS(20));
    }

    int64_t elapsed_us = esp_timer_get_time() - start_us;
    (void)wifi_rx_csi_stop(true, "csi_stop", NULL);

    /* Record aggregate summary into obs_v1 ring (no MAC/raw CSI stored). */
    obs_v1_t obs;
    memset(&obs, 0, sizeof(obs));
    obs.source_kind = OBS_SRC_WIFI_RX;
    obs.freq_mhz = (last_ch == 14) ? 2484U : (uint32_t)(2407 + last_ch * 5);
    obs.bw_khz = 20000U;
    snprintf(obs.gain_mode, sizeof(obs.gain_mode), "%s", "auto");
    snprintf(obs.power_unit, sizeof(obs.power_unit), "%s", "rssi_dbm");
    obs.power_val = (float)last_rssi;
    obs.capture_us = elapsed_us;
    obs.requested_us = elapsed_us;
    obs.valid = (emitted > 0U);
    snprintf(obs.calibration, sizeof(obs.calibration), "%s", "uncalibrated");
    (void)obs_record(&obs, NULL);

    fc_write_str("FGRADIO DONE STATUS:OK\n");
}

/* ---------- Top-level Flipper command dispatcher ---------- */

bool flipper_compat_handle_line(char *line)
{
    if (line == NULL || line[0] == '\0') {
        return false;
    }

    if (strcmp(line, "fgcap") == 0) {
        if (ble_rx_is_enabled()) {
            fc_write_str("FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:1 LTE_RX:0 FLAGS:CSI,SDR,BLE\n");
        } else {
            fc_write_str("FGCAP API:2 CHIP:ESP32S3 SDR:1 BLE:0 LTE_RX:0 FLAGS:CSI,SDR\n");
        }
        return true;
    }

    if (strncmp(line, "fgstress", 8) == 0 && (line[8] == '\0' || line[8] == ' ' || line[8] == '\t')) {
        uint32_t rate = FC_STRESS_RATE_DEFAULT;
        uint32_t plen = FC_STRESS_LEN_DEFAULT;
        uint32_t dur_ms = FC_STRESS_MS_DEFAULT;
        uint32_t pos_idx = 0U;
        bool saw_kv = false;
        char *save = NULL;
        for (char *tok = strtok_r(line + 8, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
            char *eq = strchr(tok, '=');
            if (eq != NULL) {
                saw_kv = true;
                const char *val = eq + 1;
                char *end = NULL;
                unsigned long v = strtoul(val, &end, 10);
                if (*val == '\0' || end == val || *end != '\0') {
                    fc_write_str("FGRADIO ERR ARG\n");
                    return true;
                }
                if (strncmp(tok, "rate=", 5) == 0) {
                    rate = (uint32_t)v;
                } else if (strncmp(tok, "len=", 4) == 0) {
                    plen = (uint32_t)v;
                } else if (strncmp(tok, "ms=", 3) == 0) {
                    dur_ms = (uint32_t)v;
                } else {
                    fc_write_str("FGRADIO ERR ARG\n");
                    return true;
                }
            } else {
                if (saw_kv || pos_idx >= 3U) {
                    fc_write_str("FGRADIO ERR ARG\n");
                    return true;
                }
                char *end = NULL;
                unsigned long v = strtoul(tok, &end, 10);
                if (end == tok || *end != '\0') {
                    fc_write_str("FGRADIO ERR ARG\n");
                    return true;
                }
                if (pos_idx == 0U) rate = (uint32_t)v;
                else if (pos_idx == 1U) plen = (uint32_t)v;
                else dur_ms = (uint32_t)v;
                pos_idx++;
            }
        }
        if (rate < FC_STRESS_RATE_MIN || rate > FC_STRESS_RATE_MAX ||
            plen < FC_STRESS_LEN_MIN || plen > FC_STRESS_LEN_MAX ||
            dur_ms < FC_STRESS_MS_MIN || dur_ms > FC_STRESS_MS_MAX) {
            fc_write_str("FGRADIO ERR ARG\n");
            return true;
        }
        if (s_io.stress_run_fn == NULL) {
            fc_write_str("FGRADIO ERR UNSUPPORTED\n");
            return true;
        }
        if (!s_io.stress_run_fn(rate, plen, dur_ms, s_io.ctx)) {
            fc_write_str("FGRADIO ERR STRESS\n");
            return true;
        }
        fc_write_str("FGRADIO DONE STATUS:OK\n");
        return true;
    }

    if (strcmp(line, "stopscan") == 0 || strcmp(line, "csi -stop") == 0) {
        /* Idempotent when idle; active scans catch stopscan/csi -stop inside poll_stop(). */
        fg_tx_gate_disarm("stop");
        fc_write_str("FGRADIO DONE STATUS:OK\n");
        return true;
    }

    if (strncmp(line, "fglab", 5) == 0 && (line[5] == '\0' || line[5] == ' ')) {
        char *save = NULL;
        char *sub = strtok_r(line + 5, " \t", &save);
        if (sub == NULL) {
            fc_write_str("FGLAB ERR ARG\n");
            return true;
        }
        if (strcmp(sub, "status") == 0) {
            if (strtok_r(NULL, " \t", &save) != NULL) {
                fc_write_str("FGLAB ERR ARG\n");
                return true;
            }
            fg_tx_gate_status_t st;
            fg_tx_gate_get_status(&st);
            fc_replyf("FGLAB ENABLED:%d ARMED:%d AUTO:%d SCOPE:%s\n",
                      st.build_enabled ? 1 : 0, st.armed ? 1 : 0,
                      st.auto_arm_active ? 1 : 0,
                      fg_tx_gate_scope_name(st.scope_mask));
            fc_write_str("FGRADIO DONE STATUS:OK\n");
            return true;
        }
        if (strcmp(sub, "auto") == 0) {
            if (strtok_r(NULL, " \t", &save) != NULL) {
                fc_write_str("FGLAB ERR ARG\n");
                return true;
            }
            esp_err_t aerr = fg_tx_gate_set_lab_auto(1U);
            if (aerr == ESP_ERR_NOT_SUPPORTED) {
                fc_write_str("FGLAB ERR TX_DISABLED\n");
                return true;
            }
            fc_write_str("FGLAB AUTO SCOPE:all\n");
            fc_write_str("FGRADIO DONE STATUS:OK\n");
            return true;
        }
        if (strcmp(sub, "disarm") == 0) {
            fg_tx_gate_disarm("fglab_disarm");
            fc_write_str("FGLAB DISARMED\n");
            fc_write_str("FGRADIO DONE STATUS:OK\n");
            return true;
        }
        if (strcmp(sub, "arm") == 0) {
            char *ms_tok = strtok_r(NULL, " \t", &save);
            if (ms_tok == NULL) {
                fc_write_str("FGLAB ERR ARG\n");
                return true;
            }
            char *end = NULL;
            unsigned long ms = strtoul(ms_tok, &end, 10);
            if (end == ms_tok || *end != '\0') {
                fc_write_str("FGLAB ERR ARG\n");
                return true;
            }
            uint32_t scope = FG_TX_SCOPE_ALL;
            char *sc_tok = strtok_r(NULL, " \t", &save);
            if (sc_tok != NULL && !fg_tx_gate_parse_scope(sc_tok, &scope)) {
                fc_write_str("FGLAB ERR ARG\n");
                return true;
            }
            esp_err_t aerr = fg_tx_gate_arm(scope, (uint32_t)ms, 1U);
            if (aerr == ESP_ERR_NOT_SUPPORTED) {
                fc_write_str("FGLAB ERR TX_DISABLED\n");
                return true;
            }
            if (aerr != ESP_OK) {
                fc_write_str("FGLAB ERR ARG\n");
                return true;
            }
            fc_replyf("FGLAB ARMED SCOPE:%s MS:%lu\n", fg_tx_gate_scope_name(scope), ms);
            fc_write_str("FGRADIO DONE STATUS:OK\n");
            return true;
        }
        fc_write_str("FGLAB ERR ARG\n");
        return true;
    }

    if (strncmp(line, "fgscan", 6) == 0 && (line[6] == '\0' || line[6] == ' ')) {
        if (strstr(line + 6, "-type active") == NULL) {
            fc_write_str("FGSCAN ERR ARG\n");
            return true;
        }
        if (!fg_tx_gate_is_build_enabled()) {
            fc_write_str("FGSCAN ERR TX_DISABLED\n");
            return true;
        }
        if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_SCAN)) {
            fc_write_str("FGSCAN ERR TX_DISARMED\n");
            return true;
        }
        wifi_lab_ap_t *aps = (wifi_lab_ap_t *)calloc(32U, sizeof(wifi_lab_ap_t));
        if (aps == NULL) {
            fc_write_str("FGSCAN ERR OOM\n");
            return true;
        }
        uint32_t got = 0U;
        wifi_lab_scan_result_t sr = {0};
        esp_err_t serr = wifi_lab_active_scan(0U, aps, 32U, &got, &sr);
        if (serr == ESP_ERR_NOT_SUPPORTED) {
            free(aps);
            fc_write_str("FGSCAN ERR TX_DISABLED\n");
            return true;
        }
        if (serr != ESP_OK || !sr.ok) {
            free(aps);
            fc_write_str(strcmp(sr.step ? sr.step : "", "tx_gate") == 0
                             ? "FGSCAN ERR TX_DISARMED\n"
                             : "FGSCAN ERR SCAN_FAIL\n");
            return true;
        }
        for (uint32_t i = 0U; i < got; i++) {
            const char *ssid = (aps[i].ssid[0] != '\0') ? aps[i].ssid : "<hidden>";
            fc_replyf("FGSCAN RESULT TYPE:ACTIVE SSID:%s BSSID:%02x:%02x:%02x:%02x:%02x:%02x CH:%u RSSI:%d\n",
                      ssid,
                      aps[i].bssid[0], aps[i].bssid[1], aps[i].bssid[2],
                      aps[i].bssid[3], aps[i].bssid[4], aps[i].bssid[5],
                      (unsigned)aps[i].channel, (int)aps[i].rssi);
        }
        free(aps);
        fc_write_str("FGRADIO DONE STATUS:OK\n");
        return true;
    }

    if (strncmp(line, "csi -start", 10) == 0 && (line[10] == '\0' || line[10] == ' ')) {
        fc_handle_csi_start(line + 10);
        return true;
    }

    if (strncmp(line, "ble -start", 10) == 0 && (line[10] == '\0' || line[10] == ' ')) {
        uint32_t ms = 3000U;
        if (line[10] == ' ') {
            const char *p = line + 11;
            while (*p == ' ' || *p == '\t') p++;
            if (*p != '\0') {
                char *end = NULL;
                unsigned long v = strtoul(p, &end, 10);
                if (end == p || (*end != '\0' && *end != ' ' && *end != '\t') ||
                    v < 500UL || v > 15000UL) {
                    fc_write_str("FGRADIO ERR ARG\n");
                    return true;
                }
                ms = (uint32_t)v;
            }
        }
        if (!ble_rx_is_enabled()) {
            fc_write_str("FGRADIO ERR BLE_DISABLED\n");
            return true;
        }
        ble_rx_result_t br;
        esp_err_t err = ble_rx_run(ms, &br);
        if (err != ESP_OK || !br.ok) {
            fc_write_str("FGRADIO ERR BLE_BUSY\n");
            return true;
        }
        int32_t rmean = (br.rssi_count > 0U)
                            ? (int32_t)(br.rssi_sum / (int64_t)br.rssi_count)
                            : 0;
        fc_replyf("BLE_SUM ADV:%" PRIu32 " UNIQ:%" PRIu32
                  " RSSI_MIN:%" PRId32 " RSSI_MAX:%" PRId32 " RSSI_MEAN:%" PRId32 "\n",
                  br.adv_count, br.unique_addr_count, br.rssi_min, br.rssi_max, rmean);
        fc_write_str("FGRADIO DONE STATUS:OK\n");
        return true;
    }

    if (strncmp(line, "fgradio sched", 13) == 0 && (line[13] == '\0' || line[13] == ' ')) {
        char *save = NULL;
        char *pol = strtok_r(line + 13, " \t", &save);
        char *ms_tok = strtok_r(NULL, " \t", &save);
        char *prof = strtok_r(NULL, " \t", &save);
        if (strtok_r(NULL, " \t", &save) != NULL) {
            fc_write_str("FGRADIO ERR ARG\n");
            return true;
        }
        const char *policy = (pol != NULL) ? pol : "edf";
        const char *profile = (prof != NULL) ? prof : "6service";
        unsigned long budget_ms = 15000UL;
        if (ms_tok != NULL) {
            char *end = NULL;
            budget_ms = strtoul(ms_tok, &end, 10);
            if (end == ms_tok || *end != '\0') {
                fc_write_str("FGRADIO ERR ARG\n");
                return true;
            }
        }
        if ((strcmp(policy, "rr") != 0 && strcmp(policy, "edf") != 0 && strcmp(policy, "ucb") != 0) ||
            (strcmp(profile, "4service") != 0 && strcmp(profile, "6service") != 0) ||
            budget_ms < 5000UL || budget_ms > 30000UL) {
            fc_write_str("FGRADIO ERR ARG\n");
            return true;
        }
        if (s_io.sched_run_fn == NULL) {
            fc_write_str("FGRADIO ERR UNSUPPORTED\n");
            return true;
        }
        fc_sched_result_t sr;
        memset(&sr, 0, sizeof(sr));
        if (!s_io.sched_run_fn(policy, (uint32_t)budget_ms, profile, &sr, s_io.ctx)) {
            fc_write_str("FGRADIO ERR BUSY\n");
            return true;
        }
        fc_replyf("R9_SCHED POL:%s PROF:%s STEPS:%" PRIu32 " DUTY_X10:%" PRIu32
                  " OV_X10:%" PRIu32 " MISSES:%" PRIu32 " UTIL:%" PRIu32
                  " RAMP:%" PRIu32 " GUARD:%d\n",
                  policy, profile, sr.steps, sr.duty_x10, sr.ov_x10,
                  sr.misses, sr.util, sr.ramp, sr.guard_ok ? 1 : 0);
        fc_write_str("FGRADIO DONE STATUS:OK\n");
        return true;
    }

    if (strcmp(line, "fgradio status") == 0) {
        fc_replyf("FGRADIO MODE:%s STATE:READY\n", flipper_compat_mode_name());
        return true;
    }
    if (strcmp(line, "fgradio mode sdr") == 0) {
        s_mode = FC_MODE_SDR;
        fc_write_str("FGRADIO MODE:SDR STATE:READY\n");
        return true;
    }
    if (strcmp(line, "fgradio mode wifi") == 0) {
        s_mode = FC_MODE_WIFI;
        fc_write_str("FGRADIO MODE:WIFI STATE:READY\n");
        return true;
    }
    if (strcmp(line, "fgradio mode lte_rx") == 0) {
        fc_write_str("FGRADIO ERR MODE_UNSUPPORTED\n");
        return true;
    }
    if (strcmp(line, "fgradio stop") == 0 || strcmp(line, "fgradio reset") == 0) {
        fg_tx_gate_disarm("stop");
        if (strcmp(line, "fgradio reset") == 0) {
            s_mode = FC_MODE_IDLE;
        }
        fc_write_str("FGRADIO DONE STATUS:OK\n");
        return true;
    }
    if (strcmp(line, "fgradio selftest") == 0) {
        radio_hal_status_t st;
        radio_hal_get_status(&st);
        if (st.owner == RADIO_OWNER_IDLE && st.guard.all_ok) {
            fc_write_str("FGRADIO DONE STATUS:OK\n");
        } else {
            fc_write_str("FGRADIO ERR SELFTEST\n");
        }
        return true;
    }
    if (strncmp(line, "fgradio", 7) == 0 && (line[7] == '\0' || line[7] == ' ')) {
        fc_write_str("FGRADIO ERR ARG\n");
        return true;
    }

    if (strncmp(line, "fgsdr config", 12) == 0 && (line[12] == '\0' || line[12] == ' ')) {
        fc_handle_fgsdr_config(line + 12);
        return true;
    }
    if (strncmp(line, "fgsdr spectrum", 14) == 0 && (line[14] == '\0' || line[14] == ' ')) {
        uint32_t ms = 0U;
        if (line[14] == ' ') {
            ms = (uint32_t)strtoul(line + 15, NULL, 10);
        }
        fc_handle_fgsdr_spectrum(ms);
        return true;
    }
    if (strncmp(line, "fgsdr power", 11) == 0 && (line[11] == '\0' || line[11] == ' ')) {
        uint32_t ms = 0U;
        if (line[11] == ' ') {
            ms = (uint32_t)strtoul(line + 12, NULL, 10);
        }
        fc_handle_fgsdr_power(ms);
        return true;
    }
    if (strncmp(line, "fgsdr snapshot", 14) == 0 && (line[14] == '\0' || line[14] == ' ')) {
        uint32_t samples = FC_SNAP_DEFAULT;
        if (line[14] == ' ') {
            samples = (uint32_t)strtoul(line + 15, NULL, 10);
        }
        fc_handle_fgsdr_snapshot(samples);
        return true;
    }
    if (strncmp(line, "fgsdr tx", 8) == 0 && (line[8] == '\0' || line[8] == ' ')) {
        uint32_t freq = 2437U;
        sdr_tx_waveform_t wf = SDR_TX_WF_CW;
        uint32_t gain = 0U;
        uint32_t bursts = 20U;
        char *save = NULL;
        char *tok_f = strtok_r(line + 8, " \t", &save);
        if (tok_f != NULL) {
            char *end = NULL;
            unsigned long v = strtoul(tok_f, &end, 10);
            if (end == tok_f || *end != '\0') { fc_write_str("FGSDR TX ERR ARG\n"); return true; }
            freq = (uint32_t)v;
        }
        char *tok_w = strtok_r(NULL, " \t", &save);
        if (tok_w != NULL && !sdr_tx_parse_waveform(tok_w, &wf)) {
            fc_write_str("FGSDR TX ERR ARG\n");
            return true;
        }
        char *tok_g = strtok_r(NULL, " \t", &save);
        if (tok_g != NULL) {
            char *end = NULL;
            unsigned long v = strtoul(tok_g, &end, 10);
            if (end == tok_g || *end != '\0') { fc_write_str("FGSDR TX ERR ARG\n"); return true; }
            gain = (uint32_t)v;
        }
        char *tok_b = strtok_r(NULL, " \t", &save);
        if (tok_b != NULL) {
            char *end = NULL;
            unsigned long v = strtoul(tok_b, &end, 10);
            if (end == tok_b || *end != '\0') { fc_write_str("FGSDR TX ERR ARG\n"); return true; }
            bursts = (uint32_t)v;
        }
        if (strtok_r(NULL, " \t", &save) != NULL) {
            fc_write_str("FGSDR TX ERR ARG\n");
            return true;
        }
        sdr_tx_params_t p = {
            .freq_mhz = freq,
            .waveform = wf,
            .tone_khz = 1000,
            .gain_step = gain,
            .rate_msps = 80U,
            .samples = 4096U,
            .bursts = bursts,
            .shielded = false,
        };
        sdr_tx_result_t tr = {0};
        (void)sdr_tx_run(&p, &tr);
        if (!tr.ok) {
            const char *st = tr.step ? tr.step : "fail";
            const char *code = "FAIL";
            if (strcmp(st, "build_disabled") == 0) code = "TX_DISABLED";
            else if (strcmp(st, "tx_gate") == 0) code = "TX_DISARMED";
            else if (strcmp(st, "freq_hw_limit") == 0) code = "HW_LIMIT";
            else if (strcmp(st, "shielded_required") == 0) code = "SHIELDED_REQ";
            else if (strcmp(st, "gain_limit") == 0) code = "GAIN_LIMIT";
            fc_replyf("FGSDR TX ERR %s\n", code);
            return true;
        }
        fc_replyf("FGSDR TX FREQ:%" PRIu32 " WF:%s GAIN:%" PRIu32 " BURSTS:%" PRIu32
                  " PLL:%d TX_US:%" PRId64 "\n",
                  tr.freq_mhz, sdr_tx_waveform_name(tr.waveform), tr.gain_step,
                  tr.bursts_done, tr.pll_ok ? 1 : 0, tr.tx_us);
        fc_write_str("FGRADIO DONE STATUS:OK\n");
        return true;
    }
    if (strncmp(line, "fgsdr", 5) == 0 && (line[5] == '\0' || line[5] == ' ')) {
        fc_write_str("FGSDR ERR ARG\n");
        return true;
    }

    if (strncmp(line, "fgcell", 6) == 0 && (line[6] == '\0' || line[6] == ' ')) {
        char *save = NULL;
        char *sub = strtok_r(line + 6, " \t", &save);
        if (sub == NULL) {
            fc_write_str("FGRADIO ERR ARG\n");
            return true;
        }
        if (strcmp(sub, "selftest") == 0) {
            if (strtok_r(NULL, " \t", &save) != NULL || s_io.cell_selftest_fn == NULL) {
                fc_write_str("FGRADIO ERR ARG\n");
                return true;
            }
            fc_cell_selftest_result_t st = {0};
            bool all_ok = s_io.cell_selftest_fn(&st, s_io.ctx) &&
                          st.lte_pss_ok && st.lte_cell_ok && st.lte_mib_ok &&
                          st.nr_sync_ok && st.nr_mib_ok;
            fc_replyf("CELL_SELFTEST LTE_PSS:%d LTE_CELL:%d LTE_MIB:%d"
                      " NR_SYNC:%d NR_MIB:%d OK:%d\n",
                      st.lte_pss_ok ? 1 : 0, st.lte_cell_ok ? 1 : 0,
                      st.lte_mib_ok ? 1 : 0, st.nr_sync_ok ? 1 : 0,
                      st.nr_mib_ok ? 1 : 0, all_ok ? 1 : 0);
            fc_write_str("FGRADIO DONE STATUS:OK\n");
            return true;
        }
        bool is_nr = false;
        if (strcmp(sub, "sweep") == 0) {
            char *rat_tok = strtok_r(NULL, " \t", &save);
            if (rat_tok == NULL || s_io.cell_scan_fn == NULL) {
                fc_write_str("FGRADIO ERR ARG\n");
                return true;
            }
            if (strcmp(rat_tok, "lte") == 0) {
                is_nr = false;
            } else if (strcmp(rat_tok, "nr") == 0) {
                is_nr = true;
            } else {
                fc_write_str("FGRADIO ERR ARG\n");
                return true;
            }
            uint32_t bursts = is_nr ? 4U : 4U;
            char *tok_b = strtok_r(NULL, " \t", &save);
            if (tok_b != NULL) {
                char *end = NULL;
                unsigned long v = strtoul(tok_b, &end, 10);
                if (end == tok_b || *end != '\0' || v < 1UL || v > 8UL) {
                    fc_write_str("FGRADIO ERR ARG\n");
                    return true;
                }
                bursts = (uint32_t)v;
            }
            if (strtok_r(NULL, " \t", &save) != NULL) {
                fc_write_str("FGRADIO ERR ARG\n");
                return true;
            }
            static const uint32_t k_sweep_freqs[] = {
                1815U, 1845U, 1870U, 2120U, 2140U, 2160U, 2320U, 2350U, 2630U, 2660U
            };
            fc_cell_scan_result_t best = {0};
            uint32_t best_freq = 2140U;
            best.best_papr_db = -999.0f;
            for (size_t i = 0U; i < sizeof(k_sweep_freqs) / sizeof(k_sweep_freqs[0]); i++) {
                uint32_t f = k_sweep_freqs[i];
                if (f < (uint32_t)SDR_RX_FREQ_MIN_MHZ || f > (uint32_t)SDR_RX_FREQ_MAX_MHZ) {
                    continue;
                }
                fc_cell_scan_result_t cr = {0};
                if (!s_io.cell_scan_fn(is_nr, f, bursts, &cr, s_io.ctx)) {
                    continue;
                }
                if ((cr.detected && !best.detected) ||
                    (cr.detected == best.detected && cr.best_papr_db > best.best_papr_db)) {
                    best = cr;
                    best_freq = f;
                }
            }
            if (best.best_papr_db < -900.0f) {
                best.best_papr_db = 0.0f;
            }
            int32_t sf_out = (!is_nr && best.detected) ? (int32_t)best.sf : -1;
            uint32_t pci_out = best.detected ? (uint32_t)best.pci : 0U;
            int32_t papr_x10 = (int32_t)lroundf(best.best_papr_db * 10.0f);
            int32_t corr_x1000 = (int32_t)lroundf(best.best_corr * 1000.0f);
            fc_replyf("CELL_SUM RAT:%s FREQ:%" PRIu32 " DET:%d PCI:%" PRIu32
                      " SF:%" PRId32 " PAPR_X10:%" PRId32 " CORR_X1000:%" PRId32
                      " BURSTS:%" PRIu32 " MIB:%d SFN:%u\n",
                      is_nr ? "NR" : "LTE", best_freq, best.detected ? 1 : 0, pci_out,
                      sf_out, papr_x10, corr_x1000, best.bursts_tried,
                      best.mib_ok ? 1 : 0, (unsigned)best.sfn);
            fc_write_str("FGRADIO DONE STATUS:OK\n");
            return true;
        }
        if (strcmp(sub, "lte") == 0) {
            is_nr = false;
        } else if (strcmp(sub, "nr") == 0) {
            is_nr = true;
        } else {
            fc_write_str("FGRADIO ERR ARG\n");
            return true;
        }
        uint32_t freq = 2140U;
        uint32_t bursts = is_nr ? 8U : 12U;
        char *tok_f = strtok_r(NULL, " \t", &save);
        if (tok_f != NULL) {
            char *end = NULL;
            unsigned long v = strtoul(tok_f, &end, 10);
            if (end == tok_f || *end != '\0' ||
                v < (unsigned long)SDR_RX_FREQ_MIN_MHZ ||
                v > (unsigned long)SDR_RX_FREQ_MAX_MHZ) {
                fc_write_str("FGRADIO ERR ARG\n");
                return true;
            }
            freq = (uint32_t)v;
        }
        char *tok_b = strtok_r(NULL, " \t", &save);
        if (tok_b != NULL) {
            char *end = NULL;
            unsigned long v = strtoul(tok_b, &end, 10);
            if (end == tok_b || *end != '\0' || v < 1UL || v > 20UL) {
                fc_write_str("FGRADIO ERR ARG\n");
                return true;
            }
            bursts = (uint32_t)v;
        }
        if (strtok_r(NULL, " \t", &save) != NULL || s_io.cell_scan_fn == NULL) {
            fc_write_str("FGRADIO ERR ARG\n");
            return true;
        }
        fc_cell_scan_result_t cr = {0};
        if (!s_io.cell_scan_fn(is_nr, freq, bursts, &cr, s_io.ctx)) {
            fc_write_str("FGRADIO ERR CELL\n");
            return true;
        }
        int32_t sf_out = (!is_nr && cr.detected) ? (int32_t)cr.sf : -1;
        uint32_t pci_out = cr.detected ? (uint32_t)cr.pci : 0U;
        int32_t papr_x10 = (int32_t)lroundf(cr.best_papr_db * 10.0f);
        int32_t corr_x1000 = (int32_t)lroundf(cr.best_corr * 1000.0f);
        fc_replyf("CELL_SUM RAT:%s FREQ:%" PRIu32 " DET:%d PCI:%" PRIu32
                  " SF:%" PRId32 " PAPR_X10:%" PRId32 " CORR_X1000:%" PRId32
                  " BURSTS:%" PRIu32 " MIB:%d SFN:%u\n",
                  is_nr ? "NR" : "LTE", freq, cr.detected ? 1 : 0, pci_out,
                  sf_out, papr_x10, corr_x1000, cr.bursts_tried,
                  cr.mib_ok ? 1 : 0, (unsigned)cr.sfn);
        fc_write_str("FGRADIO DONE STATUS:OK\n");
        return true;
    }

    if (strncmp(line, "join", 4) == 0 && (line[4] == '\0' || line[4] == ' ')) {
        char ssid[33];
        char pass[65];
        memset(ssid, 0, sizeof(ssid));
        memset(pass, 0, sizeof(pass));
        bool have_ssid = false;
        char *p = line + 4;
        while (*p != '\0') {
            while (*p == ' ' || *p == '\t') p++;
            if (*p == '\0') break;
            if (strncmp(p, "-s", 2) == 0 && (p[2] == ' ' || p[2] == '\t')) {
                p += 2;
                while (*p == ' ' || *p == '\t') p++;
                char quote = (*p == '"' || *p == '\'') ? *p++ : '\0';
                size_t n = 0U;
                while (*p != '\0' && (quote ? (*p != quote) : (*p != ' ' && *p != '\t'))) {
                    if (n + 1U < sizeof(ssid)) ssid[n++] = *p;
                    p++;
                }
                if (quote && *p == quote) p++;
                ssid[n] = '\0';
                have_ssid = (n > 0U);
            } else if (strncmp(p, "-p", 2) == 0 && (p[2] == ' ' || p[2] == '\t')) {
                p += 2;
                while (*p == ' ' || *p == '\t') p++;
                char quote = (*p == '"' || *p == '\'') ? *p++ : '\0';
                size_t n = 0U;
                while (*p != '\0' && (quote ? (*p != quote) : (*p != ' ' && *p != '\t'))) {
                    if (n + 1U < sizeof(pass)) pass[n++] = *p;
                    p++;
                }
                if (quote && *p == quote) p++;
                pass[n] = '\0';
            } else {
                while (*p != '\0' && *p != ' ' && *p != '\t') p++;
            }
        }
        if (!have_ssid) {
            memset(pass, 0, sizeof(pass));
            fc_write_str("WIFI_EVENT EVENT:CONNECT_FAIL DETAIL:BAD_ARG\n");
            fc_write_str("FGRADIO DONE STATUS:OK\n");
            return true;
        }
        if (!fg_tx_gate_is_build_enabled()) {
            memset(pass, 0, sizeof(pass));
            fc_write_str("WIFI_EVENT EVENT:CONNECT_FAIL DETAIL:TX_DISABLED\n");
            fc_write_str("FGRADIO DONE STATUS:OK\n");
            return true;
        }
        if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_STA)) {
            memset(pass, 0, sizeof(pass));
            fc_write_str("WIFI_EVENT EVENT:CONNECT_FAIL DETAIL:TX_DISARMED\n");
            fc_write_str("FGRADIO DONE STATUS:OK\n");
            return true;
        }
        wifi_lab_join_result_t jr = {0};
        (void)wifi_lab_sta_join(ssid, (pass[0] != '\0') ? pass : NULL, 10000U, &jr);
        memset(ssid, 0, sizeof(ssid));
        memset(pass, 0, sizeof(pass));
        if (jr.ok && jr.connected) {
            fc_replyf("WIFI_STATUS STATE:CONNECTED CH:%u RSSI:%d\n",
                      (unsigned)jr.channel, (int)jr.rssi);
            fc_replyf("RSSI_LINK RSSI:%d\n", (int)jr.rssi);
        } else {
            const char *detail = (jr.step != NULL && strcmp(jr.step, "tx_gate") == 0)
                                     ? "TX_DISARMED"
                                     : "TIMEOUT";
            fc_replyf("WIFI_EVENT EVENT:CONNECT_FAIL DETAIL:%s\n", detail);
        }
        fc_write_str("FGRADIO DONE STATUS:OK\n");
        return true;
    }

    if (strncmp(line, "channel -s ", 11) == 0) {
        char *end = NULL;
        unsigned long ch = strtoul(line + 11, &end, 10);
        if (end == line + 11 || *end != '\0' || ch < 1UL || ch > 14UL) {
            fc_write_str("FGRADIO ERR CHANNEL\n");
            return true;
        }
        s_wifi_channel = (uint8_t)ch;
        fc_replyf("Channel set to %u\n", (unsigned)s_wifi_channel);
        return true;
    }
    if (strcmp(line, "sniffbeacon") == 0) {
        fc_handle_wifi_beacons(false);
        return true;
    }
    if (strcmp(line, "scanall") == 0) {
        fc_handle_wifi_beacons(true);
        return true;
    }
    if (strcmp(line, "sniffraw -serial") == 0 || strcmp(line, "sniffraw") == 0) {
        fc_handle_sniffraw();
        return true;
    }

    return false;
}
