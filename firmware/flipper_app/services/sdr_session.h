#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Phase 2: Flipper-side client for the ESP-SDR Flipper bridge.
 *
 * Pure protocol formatting/parsing for the fgcap / fgradio / fgsdr surface
 * implemented by firmware/esp32_firmware/sdr_bridge/flipper_bridge.h. It keeps
 * no Furi dependencies so it can be unit-reasoned about and reused by the
 * action/UI layer. All DSP stays on the ESP32; the Flipper only sends compact
 * commands and decodes the returned spectrum/power/snapshot records. */

#define SDR_SESSION_MAX_BINS 512u

typedef struct {
    bool sdr;
    bool lte_rx;
    bool ble;
    uint32_t freq_mhz;
    uint32_t rate_msps;
    uint32_t fft_bins;
    uint32_t avg;
} SdrSessionCapability;

typedef struct {
    uint32_t seq;
    uint16_t bins;
    uint32_t rate_msps;
    uint32_t freq_mhz;
    uint8_t codes[SDR_SESSION_MAX_BINS];
} SdrSpectrumFrame;

typedef struct {
    uint32_t mean;
    uint32_t peak;
} SdrPowerReading;

/* Command formatting: writes a '\n'-terminated line, returns its length (0 on error). */
size_t sdr_session_cmd_cap(char* out, size_t cap);
size_t sdr_session_cmd_status(char* out, size_t cap);
size_t sdr_session_cmd_config(
    char* out,
    size_t cap,
    int freq_mhz,
    int rate_msps,
    int fft_bins,
    int avg,
    const char* gain);
size_t sdr_session_cmd_spectrum(char* out, size_t cap, uint32_t ms);
size_t sdr_session_cmd_power(char* out, size_t cap, uint32_t ms);
size_t sdr_session_cmd_snapshot(char* out, size_t cap, uint32_t samples);

/* Response parsing. */
bool sdr_session_parse_fgcap(const char* line, SdrSessionCapability* out);
bool sdr_session_parse_config(const char* line, SdrSessionCapability* out);
bool sdr_session_parse_spectrum(const char* line, SdrSpectrumFrame* out);
bool sdr_session_parse_power(const char* line, SdrPowerReading* out);

/* True for FGRADIO DONE / FGRADIO ERR / FGSDR ERR terminators. Sets *ok. */
bool sdr_session_is_done(const char* line, bool* ok);
