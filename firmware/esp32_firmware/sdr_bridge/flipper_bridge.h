#pragma once
/* FlipperGotchi UART bridge for ESP-SDR (Phase 2).
 *
 * Maps the FlipperGotchi fg* command surface onto the ESP-SDR receive-only
 * internals (frequency, gain, on-chip FFT spectrum, IQ snapshot). All DSP stays
 * on the ESP32; responses are compact text sized for the 115200-baud link.
 *
 * Included from the S2 receiver right after burst_commands.h so the static
 * receiver helpers (frequency_mhz, prepare_rx, gain_command, capture,
 * spectrum_acquire, reply, ...) are in scope. Never transmits.
 *
 * Wire contract (one command per line, '\n' terminated):
 *   fgcap                      -> FGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0
 *   fgradio status             -> FGRADIO MODE:SDR STATE:READY
 *   fgradio mode sdr           -> FGRADIO MODE:SDR STATE:READY
 *   fgradio mode wifi|lte_rx   -> FGRADIO ERR MODE_UNSUPPORTED
 *   fgradio stop|reset         -> FGRADIO DONE STATUS:OK
 *   fgradio selftest           -> FGRADIO DONE STATUS:OK (or FGRADIO ERR ...)
 *   fgsdr config -freq M -rate R -fft B -avg N -gain auto|manual:K
 *                              -> FGSDR CONFIG FREQ:M RATE:R FFT:B AVG:N
 *   fgsdr spectrum [ms]        -> FGSDR SPECTRUM SEQ:n BINS:B RATE:R FREQ:M DATA:<hex>
 *                                 ... then FGRADIO DONE STATUS:OK
 *   fgsdr power [ms]           -> FGSDR POWER MEAN:c PEAK:c UNIT:CODE
 *                                 then FGRADIO DONE STATUS:OK
 *   fgsdr snapshot [samples]   -> FGSDR SNAPSHOT SAMPLES:n RATE:R FREQ:M CRC:<hex> DATA:<hex>
 *                                 then FGRADIO DONE STATUS:OK
 */

#include <inttypes.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "dsps_fft2r.h"
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "spectrum.h"
#include "spectrum_dc.h"
#include "spectrum_fft.h"
#include "spectrum_math.h"

#define FB_MAX_BINS     512u
#define FB_SPECTRUM_BUF (FB_MAX_BINS * 2u + 128u)
#define FB_SNAPSHOT_MAX 4096u
#define FB_SNAPSHOT_MIN 256u

static unsigned fb_rate_code = 6; /* 6 = 16 MS/s */
static unsigned fb_fft_bins = 256;
static unsigned fb_avg = 1;
static uint32_t fb_seq;
static char fb_line[FB_SPECTRUM_BUF];

static const char fb_hexd[] = "0123456789abcdef";

static unsigned fb_rate_code_from_msps(unsigned msps) {
    if (msps == 80) return 0;
    if (msps == 40) return 1;
    if (msps == 16) return 6;
    return 0xFFFFFFFFu;
}

static unsigned fb_msps_from_code(unsigned code) {
    if (code == 0) return 80;
    if (code == 1) return 40;
    if (code == 6) return 16;
    return 0;
}

static bool fb_valid_bins(unsigned n) {
    return n >= 128 && n <= FB_MAX_BINS && (n & (n - 1)) == 0;
}

static void fb_poll(void* c) {
    (void)c;
}

static int16_t fb_clamp16(int32_t v) {
    return v > 32767 ? 32767 : v < -32768 ? -32768 : (int16_t)v;
}

/* One windowed FFT frame: accumulate per-bin power (summed over `avg` frames). */
static bool fb_accumulate(unsigned bins, unsigned rate, unsigned avg, float* power, spectrum_dc_t* dc) {
    spectrum_workspace_t ws = spectrum_workspace();
    memset(power, 0, bins * sizeof(float));
    for (unsigned a = 0; a < avg; a++) {
        const uint32_t* words;
        unsigned elapsed;
        if (!spectrum_acquire(bins, rate, &words, &elapsed)) return false;
        for (unsigned j = 0; j < bins; j++) {
            int32_t i = ((int32_t)(words[j] << 22) >> 22);
            int32_t q = ((int32_t)(words[j] << 12) >> 22);
            ws.fft[2 * j] = fb_clamp16((i * ws.window[j]) >> 9);
            ws.fft[2 * j + 1] = fb_clamp16((q * ws.window[j]) >> 9);
        }
        spectrum_fft_poll(ws.fft, bins, dsps_fft_w_table_sc16, fb_poll, NULL);
        spectrum_dc_apply(dc, ws.fft, bins);
        for (unsigned j = 0; j < bins; j++)
            power[j] += (float)spectrum_complex_power(ws.fft[2 * j], ws.fft[2 * j + 1]);
    }
    return true;
}

static void fb_build_window(unsigned bins) {
    spectrum_workspace_t ws = spectrum_workspace();
    for (unsigned j = 0; j < bins; j++)
        ws.window[j] = (int16_t)lrintf(16383.5f * (1.0f - cosf(2.0f * (float)M_PI * (float)j / (float)bins)));
}

static void fb_spectrum(unsigned ms) {
    if (!spectrum_fft_init() || !fb_valid_bins(fb_fft_bins)) {
        reply("FGSDR ERR spectrum_init\n");
        return;
    }
    fb_build_window(fb_fft_bins);
    spectrum_workspace_t ws = spectrum_workspace();
    spectrum_dc_t dc = {0};
    int64_t start = esp_timer_get_time();
    do {
        if (!fb_accumulate(fb_fft_bins, fb_rate_code, fb_avg, ws.power, &dc)) {
            reply("FGSDR ERR acquire\n");
            break;
        }
        unsigned pos = (unsigned)snprintf(
            fb_line, sizeof(fb_line), "FGSDR SPECTRUM SEQ:%" PRIu32 " BINS:%u RATE:%u FREQ:%u DATA:",
            fb_seq++, fb_fft_bins, fb_msps_from_code(fb_rate_code), frequency_mhz);
        for (unsigned j = 0; j < fb_fft_bins; j++) {
            uint8_t code = spectrum_mean_power_code(ws.power[j] / (float)fb_avg);
            fb_line[pos++] = fb_hexd[code >> 4];
            fb_line[pos++] = fb_hexd[code & 15];
        }
        fb_line[pos++] = '\n';
        fb_line[pos] = '\0';
        reply(fb_line);
        vTaskDelay(pdMS_TO_TICKS(200)); /* <= ~5 FPS, sized for 115200 baud */
    } while (!ms || esp_timer_get_time() - start < (int64_t)ms * 1000);
    reply("FGRADIO DONE STATUS:OK\n");
}

static void fb_power(unsigned ms) {
    if (!spectrum_fft_init() || !fb_valid_bins(fb_fft_bins)) {
        reply("FGSDR ERR spectrum_init\n");
        return;
    }
    fb_build_window(fb_fft_bins);
    spectrum_workspace_t ws = spectrum_workspace();
    spectrum_dc_t dc = {0};
    int64_t start = esp_timer_get_time();
    uint64_t sum = 0, count = 0;
    unsigned peak = 0;
    do {
        if (!fb_accumulate(fb_fft_bins, fb_rate_code, 1, ws.power, &dc)) {
            reply("FGSDR ERR acquire\n");
            return;
        }
        for (unsigned j = 0; j < fb_fft_bins; j++) {
            uint8_t code = spectrum_mean_power_code(ws.power[j]);
            sum += code;
            count++;
            if (code > peak) peak = code;
        }
        vTaskDelay(pdMS_TO_TICKS(50));
    } while (!ms || esp_timer_get_time() - start < (int64_t)ms * 1000);
    unsigned mean = count ? (unsigned)((sum + count / 2) / count) : 0;
    snprintf(fb_line, sizeof(fb_line), "FGSDR POWER MEAN:%u PEAK:%u UNIT:CODE\n", mean, peak);
    reply(fb_line);
    reply("FGRADIO DONE STATUS:OK\n");
}

static void fb_snapshot(unsigned samples) {
    const uint32_t* words;
    unsigned elapsed;
    if (!spectrum_acquire(samples, fb_rate_code, &words, &elapsed)) {
        reply("FGSDR ERR capture\n");
        return;
    }
    uint32_t crc = 0;
    uint8_t pair[2];
    for (unsigned j = 0; j < samples; j++) {
        pair[0] = (uint8_t)((words[j] >> 2) & 255);
        pair[1] = (uint8_t)((words[j] >> 12) & 255);
        crc = esp_rom_crc32_le(crc, pair, 2);
    }
    snprintf(fb_line, sizeof(fb_line), "FGSDR SNAPSHOT SAMPLES:%u RATE:%u FREQ:%u CRC:%08" PRIx32 " DATA:",
             samples, fb_msps_from_code(fb_rate_code), frequency_mhz, crc);
    reply(fb_line);
    char chunk[1025];
    for (unsigned i = 0; i < samples; i += 256) {
        unsigned n = samples - i < 256 ? samples - i : 256;
        for (unsigned k = 0; k < n; k++) {
            uint32_t w = words[i + k];
            uint8_t b0 = (uint8_t)((w >> 2) & 255), b1 = (uint8_t)((w >> 12) & 255);
            chunk[2 * k] = fb_hexd[b0 >> 4];
            chunk[2 * k + 1] = fb_hexd[b0 & 15];
            chunk[2 * k + 2] = fb_hexd[b1 >> 4];
            chunk[2 * k + 3] = fb_hexd[b1 & 15];
        }
        chunk[4 * n] = '\0';
        if (!burst_serial_send(chunk, 4 * n)) {
            reply("\nFGSDR ERR tx\n");
            return;
        }
    }
    reply("\nFGRADIO DONE STATUS:OK\n");
}

static void fb_config(char* args) {
    unsigned new_freq = frequency_mhz, new_rate = fb_rate_code, new_fft = fb_fft_bins, new_avg = fb_avg;
    char gain[24] = "";
    char* save = NULL;
    for (char* tok = strtok_r(args, " ", &save); tok; tok = strtok_r(NULL, " ", &save)) {
        if (!strcmp(tok, "-freq") || !strcmp(tok, "-rate") || !strcmp(tok, "-fft") ||
            !strcmp(tok, "-avg") || !strcmp(tok, "-gain")) {
            char* val = strtok_r(NULL, " ", &save);
            if (!val) {
                reply("FGSDR ERR args\n");
                return;
            }
            if (!strcmp(tok, "-freq")) {
                unsigned v = (unsigned)strtoul(val, NULL, 10);
                if (!frequency_valid(v)) {
                    reply("FGSDR ERR freq\n");
                    return;
                }
                new_freq = v;
            } else if (!strcmp(tok, "-rate")) {
                unsigned v = (unsigned)strtoul(val, NULL, 10);
                unsigned code = fb_rate_code_from_msps(v);
                if (code == 0xFFFFFFFFu) {
                    reply("FGSDR ERR rate\n");
                    return;
                }
                new_rate = code;
            } else if (!strcmp(tok, "-fft")) {
                unsigned v = (unsigned)strtoul(val, NULL, 10);
                if (!fb_valid_bins(v)) {
                    reply("FGSDR ERR fft\n");
                    return;
                }
                new_fft = v;
            } else if (!strcmp(tok, "-avg")) {
                unsigned v = (unsigned)strtoul(val, NULL, 10);
                if (v < 1 || v > 16) {
                    reply("FGSDR ERR avg\n");
                    return;
                }
                new_avg = v;
            } else { /* -gain */
                snprintf(gain, sizeof(gain), "%s", val);
            }
        } else {
            reply("FGSDR ERR args\n");
            return;
        }
    }
    if (gain[0]) {
        if (!strcmp(gain, "auto")) {
            if (!gain_command("GAIN HARDWARE")) {
                reply("FGSDR ERR gain\n");
                return;
            }
        } else if (!strncmp(gain, "manual:", 7) || !strncmp(gain, "manual", 6)) {
            char gline[48];
            snprintf(gline, sizeof(gline), "GAIN MANUAL %u", (unsigned)strtoul(gain + 6, NULL, 10));
            if (!gain_command(gline)) {
                reply("FGSDR ERR gain\n");
                return;
            }
        } else {
            reply("FGSDR ERR gain\n");
            return;
        }
    }
    if (new_freq != frequency_mhz) {
        frequency_mhz = new_freq;
        rx_ready = false;
        prepare_rx();
    }
    fb_rate_code = new_rate;
    fb_fft_bins = new_fft;
    fb_avg = new_avg;
    snprintf(fb_line, sizeof(fb_line), "FGSDR CONFIG FREQ:%u RATE:%u FFT:%u AVG:%u\n", frequency_mhz,
             fb_msps_from_code(fb_rate_code), fb_fft_bins, fb_avg);
    reply(fb_line);
}

static bool flipper_bridge_command(char* line) {
    if (strncmp(line, "fg", 2) != 0) return false;
    if (!strcmp(line, "fgcap")) {
        reply("FGCAP CHIP:ESP32S2 SDR:1 LTE_RX:0\n");
    } else if (!strcmp(line, "fgradio status") || !strcmp(line, "fgradio mode sdr")) {
        reply("FGRADIO MODE:SDR STATE:READY\n");
    } else if (!strncmp(line, "fgradio mode ", 13)) {
        reply("FGRADIO ERR MODE_UNSUPPORTED\n");
    } else if (!strcmp(line, "fgradio stop") || !strcmp(line, "fgradio reset")) {
        if (!strcmp(line, "fgradio reset")) {
            fb_rate_code = 6;
            fb_fft_bins = 256;
            fb_avg = 1;
            fb_seq = 0;
            frequency_mhz = 2412;
            rx_ready = false;
            gain_command("GAIN HARDWARE");
            prepare_rx();
        }
        reply("FGRADIO DONE STATUS:OK\n");
    } else if (!strcmp(line, "fgradio selftest")) {
        reply(spectrum_fft_init() ? "FGRADIO DONE STATUS:OK\n" : "FGRADIO ERR selftest\n");
    } else if (!strncmp(line, "fgsdr config", 12)) {
        fb_config(line + 12);
    } else if (!strncmp(line, "fgsdr spectrum", 14)) {
        unsigned ms = 1000;
        if (line[14] == ' ') ms = (unsigned)strtoul(line + 15, NULL, 10);
        fb_spectrum(ms);
    } else if (!strncmp(line, "fgsdr power", 11)) {
        unsigned ms = 1000;
        if (line[11] == ' ') ms = (unsigned)strtoul(line + 12, NULL, 10);
        fb_power(ms);
    } else if (!strncmp(line, "fgsdr snapshot", 14)) {
        unsigned samples = 2048;
        if (line[14] == ' ') samples = (unsigned)strtoul(line + 15, NULL, 10);
        if (samples < FB_SNAPSHOT_MIN) samples = FB_SNAPSHOT_MIN;
        if (samples > FB_SNAPSHOT_MAX) samples = FB_SNAPSHOT_MAX;
        fb_snapshot(samples);
    } else {
        reply("FGSDR ERR unknown\n");
    }
    return true;
}
