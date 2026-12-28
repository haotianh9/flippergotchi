/*
 * FlipperGotchi Radio OS — Receive-only FlipperGotchi UART compatibility adapter.
 *
 * Bridges fgcap / fgradio / fgsdr and passive Wi-Fi Marauder-compatible commands
 * onto the unified R2 radio_hal / wifi_rx / sdr_rx services without reboot.
 * Strictly receive-only: no Wi-Fi TX/deauth, no cellular TX.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_FLIPPER_COMPAT_H_
#define FG_UNIFIED_FLIPPER_COMPAT_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    bool detected;
    uint16_t pci;
    uint8_t sf;              /* LTE only: 0 or 5 */
    float best_papr_db;
    float best_corr;
    uint32_t bursts_tried;
    bool mib_ok;
    uint16_t sfn;
    uint16_t bw_or_scs;
} fc_cell_scan_result_t;

typedef struct {
    bool lte_pss_ok;
    bool lte_cell_ok;
    bool lte_mib_ok;
    bool nr_sync_ok;
    bool nr_mib_ok;
} fc_cell_selftest_result_t;

typedef struct {
    uint32_t steps;
    uint32_t duty_x10;
    uint32_t ov_x10;
    uint32_t misses;
    uint32_t util;
    uint32_t ramp;
    bool guard_ok;
} fc_sched_result_t;

#define FC_STRESS_RATE_MIN     100U
#define FC_STRESS_RATE_MAX     100000U
#define FC_STRESS_RATE_DEFAULT 5000U
#define FC_STRESS_LEN_MIN      16U
#define FC_STRESS_LEN_MAX      4096U
#define FC_STRESS_LEN_DEFAULT  1024U
#define FC_STRESS_MS_MIN       100U
#define FC_STRESS_MS_MAX       120000U
#define FC_STRESS_MS_DEFAULT   5000U

typedef struct {
    void (*write_bytes)(const void *data, size_t len, void *ctx);
    void (*write_str)(const char *s, void *ctx);
    bool (*poll_stop)(void *ctx); /* returns true if stopscan/fgradio stop arrived */
    bool (*cell_scan_fn)(bool is_nr, uint32_t freq_mhz, uint32_t bursts,
                         fc_cell_scan_result_t *out, void *ctx);
    bool (*cell_selftest_fn)(fc_cell_selftest_result_t *out, void *ctx);
    bool (*sched_run_fn)(const char *policy, uint32_t budget_ms, const char *profile,
                         fc_sched_result_t *out, void *ctx);
    bool (*stress_run_fn)(uint32_t rate_bps, uint32_t payload_len,
                          uint32_t duration_ms, void *ctx);
    void *ctx;
} flipper_compat_io_t;

void flipper_compat_init(const flipper_compat_io_t *io);

/* Returns true if the command line belonged to the Flipper compatibility surface. */
bool flipper_compat_handle_line(char *line);

/* Current logical radio mode name ("IDLE", "WIFI", or "SDR"). */
const char *flipper_compat_mode_name(void);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_FLIPPER_COMPAT_H_ */
