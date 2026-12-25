/*
 * FlipperGotchi Radio OS — R4 Versioned immutable observation ring buffer.
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "obs.h"

#include <inttypes.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "esp_rom_crc.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

static SemaphoreHandle_t s_obs_lock;
static StaticSemaphore_t s_obs_lock_buf;
static uint32_t s_boot_id;
static uint32_t s_next_obs_id = 1U;
static uint32_t s_count;
static uint32_t s_head;
static obs_v1_t s_ring[OBS_RING_CAP];

static void ensure_lock(void)
{
    if (s_obs_lock == NULL) {
        s_obs_lock = xSemaphoreCreateMutexStatic(&s_obs_lock_buf);
    }
}

void obs_init(uint32_t boot_id)
{
    ensure_lock();
    xSemaphoreTake(s_obs_lock, portMAX_DELAY);
    s_boot_id = boot_id;
    s_next_obs_id = 1U;
    s_count = 0U;
    s_head = 0U;
    memset(s_ring, 0, sizeof(s_ring));
    xSemaphoreGive(s_obs_lock);
}

const char *obs_source_name(obs_source_kind_t kind)
{
    switch (kind) {
    case OBS_SRC_WIFI_RX:  return "wifi_rx";
    case OBS_SRC_SDR_RX:   return "sdr_rx";
    case OBS_SRC_FAKE_VEC: return "fake_vec";
    case OBS_SRC_BLE_RX:   return "ble_rx";
    case OBS_SRC_LTE_RX:   return "lte_rx";
    case OBS_SRC_NR_RX:    return "nr_rx";
    default:               return "unknown";
    }
}

esp_err_t obs_record(const obs_v1_t *in, uint32_t *obs_id_out)
{
    if (in == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    ensure_lock();
    obs_v1_t rec = *in;
    if (rec.ts_us == 0) {
        rec.ts_us = esp_timer_get_time();
    }
    if (rec.gain_mode[0] == '\0') {
        snprintf(rec.gain_mode, sizeof(rec.gain_mode), "%s", "na");
    }
    if (rec.power_unit[0] == '\0') {
        snprintf(rec.power_unit, sizeof(rec.power_unit), "%s", "na");
    }
    if (rec.calibration[0] == '\0') {
        snprintf(rec.calibration, sizeof(rec.calibration), "%s", "uncalibrated");
    }
    if (rec.requested_us > 0 && rec.capture_us >= 0) {
        float pct = (100.0f * (float)rec.capture_us) / (float)rec.requested_us;
        rec.coverage_pct = (pct > 100.0f) ? 100.0f : pct;
    } else {
        rec.coverage_pct = 0.0f;
    }

    xSemaphoreTake(s_obs_lock, portMAX_DELAY);
    rec.obs_id = s_next_obs_id++;
    if (rec.boot_id == 0U) {
        rec.boot_id = s_boot_id;
    }
    s_ring[s_head] = rec;
    s_head = (s_head + 1U) % OBS_RING_CAP;
    if (s_count < OBS_RING_CAP) {
        s_count++;
    }
    xSemaphoreGive(s_obs_lock);

    if (obs_id_out != NULL) {
        *obs_id_out = rec.obs_id;
    }
    return ESP_OK;
}

size_t obs_list(obs_v1_t *out, size_t max_out)
{
    if (out == NULL || max_out == 0U) {
        return 0U;
    }
    ensure_lock();
    xSemaphoreTake(s_obs_lock, portMAX_DELAY);
    size_t n = (s_count < max_out) ? (size_t)s_count : max_out;
    uint32_t start = (s_count < OBS_RING_CAP) ? 0U : s_head;
    for (size_t i = 0U; i < n; i++) {
        uint32_t idx = (start + (uint32_t)(s_count - n + i)) % OBS_RING_CAP;
        out[i] = s_ring[idx];
    }
    xSemaphoreGive(s_obs_lock);
    return n;
}

bool obs_get(uint32_t obs_id, obs_v1_t *out)
{
    if (obs_id == 0U || out == NULL) {
        return false;
    }
    ensure_lock();
    bool found = false;
    xSemaphoreTake(s_obs_lock, portMAX_DELAY);
    for (uint32_t i = 0U; i < s_count; i++) {
        if (s_ring[i].obs_id == obs_id) {
            *out = s_ring[i];
            found = true;
            break;
        }
    }
    xSemaphoreGive(s_obs_lock);
    return found;
}

int obs_format_kv(const obs_v1_t *rec, char *buf, size_t cap)
{
    if (rec == NULL || buf == NULL || cap == 0U) {
        return 0;
    }
    return snprintf(buf, cap,
                    "obs_v1 obs_id=%" PRIu32 " boot_id=%08" PRIx32 " task_id=%" PRIu32
                    " source_kind=%s ts_us=%" PRId64 " freq_mhz=%" PRIu32
                    " bw_khz=%" PRIu32 " sample_rate_hz=%" PRIu32
                    " gain_mode=%s gain_code=%" PRId32
                    " power_val=%.2f power_unit=%s snr_val=%.2f freq_err_hz=%" PRId32
                    " clipping_pct=%.2f capture_us=%" PRId64 " requested_us=%" PRId64
                    " coverage_pct=%.2f calibration=%s valid=%d crc32=%08" PRIx32,
                    rec->obs_id, rec->boot_id, rec->task_id,
                    obs_source_name(rec->source_kind), rec->ts_us, rec->freq_mhz,
                    rec->bw_khz, rec->sample_rate_hz,
                    rec->gain_mode, rec->gain_code,
                    rec->power_val, rec->power_unit, rec->snr_val, rec->freq_err_hz,
                    rec->clipping_pct, rec->capture_us, rec->requested_us,
                    rec->coverage_pct, rec->calibration, rec->valid ? 1 : 0, rec->crc32);
}

bool obs_selftest(obs_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    ensure_lock();

    obs_v1_t saved_ring[OBS_RING_CAP];
    uint32_t saved_next = 0, saved_count = 0, saved_head = 0, saved_boot = 0;
    xSemaphoreTake(s_obs_lock, portMAX_DELAY);
    memcpy(saved_ring, s_ring, sizeof(s_ring));
    saved_next = s_next_obs_id;
    saved_count = s_count;
    saved_head = s_head;
    saved_boot = s_boot_id;
    s_next_obs_id = 1U;
    s_count = 0U;
    s_head = 0U;
    memset(s_ring, 0, sizeof(s_ring));
    xSemaphoreGive(s_obs_lock);

    const char *vec = "FG_OBS_VEC_1";
    uint32_t vec_crc = esp_rom_crc32_le(0U, (const uint8_t *)vec, strlen(vec));
    uint32_t last_id = 0U;
    for (uint32_t i = 0U; i < OBS_RING_CAP + 2U; i++) {
        obs_v1_t rec;
        memset(&rec, 0, sizeof(rec));
        rec.task_id = i + 1U;
        rec.source_kind = OBS_SRC_FAKE_VEC;
        rec.freq_mhz = 2437U;
        rec.bw_khz = 20000U;
        rec.sample_rate_hz = 16000000U;
        snprintf(rec.gain_mode, sizeof(rec.gain_mode), "%s", "na");
        rec.power_val = (float)(10 + i);
        snprintf(rec.power_unit, sizeof(rec.power_unit), "%s", "db_rel");
        rec.capture_us = 250;
        rec.requested_us = 500;
        rec.valid = true;
        rec.crc32 = vec_crc;
        (void)obs_record(&rec, &last_id);
    }

    obs_v1_t got;
    out->recorded = OBS_RING_CAP + 2U;
    out->wrapped_count = 2U;
    out->lookup_ok = obs_get(last_id, &got) && !obs_get(1U, &got);
    out->immutable_crc_ok = out->lookup_ok && (got.crc32 == vec_crc);
    out->coverage_ok = out->lookup_ok && (fabsf(got.coverage_pct - 50.0f) < 0.05f);
    out->ok = out->lookup_ok && out->immutable_crc_ok && out->coverage_ok;

    /* Restore live ring buffer state so selftest leaves no fake residue. */
    xSemaphoreTake(s_obs_lock, portMAX_DELAY);
    memcpy(s_ring, saved_ring, sizeof(s_ring));
    s_next_obs_id = saved_next;
    s_count = saved_count;
    s_head = saved_head;
    s_boot_id = saved_boot;
    xSemaphoreGive(s_obs_lock);
    return out->ok;
}
