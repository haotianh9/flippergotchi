/*
 * FlipperGotchi Radio OS — R4 Versioned immutable observation schema (obs_v1).
 * Bounded ring buffer storing Wi-Fi RX, SDR RX, and synthetic vector records.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_OBS_H_
#define FG_UNIFIED_OBS_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

#define OBS_RING_CAP 16U

typedef enum {
    OBS_SRC_WIFI_RX  = 1,
    OBS_SRC_SDR_RX   = 2,
    OBS_SRC_FAKE_VEC = 3,
    OBS_SRC_BLE_RX   = 4,
    OBS_SRC_LTE_RX   = 5,
    OBS_SRC_NR_RX    = 6,
} obs_source_kind_t;

typedef struct {
    uint32_t obs_id;        /* assigned immutably on obs_record() */
    uint32_t boot_id;
    uint32_t task_id;
    obs_source_kind_t source_kind;
    int64_t ts_us;
    uint32_t freq_mhz;
    uint32_t bw_khz;
    uint32_t sample_rate_hz;
    char gain_mode[8];      /* "auto", "manual", "na" */
    int32_t gain_code;
    float power_val;
    char power_unit[12];    /* "rssi_dbm", "code2", "code", "db_rel" */
    float snr_val;
    int32_t freq_err_hz;
    float clipping_pct;
    int64_t capture_us;
    int64_t requested_us;
    float coverage_pct;
    char calibration[16];   /* "uncalibrated" */
    bool valid;
    uint32_t crc32;
} obs_v1_t;

typedef struct {
    bool ok;
    uint32_t recorded;
    uint32_t wrapped_count;
    bool lookup_ok;
    bool immutable_crc_ok;
    bool coverage_ok;
} obs_selftest_t;

void obs_init(uint32_t boot_id);
const char *obs_source_name(obs_source_kind_t kind);

/* Record an immutable obs_v1 entry; assigns monotonic obs_id and returns it. */
esp_err_t obs_record(const obs_v1_t *in, uint32_t *obs_id_out);

/* Copy up to max_out most-recent observations (oldest-first) into out. */
size_t obs_list(obs_v1_t *out, size_t max_out);

/* Look up one observation by immutable obs_id. */
bool obs_get(uint32_t obs_id, obs_v1_t *out);

/* Format one observation as a single machine-parseable obs_v1 line. */
int obs_format_kv(const obs_v1_t *rec, char *buf, size_t cap);

/* Deterministic schema, ring-wrap, and immutability selftest. */
bool obs_selftest(obs_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_OBS_H_ */
