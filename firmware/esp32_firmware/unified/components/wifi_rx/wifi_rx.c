/*
 * FlipperGotchi Radio OS — R2 public ESP-IDF Wi-Fi promiscuous RX adapter.
 * Strictly receive-only: counts frame categories and RSSI aggregates only;
 * never logs or stores SSIDs, MAC addresses, or frame payloads.
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "wifi_rx.h"

#include <string.h>
#include "esp_event.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "fg_tx_gate.h"
#include "fg_tx_power.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "soc/soc.h"

#define WIFI_BB_CSI_CTRL_REG       0x6001cd0cU
#define WIFI_BB_CSI_TEST_RAMP_MASK 0x00000c00U

typedef struct {
    uint32_t frames;
    uint32_t mgmt_frames;
    uint32_t data_frames;
    uint32_t ctrl_frames;
    uint32_t rx_err_frames;
    int32_t rssi_min;
    int32_t rssi_max;
    int64_t rssi_sum;
    uint32_t rssi_count;
} wifi_rx_accum_t;

static portMUX_TYPE s_stats_mux = portMUX_INITIALIZER_UNLOCKED;
static wifi_rx_accum_t s_accum;
static bool s_event_loop_ready;
static wifi_rx_pkt_cb_t s_user_cb;
static void *s_user_ctx;
static wifi_rx_csi_cb_t s_csi_cb;
static void *s_csi_ctx;
static bool s_csi_enabled;
static bool s_sess_active;

#if CONFIG_ESP_WIFI_CSI_ENABLED
static void IRAM_ATTR session_csi_cb(void *ctx, wifi_csi_info_t *data)
{
    (void)ctx;
    wifi_rx_csi_cb_t cb = s_csi_cb;
    if (cb != NULL && data != NULL) {
        cb(data, s_csi_ctx);
    }
}
#endif

esp_err_t wifi_rx_csi_start(uint8_t channel, wifi_rx_csi_cb_t cb, void *ctx,
                            uint32_t *lease_id_out)
{
#if !CONFIG_ESP_WIFI_CSI_ENABLED
    (void)channel;
    (void)cb;
    (void)ctx;
    (void)lease_id_out;
    return ESP_ERR_NOT_SUPPORTED;
#else
    esp_err_t err = wifi_rx_session_start(channel, NULL, NULL, lease_id_out);
    if (err != ESP_OK) {
        return err;
    }

    wifi_csi_config_t csi_cfg = {
        .lltf_en = true,
        .htltf_en = true,
        .stbc_htltf2_en = true,
        .ltf_merge_en = true,
        .channel_filter_en = true,
        .manu_scale = false,
        .shift = 0,
        .dump_ack_en = false,
    };
    s_csi_cb = cb;
    s_csi_ctx = ctx;
    err = esp_wifi_set_csi_config(&csi_cfg);
    if (err == ESP_OK) {
        /*
         * ESP-IDF 6.1.1 / ESP32-S3 workaround: register_chipv7_phy() writes
         * 0x17 to 0x6001cd0c once on first boot, clearing bits 10..11 (0xc00).
         * After esp_wifi_deinit() or sdr_rx_session_close() powers off the
         * baseband domain, 0x6001cd0c reverts to 0x00000c00. On subsequent
         * Wi-Fi sessions, phy_wakeup_init() skips register_chipv7_phy() and
         * phy_chan_dump_cfg() only writes bits 0..7, leaving 0x00000c07
         * (hardware CSI byte-ramp mode: 0,1,2,...,15; 4527/2611).
         */
        REG_CLR_BIT(WIFI_BB_CSI_CTRL_REG, WIFI_BB_CSI_TEST_RAMP_MASK);
        err = esp_wifi_set_csi_rx_cb(session_csi_cb, NULL);
    }
    if (err == ESP_OK) {
        err = esp_wifi_set_csi(true);
    }
    if (err != ESP_OK) {
        s_csi_cb = NULL;
        s_csi_ctx = NULL;
        (void)wifi_rx_session_stop(false, "csi_start_fail", NULL);
        return err;
    }
    s_csi_enabled = true;
    return ESP_OK;
#endif
}

esp_err_t wifi_rx_csi_stop(bool ok, const char *reason, radio_guard_status_t *guard_out)
{
#if !CONFIG_ESP_WIFI_CSI_ENABLED
    (void)ok;
    (void)reason;
    (void)guard_out;
    return ESP_ERR_NOT_SUPPORTED;
#else
    if (s_csi_enabled) {
        wifi_csi_config_t zero_cfg = {0};
        (void)esp_wifi_set_csi(false);
        (void)esp_wifi_set_csi_config(&zero_cfg);
        (void)esp_wifi_set_csi_rx_cb(NULL, NULL);
        s_csi_enabled = false;
    }
    s_csi_cb = NULL;
    s_csi_ctx = NULL;
    return wifi_rx_session_stop(ok, reason ? reason : "csi_stop", guard_out);
#endif
}

static void IRAM_ATTR session_rx_cb(void *buf, wifi_promiscuous_pkt_type_t type)
{
    wifi_rx_pkt_cb_t cb = s_user_cb;
    if (cb != NULL && buf != NULL) {
        cb(buf, (int)type, s_user_ctx);
    }
}

esp_err_t wifi_rx_session_start(uint8_t channel, wifi_rx_pkt_cb_t cb, void *ctx,
                                uint32_t *lease_id_out)
{
    if (channel < 1U || channel > 14U) {
        return ESP_ERR_INVALID_ARG;
    }
    if (s_sess_active) {
        return ESP_ERR_INVALID_STATE;
    }
    esp_err_t err = wifi_rx_init();
    if (err != ESP_OK) {
        return err;
    }
    uint32_t lease_id = 0;
    err = radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lease_id, "WIFI_SESS");
    if (err != ESP_OK) {
        return err;
    }

    bool wifi_inited = false;
    bool wifi_started = false;
    bool promisc_on = false;
    s_user_cb = cb;
    s_user_ctx = ctx;

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) goto fail;
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) goto fail;
    err = esp_wifi_set_mode(WIFI_MODE_NULL);
    if (err != ESP_OK) goto fail;
    err = esp_wifi_start();
    if (err != ESP_OK) goto fail;
    wifi_started = true;
    err = esp_wifi_set_ps(WIFI_PS_NONE);
    if (err != ESP_OK) goto fail;

    wifi_promiscuous_filter_t filter = {
        .filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT |
                       WIFI_PROMIS_FILTER_MASK_DATA |
                       WIFI_PROMIS_FILTER_MASK_CTRL,
    };
    err = esp_wifi_set_promiscuous_filter(&filter);
    if (err != ESP_OK) goto fail;
    err = esp_wifi_set_promiscuous_rx_cb(session_rx_cb);
    if (err != ESP_OK) goto fail;
    err = esp_wifi_set_promiscuous(true);
    if (err != ESP_OK) goto fail;
    promisc_on = true;
    err = esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
    if (err != ESP_OK) goto fail;

    s_sess_active = true;
    if (lease_id_out != NULL) {
        *lease_id_out = lease_id;
    }
    return ESP_OK;

fail:
    if (promisc_on) (void)esp_wifi_set_promiscuous(false);
    if (wifi_inited) (void)esp_wifi_set_promiscuous_rx_cb(NULL);
    s_user_cb = NULL;
    s_user_ctx = NULL;
    if (wifi_started) (void)esp_wifi_stop();
    if (wifi_inited) (void)esp_wifi_deinit();
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, false, "wifi_sess_start_fail");
    return err;
}

esp_err_t wifi_rx_session_set_channel(uint8_t channel)
{
    if (!s_sess_active || channel < 1U || channel > 14U) {
        return ESP_ERR_INVALID_ARG;
    }
    return esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
}

esp_err_t wifi_rx_session_stop(bool ok, const char *reason, radio_guard_status_t *guard_out)
{
    if (!s_sess_active) {
        return ESP_ERR_INVALID_STATE;
    }
    (void)esp_wifi_set_promiscuous(false);
    (void)esp_wifi_set_promiscuous_rx_cb(NULL);
    s_user_cb = NULL;
    s_user_ctx = NULL;
    esp_err_t e1 = esp_wifi_stop();
    esp_err_t e2 = esp_wifi_deinit();
    s_sess_active = false;
    radio_guard_status_t g = radio_hal_check_guard(true);
    if (guard_out != NULL) {
        *guard_out = g;
    }
    bool clean = ok && (e1 == ESP_OK) && (e2 == ESP_OK);
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, clean, reason ? reason : "wifi_sess_stop");
    return (e1 != ESP_OK) ? e1 : e2;
}

static void reset_accum(void)
{
    portENTER_CRITICAL(&s_stats_mux);
    memset(&s_accum, 0, sizeof(s_accum));
    s_accum.rssi_min = 127;
    s_accum.rssi_max = -128;
    portEXIT_CRITICAL(&s_stats_mux);
}

static void IRAM_ATTR promisc_rx_cb(void *buf, wifi_promiscuous_pkt_type_t type)
{
    if (buf == NULL) {
        return;
    }
    const wifi_promiscuous_pkt_t *pkt = (const wifi_promiscuous_pkt_t *)buf;
    const int32_t rssi = pkt->rx_ctrl.rssi;
    const bool rx_err = (pkt->rx_ctrl.rx_state != 0U);

    portENTER_CRITICAL(&s_stats_mux);
    s_accum.frames++;
    if (type == WIFI_PKT_MGMT) {
        s_accum.mgmt_frames++;
    } else if (type == WIFI_PKT_DATA) {
        s_accum.data_frames++;
    } else if (type == WIFI_PKT_CTRL) {
        s_accum.ctrl_frames++;
    }
    if (rx_err) {
        s_accum.rx_err_frames++;
    }
    if (rssi < s_accum.rssi_min) {
        s_accum.rssi_min = rssi;
    }
    if (rssi > s_accum.rssi_max) {
        s_accum.rssi_max = rssi;
    }
    s_accum.rssi_sum += rssi;
    s_accum.rssi_count++;
    portEXIT_CRITICAL(&s_stats_mux);
}

esp_err_t wifi_rx_init(void)
{
    if (s_event_loop_ready) {
        return ESP_OK;
    }
    esp_err_t err = esp_event_loop_create_default();
    if (err == ESP_OK || err == ESP_ERR_INVALID_STATE) {
        s_event_loop_ready = true;
        return ESP_OK;
    }
    return err;
}

esp_err_t wifi_rx_run(uint8_t channel, uint32_t duration_ms, wifi_rx_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->channel = channel;
    out->duration_ms = duration_ms;
    out->step = "validate";

    if (channel < 1U || channel > 14U || duration_ms < 100U || duration_ms > 30000U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }

    esp_err_t err = wifi_rx_init();
    if (err != ESP_OK) {
        out->step = "event_loop";
        out->err = err;
        return err;
    }

    uint32_t lease_id = 0;
    err = radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lease_id, "UWIFI");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    bool wifi_inited = false;
    bool wifi_started = false;
    bool promisc_on = false;
    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";

    reset_accum();
    int64_t t_acq_start = esp_timer_get_time();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "esp_wifi_init";
        goto cleanup;
    }
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "set_storage";
        goto cleanup;
    }

    err = esp_wifi_set_mode(WIFI_MODE_NULL);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "set_mode_null";
        goto cleanup;
    }

    err = esp_wifi_start();
    if (err != ESP_OK) {
        first_err = err;
        first_step = "esp_wifi_start";
        goto cleanup;
    }
    wifi_started = true;

    err = esp_wifi_set_ps(WIFI_PS_NONE);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "set_ps_none";
        goto cleanup;
    }

    wifi_promiscuous_filter_t filter = {
        .filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT |
                       WIFI_PROMIS_FILTER_MASK_DATA |
                       WIFI_PROMIS_FILTER_MASK_CTRL,
    };
    err = esp_wifi_set_promiscuous_filter(&filter);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "set_promisc_filter";
        goto cleanup;
    }

    err = esp_wifi_set_promiscuous_rx_cb(promisc_rx_cb);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "set_promisc_cb";
        goto cleanup;
    }

    err = esp_wifi_set_promiscuous(true);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "set_promisc_on";
        goto cleanup;
    }
    promisc_on = true;

    err = esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "set_channel";
        goto cleanup;
    }

    int64_t t_cap_start = esp_timer_get_time();
    out->acquire_us = t_cap_start - t_acq_start;

    uint32_t remaining = duration_ms;
    while (remaining > 0U) {
        uint32_t step = (remaining > 20U) ? 20U : remaining;
        vTaskDelay(pdMS_TO_TICKS(step));
        remaining -= step;
    }

    out->capture_us = esp_timer_get_time() - t_cap_start;

cleanup:;
    int64_t t_rel_start = esp_timer_get_time();
    if (promisc_on) {
        esp_err_t ce = esp_wifi_set_promiscuous(false);
        if (ce != ESP_OK && first_err == ESP_OK) {
            first_err = ce;
            first_step = "set_promisc_off";
        }
    }
    if (wifi_inited) {
        (void)esp_wifi_set_promiscuous_rx_cb(NULL);
    }
    if (wifi_started) {
        esp_err_t ce = esp_wifi_stop();
        if (ce != ESP_OK && first_err == ESP_OK) {
            first_err = ce;
            first_step = "esp_wifi_stop";
        }
    }
    if (wifi_inited) {
        esp_err_t ce = esp_wifi_deinit();
        if (ce != ESP_OK && first_err == ESP_OK) {
            first_err = ce;
            first_step = "esp_wifi_deinit";
        }
    }
    out->release_us = esp_timer_get_time() - t_rel_start;

    portENTER_CRITICAL(&s_stats_mux);
    wifi_rx_accum_t snap = s_accum;
    portEXIT_CRITICAL(&s_stats_mux);

    out->frames = snap.frames;
    out->mgmt_frames = snap.mgmt_frames;
    out->data_frames = snap.data_frames;
    out->ctrl_frames = snap.ctrl_frames;
    out->rx_err_frames = snap.rx_err_frames;
    if (snap.rssi_count > 0U) {
        out->rssi_min = snap.rssi_min;
        out->rssi_max = snap.rssi_max;
        out->rssi_sum = snap.rssi_sum;
        out->rssi_count = snap.rssi_count;
    } else {
        out->rssi_min = 0;
        out->rssi_max = 0;
        out->rssi_sum = 0;
        out->rssi_count = 0;
    }

    out->guard = radio_hal_check_guard(true);
    out->err = first_err;
    out->step = first_step;
    out->ok = (first_err == ESP_OK);

    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, out->ok, first_step);
    return first_err;
}

#if defined(CONFIG_FG_LAB_TX_ENABLE) && CONFIG_FG_LAB_TX_ENABLE

#include "esp_now.h"

typedef struct {
    SemaphoreHandle_t sem;
    volatile bool connected;
    volatile bool failed;
} wifi_lab_join_ctx_t;

static void lab_join_event_cb(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)data;
    wifi_lab_join_ctx_t *jc = (wifi_lab_join_ctx_t *)arg;
    if (jc == NULL || base != WIFI_EVENT) {
        return;
    }
    if (id == WIFI_EVENT_STA_CONNECTED) {
        jc->connected = true;
        xSemaphoreGive(jc->sem);
    } else if (id == WIFI_EVENT_STA_DISCONNECTED) {
        jc->failed = true;
        xSemaphoreGive(jc->sem);
    }
}

esp_err_t wifi_lab_active_scan(uint8_t channel, wifi_lab_ap_t *results,
                               uint32_t max_results, uint32_t *out_count,
                               wifi_lab_scan_result_t *out)
{
    if (out_count != NULL) {
        *out_count = 0U;
    }
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->channel = channel;
    out->step = "tx_gate";

    if (channel > 14U) {
        out->step = "validate";
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_SCAN)) {
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    esp_err_t err = wifi_rx_init();
    if (err != ESP_OK) {
        out->step = "event_loop";
        out->err = err;
        return err;
    }

    uint32_t lease_id = 0U;
    err = radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lease_id, "UWIFI_ACTIVE");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    bool wifi_inited = false;
    bool wifi_started = false;
    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";
    int64_t t0 = esp_timer_get_time();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_init"; goto cleanup; }
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) { first_err = err; first_step = "set_storage"; goto cleanup; }
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_sta"; goto cleanup; }
    err = esp_wifi_start();
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_start"; goto cleanup; }
    wifi_started = true;

    err = fg_tx_power_apply_wifi(&out->tx_pwr_qdbm);
    if (err != ESP_OK) { first_err = err; first_step = "tx_power"; goto cleanup; }

    if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_SCAN)) {
        first_err = ESP_ERR_INVALID_STATE;
        first_step = "tx_gate";
        goto cleanup;
    }

    wifi_scan_config_t scfg = {0};
    scfg.channel = channel;
    scfg.scan_type = WIFI_SCAN_TYPE_ACTIVE;
    scfg.show_hidden = true;
    scfg.scan_time.active.min = 50U;
    scfg.scan_time.active.max = 120U;

    err = esp_wifi_scan_start(&scfg, true);
    if (err != ESP_OK) { first_err = err; first_step = "scan_start"; goto cleanup; }

    uint16_t ap_num = 0U;
    err = esp_wifi_scan_get_ap_num(&ap_num);
    if (err != ESP_OK) { first_err = err; first_step = "get_ap_num"; goto cleanup; }
    out->ap_count = ap_num;

    if (ap_num > 0U && results != NULL && max_results > 0U) {
        uint16_t want = (ap_num < max_results) ? ap_num : (uint16_t)max_results;
        wifi_ap_record_t *recs = (wifi_ap_record_t *)calloc(want, sizeof(wifi_ap_record_t));
        if (recs != NULL) {
            if (esp_wifi_scan_get_ap_records(&want, recs) == ESP_OK) {
                for (uint16_t i = 0U; i < want; i++) {
                    memset(&results[i], 0, sizeof(results[i]));
                    memcpy(results[i].ssid, recs[i].ssid, 32U);
                    results[i].ssid[32] = '\0';
                    memcpy(results[i].bssid, recs[i].bssid, 6U);
                    results[i].channel = recs[i].primary;
                    results[i].rssi = recs[i].rssi;
                    results[i].authmode = (uint8_t)recs[i].authmode;
                }
                if (out_count != NULL) {
                    *out_count = want;
                }
            }
            free(recs);
        }
    }

cleanup:
    if (wifi_started) {
        (void)esp_wifi_scan_stop();
        (void)esp_wifi_stop();
    }
    if (wifi_inited) {
        (void)esp_wifi_deinit();
    }
    out->elapsed_us = esp_timer_get_time() - t0;
    out->guard = radio_hal_check_guard(true);
    out->err = first_err;
    out->step = first_step;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0) {
        fg_tx_gate_disarm("fault");
    }
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, out->ok, first_step);
    return first_err;
}

esp_err_t wifi_lab_sta_join(const char *ssid, const char *pass,
                            uint32_t timeout_ms, wifi_lab_join_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->step = "validate";

    if (ssid == NULL || ssid[0] == '\0' || strlen(ssid) > 32U ||
        (pass != NULL && strlen(pass) > 64U) ||
        timeout_ms < 1000U || timeout_ms > 30000U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_STA)) {
        out->step = "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    esp_err_t err = wifi_rx_init();
    if (err != ESP_OK) {
        out->step = "event_loop";
        out->err = err;
        return err;
    }

    uint32_t lease_id = 0U;
    err = radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lease_id, "UWIFI_JOIN");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    bool wifi_inited = false;
    bool wifi_started = false;
    bool handler_reg = false;
    esp_event_handler_instance_t inst = NULL;
    wifi_lab_join_ctx_t jc = {0};
    StaticSemaphore_t sem_buf;
    jc.sem = xSemaphoreCreateBinaryStatic(&sem_buf);

    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";
    int64_t t0 = esp_timer_get_time();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_init"; goto cleanup; }
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) { first_err = err; first_step = "set_storage"; goto cleanup; }
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_sta"; goto cleanup; }

    wifi_config_t wcfg = {0};
    memcpy(wcfg.sta.ssid, ssid, strlen(ssid));
    if (pass != NULL && pass[0] != '\0') {
        memcpy(wcfg.sta.password, pass, strlen(pass));
    }
    err = esp_wifi_set_config(WIFI_IF_STA, &wcfg);
    memset(&wcfg, 0, sizeof(wcfg)); /* scrub passphrase copy immediately */
    if (err != ESP_OK) { first_err = err; first_step = "set_config"; goto cleanup; }

    err = esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                              lab_join_event_cb, &jc, &inst);
    if (err != ESP_OK) { first_err = err; first_step = "event_reg"; goto cleanup; }
    handler_reg = true;

    err = esp_wifi_start();
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_start"; goto cleanup; }
    wifi_started = true;

    err = fg_tx_power_apply_wifi(&out->tx_pwr_qdbm);
    if (err != ESP_OK) { first_err = err; first_step = "tx_power"; goto cleanup; }

    if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_STA)) {
        first_err = ESP_ERR_INVALID_STATE;
        first_step = "tx_gate";
        goto cleanup;
    }

    err = esp_wifi_connect();
    if (err != ESP_OK) { first_err = err; first_step = "connect"; goto cleanup; }

    if (xSemaphoreTake(jc.sem, pdMS_TO_TICKS(timeout_ms)) == pdTRUE && jc.connected) {
        wifi_ap_record_t ap = {0};
        if (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
            out->channel = ap.primary;
            out->rssi = ap.rssi;
        }
        out->connected = true;
    } else if (jc.failed) {
        first_err = ESP_FAIL;
        first_step = "disconnected";
    } else {
        first_err = ESP_ERR_TIMEOUT;
        first_step = "timeout";
    }

cleanup:
    if (wifi_started) {
        (void)esp_wifi_disconnect();
        (void)esp_wifi_stop();
    }
    if (handler_reg) {
        (void)esp_event_handler_instance_unregister(WIFI_EVENT, ESP_EVENT_ANY_ID, inst);
    }
    if (wifi_inited) {
        (void)esp_wifi_deinit();
    }
    out->elapsed_us = esp_timer_get_time() - t0;
    out->guard = radio_hal_check_guard(true);
    out->err = first_err;
    out->step = first_step;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0 && strcmp(first_step, "timeout") != 0) {
        fg_tx_gate_disarm("fault");
    }
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, out->ok, first_step);
    return first_err;
}

static volatile uint32_t s_ap_sta_joined = 0U;

static void lab_ap_event_cb(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    (void)data;
    if (base == WIFI_EVENT && id == WIFI_EVENT_AP_STACONNECTED) {
        s_ap_sta_joined++;
    }
}

esp_err_t wifi_lab_softap_run(const char *ssid, const char *pass,
                              uint8_t channel, uint32_t duration_ms,
                              wifi_lab_ap_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->channel = channel;
    out->duration_ms = duration_ms;
    out->step = "validate";

    size_t ssid_len = (ssid != NULL) ? strlen(ssid) : 0U;
    size_t pass_len = (pass != NULL) ? strlen(pass) : 0U;
    if (ssid_len == 0U || ssid_len > 32U || pass_len < 8U || pass_len > 32U ||
        channel < 1U || channel > 13U || duration_ms < 1000U || duration_ms > 30000U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_AP)) {
        out->step = "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    esp_err_t err = wifi_rx_init();
    if (err != ESP_OK) {
        out->step = "event_loop";
        out->err = err;
        return err;
    }

    uint32_t lease_id = 0U;
    err = radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lease_id, "UWIFI_AP");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    bool wifi_inited = false;
    bool wifi_started = false;
    bool handler_reg = false;
    esp_event_handler_instance_t inst = NULL;
    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";
    int64_t t0 = esp_timer_get_time();
    s_ap_sta_joined = 0U;

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_init"; goto cleanup; }
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) { first_err = err; first_step = "set_storage"; goto cleanup; }
    err = esp_wifi_set_mode(WIFI_MODE_AP);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_ap"; goto cleanup; }

    wifi_config_t wcfg = {0};
    memcpy(wcfg.ap.ssid, ssid, ssid_len);
    wcfg.ap.ssid_len = (uint8_t)ssid_len;
    memcpy(wcfg.ap.password, pass, pass_len);
    wcfg.ap.channel = channel;
    wcfg.ap.max_connection = 2U;
    wcfg.ap.authmode = WIFI_AUTH_WPA2_PSK;
    wcfg.ap.beacon_interval = 100U;
    wcfg.ap.pmf_cfg.capable = true;
    wcfg.ap.pmf_cfg.required = false;
    err = esp_wifi_set_config(WIFI_IF_AP, &wcfg);
    memset(&wcfg, 0, sizeof(wcfg)); /* scrub passphrase copy immediately */
    if (err != ESP_OK) { first_err = err; first_step = "set_config"; goto cleanup; }

    err = esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                              lab_ap_event_cb, NULL, &inst);
    if (err != ESP_OK) { first_err = err; first_step = "event_reg"; goto cleanup; }
    handler_reg = true;

    err = esp_wifi_start();
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_start"; goto cleanup; }
    wifi_started = true;

    err = fg_tx_power_apply_wifi(&out->tx_pwr_qdbm);
    if (err != ESP_OK) { first_err = err; first_step = "tx_power"; goto cleanup; }

    if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_AP)) {
        first_err = ESP_ERR_INVALID_STATE;
        first_step = "tx_gate";
        goto cleanup;
    }

    uint32_t rem = duration_ms;
    while (rem > 0U) {
        uint32_t step = (rem > 50U) ? 50U : rem;
        vTaskDelay(pdMS_TO_TICKS(step));
        rem -= step;
    }

cleanup:
    if (wifi_started) {
        (void)esp_wifi_stop();
    }
    if (handler_reg) {
        (void)esp_event_handler_instance_unregister(WIFI_EVENT, ESP_EVENT_ANY_ID, inst);
    }
    if (wifi_inited) {
        (void)esp_wifi_deinit();
    }
    out->sta_joined = s_ap_sta_joined;
    out->elapsed_us = esp_timer_get_time() - t0;
    out->guard = radio_hal_check_guard(true);
    out->err = first_err;
    out->step = first_step;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0) {
        fg_tx_gate_disarm("fault");
    }
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, out->ok, first_step);
    return first_err;
}

esp_err_t wifi_lab_espnow_ping(uint8_t channel, uint32_t count, const char *msg,
                               wifi_lab_espnow_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->channel = channel;
    out->requested = count;
    out->step = "validate";

    const char *payload = (msg != NULL && msg[0] != '\0') ? msg : "FG-ESPNOW-PING";
    size_t msg_len = strlen(payload);
    if (channel < 1U || channel > 13U || count < 1U || count > 10U || msg_len > 32U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (!fg_tx_gate_check(FG_TX_SCOPE_ESPNOW)) {
        out->step = "tx_gate";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    esp_err_t err = wifi_rx_init();
    if (err != ESP_OK) {
        out->step = "event_loop";
        out->err = err;
        return err;
    }

    uint32_t lease_id = 0U;
    err = radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lease_id, "UESPNOW");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    bool wifi_inited = false;
    bool wifi_started = false;
    bool espnow_inited = false;
    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";
    int64_t t0 = esp_timer_get_time();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_init"; goto cleanup; }
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) { first_err = err; first_step = "set_storage"; goto cleanup; }
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_sta"; goto cleanup; }
    err = esp_wifi_start();
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_start"; goto cleanup; }
    wifi_started = true;

    err = fg_tx_power_apply_wifi(&out->tx_pwr_qdbm);
    if (err != ESP_OK) { first_err = err; first_step = "tx_power"; goto cleanup; }

    err = esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
    if (err != ESP_OK) { first_err = err; first_step = "set_channel"; goto cleanup; }

    err = esp_now_init();
    if (err != ESP_OK) { first_err = err; first_step = "espnow_init"; goto cleanup; }
    espnow_inited = true;

    static const uint8_t k_bcast[6] = { 0xff, 0xff, 0xff, 0xff, 0xff, 0xff };
    esp_now_peer_info_t peer = {0};
    memcpy(peer.peer_addr, k_bcast, 6U);
    peer.channel = channel;
    peer.ifidx = WIFI_IF_STA;
    peer.encrypt = false;
    err = esp_now_add_peer(&peer);
    if (err != ESP_OK) { first_err = err; first_step = "add_peer"; goto cleanup; }

    for (uint32_t i = 0U; i < count; i++) {
        if (!fg_tx_gate_check(FG_TX_SCOPE_ESPNOW)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = "tx_gate";
            break;
        }
        err = esp_now_send(k_bcast, (const uint8_t *)payload, msg_len);
        if (err != ESP_OK) {
            first_err = err;
            first_step = "espnow_send";
            break;
        }
        out->sent++;
        if (i + 1U < count) {
            vTaskDelay(pdMS_TO_TICKS(20));
        }
    }

cleanup:
    if (espnow_inited) {
        (void)esp_now_deinit();
    }
    if (wifi_started) {
        (void)esp_wifi_stop();
    }
    if (wifi_inited) {
        (void)esp_wifi_deinit();
    }
    out->elapsed_us = esp_timer_get_time() - t0;
    out->guard = radio_hal_check_guard(true);
    out->err = first_err;
    out->step = first_step;
    out->ok = (first_err == ESP_OK) && (out->sent == count);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0) {
        fg_tx_gate_disarm("fault");
    }
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, out->ok, first_step);
    return first_err;
}

bool wifi_lab_tx_selftest(wifi_lab_tx_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));
    out->tx_built = true;

    fg_tx_gate_snapshot_t snap;
    fg_tx_gate_save(&snap);
    fg_tx_gate_disarm("selftest");

    wifi_lab_ap_result_t ap;
    out->ap_disarmed_rejected =
        (wifi_lab_softap_run("FG-ST-AP", "LabTest1234", 13U, 2000U, &ap) == ESP_ERR_INVALID_STATE) &&
        (strcmp(ap.step, "tx_gate") == 0);

    wifi_lab_espnow_result_t en;
    out->espnow_disarmed_rejected =
        (wifi_lab_espnow_ping(13U, 1U, "st", &en) == ESP_ERR_INVALID_STATE) &&
        (strcmp(en.step, "tx_gate") == 0);

    out->bad_pass_rejected =
        (wifi_lab_softap_run("FG-ST-AP", "short", 13U, 2000U, &ap) == ESP_ERR_INVALID_ARG);
    out->bad_ch_rejected =
        (wifi_lab_softap_run("FG-ST-AP", "LabTest1234", 14U, 2000U, &ap) == ESP_ERR_INVALID_ARG);
    out->bad_count_rejected =
        (wifi_lab_espnow_ping(13U, 11U, "st", &en) == ESP_ERR_INVALID_ARG);

    fg_tx_gate_restore(&snap);
    out->ok = out->ap_disarmed_rejected && out->espnow_disarmed_rejected &&
              out->bad_pass_rejected && out->bad_ch_rejected && out->bad_count_rejected;
    return out->ok;
}

#else /* !CONFIG_FG_LAB_TX_ENABLE */

esp_err_t wifi_lab_active_scan(uint8_t channel, wifi_lab_ap_t *results,
                               uint32_t max_results, uint32_t *out_count,
                               wifi_lab_scan_result_t *out)
{
    (void)results; (void)max_results;
    if (out_count != NULL) *out_count = 0U;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->channel = channel;
        out->step = "tx_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t wifi_lab_sta_join(const char *ssid, const char *pass,
                            uint32_t timeout_ms, wifi_lab_join_result_t *out)
{
    (void)ssid; (void)pass; (void)timeout_ms;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->step = "tx_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t wifi_lab_softap_run(const char *ssid, const char *pass,
                              uint8_t channel, uint32_t duration_ms,
                              wifi_lab_ap_result_t *out)
{
    (void)ssid; (void)pass; (void)channel; (void)duration_ms;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->step = "tx_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t wifi_lab_espnow_ping(uint8_t channel, uint32_t count, const char *msg,
                               wifi_lab_espnow_result_t *out)
{
    (void)channel; (void)count; (void)msg;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->step = "tx_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

bool wifi_lab_tx_selftest(wifi_lab_tx_selftest_t *out)
{
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
    }
    return false;
}

#endif /* CONFIG_FG_LAB_TX_ENABLE */
