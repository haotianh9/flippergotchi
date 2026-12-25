/*
 * FlipperGotchi Radio OS — Clean-room RX-only cellular PHY/service C ABI.
 *
 * Defines the narrow, caller-owned-scratch interface planned for R6 (LTE RX)
 * and R7 (NR RX / Rust nrwave staticlib FFI: no_std, panic=abort, zero
 * duplicate HAL/bootloader). Strictly receive-only: no transmit entry points.
 *
 * No GPL/AGPL upstream source code is copied or referenced here.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_PHY_ABI_H_
#define FG_PHY_ABI_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define FG_PHY_ABI_VERSION 1U

typedef enum {
    FG_PHY_OK             = 0,
    FG_PHY_ERR_ARG        = -1,
    FG_PHY_ERR_NOMEM      = -2,
    FG_PHY_ERR_BUSY       = -3,
    FG_PHY_ERR_TIMEOUT    = -4,
    FG_PHY_ERR_NO_SYNC    = -5,
    FG_PHY_ERR_UNSUPPORTED = -6,
} fg_phy_status_t;

typedef struct {
    uint32_t center_freq_khz;
    uint32_t sample_rate_hz;
    uint32_t bw_khz;
    uint32_t dwell_ms;
    int32_t gain_code;       /* -1 = hardware AGC, 0..82 = manual index */
    uint32_t max_cells;
} fg_cell_scan_cfg_t;

typedef struct {
    uint32_t rat;            /* 1 = LTE, 2 = NR */
    uint32_t center_freq_khz;
    uint16_t pci;
    int16_t rsrp_x10_db;     /* relative/uncalibrated unless calibration != 0 */
    int16_t snr_x10_db;
    int32_t cfo_hz;
    uint16_t bw_mhz;
    uint8_t calibration;     /* 0 = uncalibrated */
    uint8_t valid;
    uint32_t crc32;
} fg_cell_obs_t;

/* Host-provided callbacks (backed by radio_hal / sdr_rx; never owned by PHY). */
typedef struct {
    void *ctx;
    fg_phy_status_t (*acquire_rf)(void *ctx, uint32_t freq_khz, uint32_t rate_hz, int32_t gain_code);
    fg_phy_status_t (*capture_iq)(void *ctx, uint32_t *out_words, size_t max_words, size_t *got_words);
    void (*release_rf)(void *ctx);
    int64_t (*now_us)(void *ctx);
} fg_phy_host_ops_t;

/* Caller-owned scratch buffer (avoids hidden heap/static allocation in PHY). */
typedef struct {
    uint8_t *ptr;
    size_t len_bytes;
    size_t align_bytes;
} fg_phy_scratch_t;

/* Narrow receive-only entry points (implemented in future R6/R7 services). */
fg_phy_status_t fg_lte_rx_scan(const fg_phy_host_ops_t *host,
                               const fg_cell_scan_cfg_t *cfg,
                               fg_phy_scratch_t *scratch,
                               fg_cell_obs_t *out_cells,
                               size_t *out_count);

fg_phy_status_t fg_nr_rx_scan(const fg_phy_host_ops_t *host,
                              const fg_cell_scan_cfg_t *cfg,
                              fg_phy_scratch_t *scratch,
                              fg_cell_obs_t *out_cells,
                              size_t *out_count);

#ifdef __cplusplus
}
#endif

#endif /* FG_PHY_ABI_H_ */
