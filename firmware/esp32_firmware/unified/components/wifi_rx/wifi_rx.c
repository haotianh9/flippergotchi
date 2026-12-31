/*
 * FlipperGotchi Radio OS — R2 public ESP-IDF Wi-Fi promiscuous RX adapter +
 * RC1-1 low-power standard Wi-Fi lab TX (Active Scan, Owned STA Exchange,
 * WPA2-PSK SoftAP Exchange, Authenticated ESP-NOW Peer Exchange).
 *
 * Strictly receive-only in passive paths; TX paths are compiled ONLY under
 * CONFIG_FG_LAB_TX_ENABLE, apply & readback-verify Wi-Fi max TX power BEFORE
 * any RF emission (including initial SoftAP beacons), and poll
 * fg_tx_gate_poll_active() continuously throughout their lifetime.
 * Never logs or stores passphrases, keys, or peer MAC addresses.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "wifi_rx.h"

#include <errno.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_attr.h"
#include "esp_event.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "fg_fault_diag.h"
#include "fg_tx_gate.h"
#include "fg_tx_power.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "soc/soc.h"

#define WIFI_BB_CSI_CTRL_REG       0x6001cd0cU
#define WIFI_BB_CSI_TEST_RAMP_MASK 0x00000c00U

#define FG_WDEV_FUNCS_TABLE_BYTES       0x310U
#define FG_WDEV_PROCESS_RX_SUC_OFFSET   0x1f4U
#define FG_WDEV_RX_CTRL_PRE_CSI_BYTES   44U
#define FG_WDEV_RX_CTRL_TOTAL_BYTES     48U

typedef struct fg_wdev_rx_desc {
    volatile uint32_t word0; /* bits 0..11: size, bits 12..23: length, bit 30: eof, bit 31: owner */
    uint8_t *buf;
    struct fg_wdev_rx_desc *next;
} fg_wdev_rx_desc_t;

typedef void (*fg_wdev_rx_suc_fn_t)(void *rx_desc_end, uint16_t cnt);

extern void **pp_wdev_funcs;
extern uint32_t wDevCtrl[];
extern int __real_wdev_funcs_init(uint32_t a, uint32_t b);
extern void wDev_ProcessRxSucData(void *rx_desc_end, uint16_t cnt);
extern void wDev_DiscardFrame(void *rx_desc_end, uint16_t cnt);

static portMUX_TYPE s_rx_guard_mux = portMUX_INITIALIZER_UNLOCKED;
static fg_wdev_rx_suc_fn_t s_real_process_rx_suc_data;
static wifi_rx_desc_guard_stats_t s_rx_guard_stats;

static void fg_guarded_process_rx_suc_data(void *rx_desc_end, uint16_t cnt)
{
    s_rx_guard_stats.rx_total++;
    fg_wdev_rx_desc_t *first = (fg_wdev_rx_desc_t *)(uintptr_t)wDevCtrl[0];
    if (first != NULL && rx_desc_end != NULL && cnt > 0U) {
        uint32_t first_w0 = first->word0;
        uint32_t first_size = first_w0 & 0xFFFU;
        uint32_t first_len = (first_w0 >> 12) & 0xFFFU;
        const uint8_t *buf = first->buf;

        uint32_t csi_len = 0U;
        uint32_t rx_w0 = 0U;
        uint32_t rx_w1 = 0U;
        uint32_t rx_w7 = 0U;
        if (buf != NULL) {
            rx_w0 = *(const uint32_t *)(buf + 0U);
            rx_w1 = *(const uint32_t *)(buf + 4U);
            rx_w7 = *(const uint32_t *)(buf + 28U);
            /* Matches ESP32-S3 ROM wdev_csi_len_align() (0x40040f14). */
            if ((rx_w7 & 0x0003FF00U) != 0U) {
                csi_len = ((((rx_w7 >> 8) & 0x3FFU) + 3U) & ~3U);
            }
        }

        /*
         * ESP-IDF v6.1.1 libpp.a (wDev_IndicateFrame, wDev_SnifferRxData,
         * wDev_IndicateCtrlFrame) computes unsigned memcpy length
         *   (first_desc->length - 44) - csi_len
         * without validating first_desc->length >= 44 + csi_len.
         * A truncated/malformed hardware RX descriptor underflows that
         * subtraction to 0xFFFFFFxx and wipes DRAM heap through the wifi TCB.
         * Guard both lower bound (48 + csi_len when CSI present so rx_state at
         * offset 47+csi_len is DMA-written, 44 otherwise) and upper bound
         * against descriptor buffer size on first and end descriptors.
         */
        uint32_t min_needed = (csi_len > 0U)
                                  ? (FG_WDEV_RX_CTRL_TOTAL_BYTES + csi_len)
                                  : FG_WDEV_RX_CTRL_PRE_CSI_BYTES;
        bool bad = (buf == NULL) ||
                   (first_len < min_needed) ||
                   (first_size > 0U && first_len > first_size) ||
                   (first_size > 0U && (FG_WDEV_RX_CTRL_PRE_CSI_BYTES + csi_len) > first_size);
        uint32_t end_w0 = ((const fg_wdev_rx_desc_t *)rx_desc_end)->word0;
        if (!bad && rx_desc_end != first) {
            uint32_t end_size = end_w0 & 0xFFFU;
            uint32_t end_len = (end_w0 >> 12) & 0xFFFU;
            if (end_size > 0U && end_len > end_size) {
                bad = true;
            }
        }
        if (bad) {
            portENTER_CRITICAL(&s_rx_guard_mux);
            s_rx_guard_stats.rx_desc_drops++;
            s_rx_guard_stats.last_first_w0 = first_w0;
            s_rx_guard_stats.last_end_w0 = end_w0;
            s_rx_guard_stats.last_rx_w0 = rx_w0;
            s_rx_guard_stats.last_rx_w1 = rx_w1;
            s_rx_guard_stats.last_rx_w7 = rx_w7;
            s_rx_guard_stats.last_cnt = cnt;
            s_rx_guard_stats.last_csi_len = (uint16_t)csi_len;
            s_rx_guard_stats.last_promisc = ((const uint8_t *)wDevCtrl)[48];
            portEXIT_CRITICAL(&s_rx_guard_mux);
            wDev_DiscardFrame(rx_desc_end, cnt);
            return;
        }
        if (csi_len > 0U) {
            s_rx_guard_stats.rx_csi_ok++;
        }
    }
    if (s_real_process_rx_suc_data != NULL) {
        s_real_process_rx_suc_data(rx_desc_end, cnt);
    }
}

int __wrap_wdev_funcs_init(uint32_t a, uint32_t b)
{
    int rc = __real_wdev_funcs_init(a, b);
    if (rc == 0 && pp_wdev_funcs != NULL) {
        const size_t n_slots = FG_WDEV_FUNCS_TABLE_BYTES / sizeof(void *);
        size_t slot = FG_WDEV_PROCESS_RX_SUC_OFFSET / sizeof(void *);
        void *target = (void *)&wDev_ProcessRxSucData;
        if (pp_wdev_funcs[slot] != target) {
            slot = n_slots;
            for (size_t i = 0U; i < n_slots; i++) {
                if (pp_wdev_funcs[i] == target) {
                    slot = i;
                    break;
                }
            }
        }
        if (slot < n_slots) {
            s_real_process_rx_suc_data = (fg_wdev_rx_suc_fn_t)pp_wdev_funcs[slot];
            pp_wdev_funcs[slot] = (void *)&fg_guarded_process_rx_suc_data;
            portENTER_CRITICAL(&s_rx_guard_mux);
            s_rx_guard_stats.hook_installs++;
            portEXIT_CRITICAL(&s_rx_guard_mux);
        }
    }
    return rc;
}

void wifi_rx_get_desc_guard_stats(wifi_rx_desc_guard_stats_t *out)
{
    if (out == NULL) {
        return;
    }
    portENTER_CRITICAL(&s_rx_guard_mux);
    *out = s_rx_guard_stats;
    portEXIT_CRITICAL(&s_rx_guard_mux);
}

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
static portMUX_TYPE s_csi_mux = portMUX_INITIALIZER_UNLOCKED;
static portMUX_TYPE s_rx_cb_mux = portMUX_INITIALIZER_UNLOCKED;
static wifi_rx_accum_t s_accum;
static bool s_event_loop_ready;
static wifi_rx_pkt_cb_t s_user_cb;
static void *s_user_ctx;
static volatile bool s_rx_cb_armed;
static volatile uint32_t s_rx_cb_inflight;
static wifi_rx_csi_cb_t s_csi_cb;
static void *s_csi_ctx;
static volatile bool s_csi_cb_armed;
static volatile uint32_t s_csi_cb_inflight;
static bool s_csi_enabled;
static bool s_sess_active;
static uint32_t s_sess_lease_id;

static esp_err_t wifi_rx_session_start_svc(uint8_t channel, wifi_rx_pkt_cb_t cb, void *ctx,
                                           uint32_t *lease_id_out, fg_svc_id_t svc,
                                           fg_stage_id_t init_stage, fg_stage_id_t start_stage,
                                           fg_stage_id_t run_stage);
static esp_err_t wifi_rx_session_stop_svc(bool ok, const char *reason,
                                          radio_guard_status_t *guard_out,
                                          fg_svc_id_t svc, fg_stage_id_t stop_stage,
                                          bool clear_csi_cb);

#if CONFIG_ESP_WIFI_CSI_ENABLED
static void IRAM_ATTR session_csi_cb(void *ctx, wifi_csi_info_t *data)
{
    (void)ctx;
    if (data == NULL) {
        return;
    }
    wifi_rx_csi_cb_t cb = NULL;
    void *uctx = NULL;
    portENTER_CRITICAL_ISR(&s_csi_mux);
    if (s_csi_cb_armed && s_csi_cb != NULL) {
        cb = s_csi_cb;
        uctx = s_csi_ctx;
        s_csi_cb_inflight++;
    }
    portEXIT_CRITICAL_ISR(&s_csi_mux);
    if (cb == NULL) {
        return;
    }
    cb(data, uctx);
    portENTER_CRITICAL_ISR(&s_csi_mux);
    if (s_csi_cb_inflight > 0U) {
        s_csi_cb_inflight--;
    }
    portEXIT_CRITICAL_ISR(&s_csi_mux);
}

static bool wifi_rx_csi_disarm_and_drain(void)
{
    portENTER_CRITICAL(&s_csi_mux);
    s_csi_cb_armed = false;
    portEXIT_CRITICAL(&s_csi_mux);

    int64_t deadline = esp_timer_get_time() + 50000LL; /* 50 ms bounded drain */
    uint32_t inflight = 0U;
    for (;;) {
        fg_wdt_feed();
        portENTER_CRITICAL(&s_csi_mux);
        inflight = s_csi_cb_inflight;
        if (inflight == 0U) {
            s_csi_cb = NULL;
            s_csi_ctx = NULL;
        }
        portEXIT_CRITICAL(&s_csi_mux);
        if (inflight == 0U || esp_timer_get_time() >= deadline) {
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(1));
    }
    return (inflight == 0U);
}
#endif

static bool wifi_rx_user_cb_disarm_and_drain(void)
{
    portENTER_CRITICAL(&s_rx_cb_mux);
    s_rx_cb_armed = false;
    portEXIT_CRITICAL(&s_rx_cb_mux);

    int64_t deadline = esp_timer_get_time() + 50000LL; /* 50 ms bounded drain */
    uint32_t inflight = 0U;
    for (;;) {
        fg_wdt_feed();
        portENTER_CRITICAL(&s_rx_cb_mux);
        inflight = s_rx_cb_inflight;
        if (inflight == 0U) {
            s_user_cb = NULL;
            s_user_ctx = NULL;
        }
        portEXIT_CRITICAL(&s_rx_cb_mux);
        if (inflight == 0U || esp_timer_get_time() >= deadline) {
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(1));
    }
    return (inflight == 0U);
}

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
    uint32_t lease_id = 0U;
    esp_err_t err = wifi_rx_session_start_svc(channel, NULL, NULL, &lease_id,
                                              FG_SVC_WIFI_CSI,
                                              FG_STAGE_CSI_OPEN,
                                              FG_STAGE_CSI_START,
                                              FG_STAGE_CSI_START);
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
    portENTER_CRITICAL(&s_csi_mux);
    s_csi_cb = cb;
    s_csi_ctx = ctx;
    s_csi_cb_inflight = 0U;
    s_csi_cb_armed = (cb != NULL);
    portEXIT_CRITICAL(&s_csi_mux);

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
        portENTER_CRITICAL(&s_csi_mux);
        REG_CLR_BIT(WIFI_BB_CSI_CTRL_REG, WIFI_BB_CSI_TEST_RAMP_MASK);
        portEXIT_CRITICAL(&s_csi_mux);
        err = esp_wifi_set_csi_rx_cb(session_csi_cb, NULL);
    }
    if (err == ESP_OK) {
        err = esp_wifi_set_csi(true);
    }
    if (err != ESP_OK) {
        (void)wifi_rx_csi_disarm_and_drain();
        (void)wifi_rx_session_stop_svc(false, "csi_start_fail", NULL,
                                       FG_SVC_WIFI_CSI, FG_STAGE_CSI_CLOSE, true);
        return err;
    }
    s_csi_enabled = true;
    fg_fault_set_stage(FG_SVC_WIFI_CSI, FG_STAGE_CSI_DWELL, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
    if (lease_id_out != NULL) {
        *lease_id_out = lease_id;
    }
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
    uint32_t lease_id = s_sess_lease_id;
    fg_fault_set_stage(FG_SVC_WIFI_CSI, FG_STAGE_CSI_STOP, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());

    /* Disarm callback gate and drain any in-flight CSI invocation BEFORE
     * touching Wi-Fi driver CSI registers or letting caller read/reuse state. */
    bool drained = wifi_rx_csi_disarm_and_drain();
    esp_err_t csi_err = ESP_OK;
    if (s_csi_enabled) {
        wifi_csi_config_t zero_cfg = {0};
        csi_err = esp_wifi_set_csi(false);
        (void)esp_wifi_set_csi_config(&zero_cfg);
        s_csi_enabled = false;
        if (csi_err != ESP_OK) {
            fg_fault_mark_rf_uncertain(FG_SVC_WIFI_CSI, FG_STAGE_CSI_STOP, lease_id,
                                       "csi_disable_fail", false);
        }
    }
    if (!drained) {
        fg_fault_mark_rf_uncertain(FG_SVC_WIFI_CSI, FG_STAGE_CSI_STOP, lease_id,
                                   "csi_cb_drain_timeout", false);
        if (csi_err == ESP_OK) {
            csi_err = ESP_ERR_TIMEOUT;
        }
    }
    /* Keep IRAM no-op session_csi_cb registered until esp_wifi_stop() completes
     * inside wifi_rx_session_stop_svc() so libpp wdev_csi_rx_process() cannot
     * observe g_wdev_csi_rx == NULL after passing its entry check. */
    esp_err_t serr = wifi_rx_session_stop_svc(ok && (csi_err == ESP_OK),
                                              reason ? reason : "csi_stop", guard_out,
                                              FG_SVC_WIFI_CSI, FG_STAGE_CSI_CLOSE, true);
    return (csi_err != ESP_OK) ? csi_err : serr;
#endif
}

static void IRAM_ATTR session_rx_cb(void *buf, wifi_promiscuous_pkt_type_t type)
{
    if (buf == NULL) {
        return;
    }
    wifi_rx_pkt_cb_t cb = NULL;
    void *uctx = NULL;
    portENTER_CRITICAL_ISR(&s_rx_cb_mux);
    if (s_rx_cb_armed && s_user_cb != NULL) {
        cb = s_user_cb;
        uctx = s_user_ctx;
        s_rx_cb_inflight++;
    }
    portEXIT_CRITICAL_ISR(&s_rx_cb_mux);
    if (cb == NULL) {
        return;
    }
    cb(buf, (int)type, uctx);
    portENTER_CRITICAL_ISR(&s_rx_cb_mux);
    if (s_rx_cb_inflight > 0U) {
        s_rx_cb_inflight--;
    }
    portEXIT_CRITICAL_ISR(&s_rx_cb_mux);
}

static esp_err_t wifi_rx_session_start_svc(uint8_t channel, wifi_rx_pkt_cb_t cb, void *ctx,
                                           uint32_t *lease_id_out, fg_svc_id_t svc,
                                           fg_stage_id_t init_stage, fg_stage_id_t start_stage,
                                           fg_stage_id_t run_stage)
{
    if (channel < 1U || channel > 14U) {
        return ESP_ERR_INVALID_ARG;
    }
    if (s_sess_active || fg_fault_is_rf_uncertain()) {
        return ESP_ERR_INVALID_STATE;
    }
    esp_err_t err = wifi_rx_init();
    if (err != ESP_OK) {
        return err;
    }
    uint32_t lease_id = 0;
    err = radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lease_id,
                            (svc == FG_SVC_WIFI_CSI) ? "WIFI_CSI" : "WIFI_SESS");
    if (err != ESP_OK) {
        return err;
    }

    bool wifi_inited = false;
    bool wifi_started = false;
    bool promisc_on = false;
    portENTER_CRITICAL(&s_rx_cb_mux);
    s_user_cb = cb;
    s_user_ctx = ctx;
    s_rx_cb_inflight = 0U;
    s_rx_cb_armed = (cb != NULL);
    portEXIT_CRITICAL(&s_rx_cb_mux);

    fg_fault_set_stage(svc, init_stage, lease_id, (uint8_t)RADIO_OWNER_WIFI_RX, false);
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) goto fail;
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) goto fail;
    err = esp_wifi_set_mode(WIFI_MODE_NULL);
    if (err != ESP_OK) goto fail;
    fg_fault_set_stage(svc, start_stage, lease_id, (uint8_t)RADIO_OWNER_WIFI_RX, false);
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
    s_sess_lease_id = lease_id;
    fg_fault_set_stage(svc, run_stage, lease_id, (uint8_t)RADIO_OWNER_WIFI_RX, false);
    if (lease_id_out != NULL) {
        *lease_id_out = lease_id;
    }
    return ESP_OK;

fail:;
    esp_err_t td_err = ESP_OK;
    (void)wifi_rx_user_cb_disarm_and_drain();
    if (promisc_on) {
        esp_err_t pe = esp_wifi_set_promiscuous(false);
        if (pe != ESP_OK && td_err == ESP_OK) td_err = pe;
    }
    if (wifi_started) {
        fg_fault_set_stage(svc,
                           (svc == FG_SVC_WIFI_CSI) ? FG_STAGE_CSI_CLOSE : FG_STAGE_WIFI_STOP,
                           lease_id, (uint8_t)RADIO_OWNER_WIFI_RX, false);
        esp_err_t se = esp_wifi_stop();
        if (se != ESP_OK && td_err == ESP_OK) td_err = se;
    }
    if (wifi_inited) {
        (void)esp_wifi_set_promiscuous_rx_cb(NULL);
        fg_fault_set_stage(svc, FG_STAGE_WIFI_DEINIT, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, false);
        esp_err_t de = esp_wifi_deinit();
        if (de != ESP_OK && td_err == ESP_OK) td_err = de;
        vTaskDelay(pdMS_TO_TICKS(2));
    }
    if (td_err != ESP_OK) {
        fg_fault_mark_rf_uncertain(svc, FG_STAGE_WIFI_DEINIT, lease_id,
                                   "wifi_sess_start_cleanup", false);
    }
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, false, "wifi_sess_start_fail");
    fg_fault_set_idle();
    return err;
}

esp_err_t wifi_rx_session_start(uint8_t channel, wifi_rx_pkt_cb_t cb, void *ctx,
                                uint32_t *lease_id_out)
{
    return wifi_rx_session_start_svc(channel, cb, ctx, lease_id_out,
                                     FG_SVC_WIFI_RX,
                                     FG_STAGE_WIFI_INIT,
                                     FG_STAGE_WIFI_START,
                                     FG_STAGE_WIFI_RUN);
}

esp_err_t wifi_rx_session_set_channel(uint8_t channel)
{
    if (!s_sess_active || channel < 1U || channel > 14U) {
        return ESP_ERR_INVALID_ARG;
    }
    return esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
}

static esp_err_t wifi_rx_session_stop_svc(bool ok, const char *reason,
                                          radio_guard_status_t *guard_out,
                                          fg_svc_id_t svc, fg_stage_id_t stop_stage,
                                          bool clear_csi_cb)
{
    if (!s_sess_active) {
        return ESP_ERR_INVALID_STATE;
    }
    uint32_t lease_id = s_sess_lease_id;
    fg_fault_set_stage(svc, stop_stage, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, false);
    (void)wifi_rx_user_cb_disarm_and_drain();
    esp_err_t e0 = esp_wifi_set_promiscuous(false);
    esp_err_t e1 = esp_wifi_stop();
    /* Clear driver callback pointers only AFTER esp_wifi_stop() halts RX dispatch. */
    (void)esp_wifi_set_promiscuous_rx_cb(NULL);
#if CONFIG_ESP_WIFI_CSI_ENABLED
    if (clear_csi_cb) {
        (void)esp_wifi_set_csi_rx_cb(NULL, NULL);
    }
#else
    (void)clear_csi_cb;
#endif
    fg_fault_set_stage(svc, FG_STAGE_WIFI_DEINIT, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, false);
    esp_err_t e2 = esp_wifi_deinit();
    vTaskDelay(pdMS_TO_TICKS(2));
    s_sess_active = false;
    s_sess_lease_id = 0U;
    if (e0 != ESP_OK || e1 != ESP_OK || e2 != ESP_OK) {
        fg_fault_mark_rf_uncertain(svc,
                                   (e0 != ESP_OK || e1 != ESP_OK) ? stop_stage : FG_STAGE_WIFI_DEINIT,
                                   lease_id, "wifi_sess_stop_fail", false);
    }
    radio_guard_status_t g = radio_hal_check_guard(true);
    if (guard_out != NULL) {
        *guard_out = g;
    }
    bool clean = ok && (e0 == ESP_OK) && (e1 == ESP_OK) && (e2 == ESP_OK);
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, clean, reason ? reason : "wifi_sess_stop");
    fg_fault_set_idle();
    if (e0 != ESP_OK) return e0;
    return (e1 != ESP_OK) ? e1 : e2;
}

esp_err_t wifi_rx_session_stop(bool ok, const char *reason, radio_guard_status_t *guard_out)
{
    return wifi_rx_session_stop_svc(ok, reason, guard_out,
                                    FG_SVC_WIFI_RX, FG_STAGE_WIFI_STOP, false);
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

    portENTER_CRITICAL_ISR(&s_stats_mux);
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
    portEXIT_CRITICAL_ISR(&s_stats_mux);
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
    if (fg_fault_is_rf_uncertain()) {
        out->step = "rf_uncertain";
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

    fg_fault_set_stage(FG_SVC_WIFI_RX, FG_STAGE_WIFI_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, false);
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

    fg_fault_set_stage(FG_SVC_WIFI_RX, FG_STAGE_WIFI_START, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, false);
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
    fg_fault_set_stage(FG_SVC_WIFI_RX, FG_STAGE_WIFI_RUN, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, false);

    uint32_t remaining = duration_ms;
    while (remaining > 0U) {
        fg_wdt_feed();
        uint32_t step = (remaining > 20U) ? 20U : remaining;
        vTaskDelay(pdMS_TO_TICKS(step));
        remaining -= step;
    }

    out->capture_us = esp_timer_get_time() - t_cap_start;

cleanup:;
    int64_t t_rel_start = esp_timer_get_time();
    bool td_fault = false;
    fg_stage_id_t td_stage = FG_STAGE_WIFI_STOP;
    if (promisc_on) {
        esp_err_t ce = esp_wifi_set_promiscuous(false);
        if (ce != ESP_OK) {
            td_fault = true;
            if (first_err == ESP_OK) {
                first_err = ce;
                first_step = "set_promisc_off";
            }
        }
    }
    if (wifi_started) {
        fg_fault_set_stage(FG_SVC_WIFI_RX, FG_STAGE_WIFI_STOP, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, false);
        esp_err_t ce = esp_wifi_stop();
        if (ce != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_STOP;
            if (first_err == ESP_OK) {
                first_err = ce;
                first_step = "esp_wifi_stop";
            }
        }
    }
    if (wifi_inited) {
        (void)esp_wifi_set_promiscuous_rx_cb(NULL);
        fg_fault_set_stage(FG_SVC_WIFI_RX, FG_STAGE_WIFI_DEINIT, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, false);
        esp_err_t ce = esp_wifi_deinit();
        if (ce != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_DEINIT;
            if (first_err == ESP_OK) {
                first_err = ce;
                first_step = "esp_wifi_deinit";
            }
        }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
    if (td_fault) {
        fg_fault_mark_rf_uncertain(FG_SVC_WIFI_RX, td_stage, lease_id,
                                   "wifi_rx_teardown_fail", false);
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
    fg_fault_set_idle();
    return first_err;
}

#if defined(CONFIG_FG_LAB_TX_ENABLE) && CONFIG_FG_LAB_TX_ENABLE

#include "esp_netif.h"
#include "esp_now.h"
#include "esp_rom_crc.h"
#include "esp_wifi_default.h"
#include "lwip/inet.h"
#include "lwip/sockets.h"
#include "sha/sha_core.h"
#include <errno.h>
#include <fcntl.h>
#include <sys/select.h>

#define WIFI_LAB_POLL_MS       25U
#define WIFI_LAB_ECHO_MAX_BUF  256U
#define WIFI_LAB_AP_MAX_PKTS   200U
#define WIFI_LAB_AP_MAX_BYTES  32768U

/* Compiler-barrier secret scrubbing (cannot be dead-store eliminated under -Os). */
static void fg_secure_zero(void *ptr, size_t len)
{
    volatile uint8_t *p = (volatile uint8_t *)ptr;
    while (len-- > 0U) {
        *p++ = 0U;
    }
}

static bool s_netif_ready = false;

static esp_err_t ensure_netif_init(void)
{
    if (s_netif_ready) {
        return ESP_OK;
    }
    esp_err_t err = esp_netif_init();
    if (err == ESP_OK || err == ESP_ERR_INVALID_STATE) {
        s_netif_ready = true;
        return ESP_OK;
    }
    return err;
}

/* ---------- Shared FGECHO / FGACK text integrity envelope ---------- */

static size_t process_fgecho_message(const char *in, size_t in_len,
                                     uint32_t rx_pkt_num,
                                     char *out, size_t out_cap,
                                     bool *crc_err_out)
{
    if (crc_err_out != NULL) *crc_err_out = false;
    if (in == NULL || in_len == 0U || out == NULL || out_cap == 0U) {
        return 0U;
    }

    char tmp[WIFI_LAB_ECHO_MAX_BUF];
    size_t n = (in_len < sizeof(tmp) - 1U) ? in_len : (sizeof(tmp) - 1U);
    memcpy(tmp, in, n);
    tmp[n] = '\0';
    while (n > 0U && (tmp[n - 1U] == '\r' || tmp[n - 1U] == '\n')) {
        tmp[--n] = '\0';
    }

    if (n >= 7U && strncmp(tmp, "FGECHO ", 7U) == 0) {
        const char *p_seq = strstr(tmp, "seq=");
        const char *p_crc = strstr(tmp, "crc=");
        const char *p_data = strstr(tmp, "data=");
        uint32_t seq = 0U;
        bool valid = false;
        uint32_t calc = 0U;
        const char *payload = "";
        if (p_seq != NULL && p_crc != NULL && p_data != NULL) {
            char *e1 = NULL;
            char *e2 = NULL;
            unsigned long s = strtoul(p_seq + 4, &e1, 10);
            unsigned long c = strtoul(p_crc + 4, &e2, 16);
            if (e1 != p_seq + 4 && e2 != p_crc + 4) {
                seq = (uint32_t)s;
                payload = p_data + 5;
                calc = esp_rom_crc32_le(0U, (const uint8_t *)payload, (uint32_t)strlen(payload));
                valid = (calc == (uint32_t)c);
            }
        }
        int wn = 0;
        if (valid) {
            wn = snprintf(out, out_cap,
                          "FGACK seq=%" PRIu32 " crc=%08" PRIx32 " rx=%" PRIu32 " data=%s\n",
                          seq, calc, rx_pkt_num, payload);
        } else {
            if (crc_err_out != NULL) *crc_err_out = true;
            wn = snprintf(out, out_cap, "FGNACK seq=%" PRIu32 " err=crc\n", seq);
        }
        if (wn <= 0) return 0U;
        return ((size_t)wn < out_cap) ? (size_t)wn : (out_cap - 1U);
    }

    /* Raw echo fallback. */
    size_t copy = (in_len < out_cap) ? in_len : out_cap;
    memcpy(out, in, copy);
    return copy;
}

static bool verify_fgack_response(const char *buf, size_t len,
                                  uint32_t expect_seq, const char *expect_data,
                                  uint32_t expect_crc)
{
    if (buf == NULL || len < 6U || expect_data == NULL) {
        return false;
    }
    char tmp[WIFI_LAB_ECHO_MAX_BUF];
    size_t n = (len < sizeof(tmp) - 1U) ? len : (sizeof(tmp) - 1U);
    memcpy(tmp, buf, n);
    tmp[n] = '\0';
    while (n > 0U && (tmp[n - 1U] == '\r' || tmp[n - 1U] == '\n')) {
        tmp[--n] = '\0';
    }
    if (strncmp(tmp, "FGACK ", 6U) != 0) {
        /* Also accept exact raw echo of the FGECHO line if peer is a simple raw echo server. */
        char expect_raw[128];
        int rn = snprintf(expect_raw, sizeof(expect_raw),
                          "FGECHO seq=%" PRIu32 " crc=%08" PRIx32 " data=%s",
                          expect_seq, expect_crc, expect_data);
        return (rn > 0) && (strcmp(tmp, expect_raw) == 0);
    }
    const char *p_seq = strstr(tmp, "seq=");
    const char *p_crc = strstr(tmp, "crc=");
    const char *p_data = strstr(tmp, "data=");
    if (p_seq == NULL || p_crc == NULL || p_data == NULL) {
        return false;
    }
    unsigned long seq = strtoul(p_seq + 4, NULL, 10);
    unsigned long crc = strtoul(p_crc + 4, NULL, 16);
    const char *payload = p_data + 5;
    uint32_t calc = esp_rom_crc32_le(0U, (const uint8_t *)payload, (uint32_t)strlen(payload));
    return (seq == expect_seq) && ((uint32_t)crc == expect_crc) &&
           (calc == expect_crc) && (strcmp(payload, expect_data) == 0);
}

/* ---------- Active Wi-Fi Scan (non-blocking gated) ---------- */

typedef struct {
    SemaphoreHandle_t done_sem;
    volatile bool scan_done;
} wifi_lab_scan_ctx_t;

static void lab_scan_event_cb(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)data;
    wifi_lab_scan_ctx_t *sc = (wifi_lab_scan_ctx_t *)arg;
    if (sc != NULL && base == WIFI_EVENT && id == WIFI_EVENT_SCAN_DONE) {
        sc->scan_done = true;
        xSemaphoreGive(sc->done_sem);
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
    out->stop_reason = "tx_gate";

    if (channel > 14U) {
        out->step = "validate";
        out->stop_reason = "fault";
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (fg_fault_is_rf_uncertain()) {
        out->step = "rf_uncertain";
        out->stop_reason = "rf_uncertain";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }
    fg_tx_gate_clear_cancel();
    if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_SCAN)) {
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    esp_err_t err = wifi_rx_init();
    if (err != ESP_OK) {
        out->step = "event_loop";
        out->stop_reason = "fault";
        out->err = err;
        return err;
    }

    uint32_t lease_id = 0U;
    err = radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lease_id, "UWIFI_ACTIVE");
    if (err != ESP_OK) {
        out->step = "hal_acquire";
        out->stop_reason = "fault";
        out->err = err;
        return err;
    }
    out->lease_id = lease_id;

    bool wifi_inited = false;
    bool wifi_started = false;
    bool scan_started = false;
    bool handler_reg = false;
    esp_event_handler_instance_t inst = NULL;
    wifi_lab_scan_ctx_t sctx = {0};
    StaticSemaphore_t sem_buf;
    sctx.done_sem = xSemaphoreCreateBinaryStatic(&sem_buf);

    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";
    const char *stop_reason = "completed";
    int64_t t0 = esp_timer_get_time();

    fg_fault_set_stage(FG_SVC_WIFI_ACTIVE, FG_STAGE_WIFI_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_init"; stop_reason = "fault"; goto cleanup; }
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) { first_err = err; first_step = "set_storage"; stop_reason = "fault"; goto cleanup; }
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_sta"; stop_reason = "fault"; goto cleanup; }

    err = esp_event_handler_instance_register(WIFI_EVENT, WIFI_EVENT_SCAN_DONE,
                                              lab_scan_event_cb, &sctx, &inst);
    if (err != ESP_OK) { first_err = err; first_step = "event_reg"; stop_reason = "fault"; goto cleanup; }
    handler_reg = true;

    fg_fault_set_stage(FG_SVC_WIFI_ACTIVE, FG_STAGE_WIFI_START, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    err = esp_wifi_start();
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_start"; stop_reason = "fault"; goto cleanup; }
    wifi_started = true;

    /* Apply & readback-verify Wi-Fi max TX power BEFORE active probe transmission. */
    err = fg_tx_power_apply_wifi(&out->tx_pwr_qdbm);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "tx_power";
        stop_reason = "tx_power_fault";
        goto cleanup;
    }

    const char *gate_reason = NULL;
    if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_SCAN, &gate_reason)) {
        first_err = ESP_ERR_INVALID_STATE;
        first_step = gate_reason ? gate_reason : "tx_gate";
        stop_reason = first_step;
        goto cleanup;
    }

    wifi_scan_config_t scfg = {0};
    scfg.channel = channel;
    scfg.scan_type = WIFI_SCAN_TYPE_ACTIVE;
    scfg.show_hidden = true;
    scfg.scan_time.active.min = 50U;
    scfg.scan_time.active.max = 120U;

    fg_fault_set_stage(FG_SVC_WIFI_ACTIVE, FG_STAGE_WIFI_RUN, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    err = esp_wifi_scan_start(&scfg, false);
    if (err != ESP_OK) { first_err = err; first_step = "scan_start"; stop_reason = "fault"; goto cleanup; }
    scan_started = true;

    /* Poll continuously for completion, lease expiry, disarm, or cancel. */
    int64_t scan_deadline = esp_timer_get_time() + 10000000LL;
    while (!sctx.scan_done) {
        fg_wdt_feed();
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_SCAN, &gate_reason)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = gate_reason ? gate_reason : "disarmed";
            stop_reason = first_step;
            goto cleanup;
        }
        if (xSemaphoreTake(sctx.done_sem, pdMS_TO_TICKS(WIFI_LAB_POLL_MS)) == pdTRUE) {
            break;
        }
        if (esp_timer_get_time() >= scan_deadline) {
            first_err = ESP_ERR_TIMEOUT;
            first_step = "scan_timeout";
            stop_reason = "timeout";
            goto cleanup;
        }
    }

    uint16_t ap_num = 0U;
    err = esp_wifi_scan_get_ap_num(&ap_num);
    if (err != ESP_OK) { first_err = err; first_step = "get_ap_num"; stop_reason = "fault"; goto cleanup; }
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

cleanup:;
    bool td_fault = false;
    fg_stage_id_t td_stage = FG_STAGE_WIFI_STOP;
    if (wifi_started) {
        fg_fault_set_stage(FG_SVC_WIFI_ACTIVE, FG_STAGE_WIFI_STOP, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
        if (scan_started && !sctx.scan_done) {
            esp_err_t sce = esp_wifi_scan_stop();
            if (sce != ESP_OK) {
                td_fault = true;
                if (first_err == ESP_OK) { first_err = sce; first_step = "scan_stop"; stop_reason = "fault"; }
            }
        }
        esp_err_t se = esp_wifi_stop();
        if (se != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_STOP;
            if (first_err == ESP_OK) { first_err = se; first_step = "esp_wifi_stop"; stop_reason = "fault"; }
        }
    }
    if (handler_reg) {
        (void)esp_event_handler_instance_unregister(WIFI_EVENT, WIFI_EVENT_SCAN_DONE, inst);
    }
    if (wifi_inited) {
        fg_fault_set_stage(FG_SVC_WIFI_ACTIVE, FG_STAGE_WIFI_DEINIT, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
        esp_err_t de = esp_wifi_deinit();
        if (de != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_DEINIT;
            if (first_err == ESP_OK) { first_err = de; first_step = "esp_wifi_deinit"; stop_reason = "fault"; }
        }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
    if (td_fault) {
        fg_fault_mark_rf_uncertain(FG_SVC_WIFI_ACTIVE, td_stage, lease_id,
                                   "wifi_active_teardown_fail", false);
    }
    out->elapsed_us = esp_timer_get_time() - t0;
    out->guard = radio_hal_check_guard(true);
    out->err = first_err;
    out->step = first_step;
    out->stop_reason = stop_reason;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0 &&
        strcmp(first_step, "expired") != 0 && strcmp(first_step, "cancelled") != 0 &&
        strcmp(first_step, "disarmed") != 0 && strcmp(first_step, "rf_uncertain") != 0) {
        fg_tx_gate_disarm(strcmp(stop_reason, "tx_power_fault") == 0 ? "tx_power_fault" : "fault");
    }
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, out->ok, first_step);
    fg_fault_set_idle();
    return first_err;
}

/* ---------- Owned STA Link + Bounded Bidirectional Exchange ---------- */

typedef struct {
    SemaphoreHandle_t sem;
    volatile bool connected;
    volatile bool failed;
    volatile bool got_ip;
    uint32_t gw_ip_nbo;
} wifi_lab_join_ctx_t;

static void lab_join_event_cb(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    wifi_lab_join_ctx_t *jc = (wifi_lab_join_ctx_t *)arg;
    if (jc == NULL) {
        return;
    }
    if (base == WIFI_EVENT) {
        if (id == WIFI_EVENT_STA_CONNECTED) {
            jc->connected = true;
            xSemaphoreGive(jc->sem);
        } else if (id == WIFI_EVENT_STA_DISCONNECTED) {
            jc->failed = true;
            xSemaphoreGive(jc->sem);
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP && data != NULL) {
        const ip_event_got_ip_t *ev = (const ip_event_got_ip_t *)data;
        jc->gw_ip_nbo = ev->ip_info.gw.addr;
        jc->got_ip = true;
        xSemaphoreGive(jc->sem);
    }
}

static bool sta_gated_delay_ms(uint32_t delay_ms, const char **step_out,
                               const char **stop_reason_out)
{
    int64_t deadline = esp_timer_get_time() + (int64_t)delay_ms * 1000LL;
    while (esp_timer_get_time() < deadline) {
        fg_wdt_feed();
        const char *gate_reason = NULL;
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_STA, &gate_reason)) {
            if (step_out != NULL) *step_out = gate_reason ? gate_reason : "disarmed";
            if (stop_reason_out != NULL) *stop_reason_out = *step_out;
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(WIFI_LAB_POLL_MS));
    }
    return true;
}

static esp_err_t run_sta_local_exchange(uint32_t target_ip_nbo, uint16_t port,
                                        uint32_t count, bool use_tcp,
                                        uint32_t lease_id,
                                        wifi_lab_join_result_t *out,
                                        const char **step_out,
                                        const char **stop_reason_out)
{
    struct sockaddr_in dst;
    memset(&dst, 0, sizeof(dst));
    dst.sin_family = AF_INET;
    dst.sin_port = htons(port);
    dst.sin_addr.s_addr = target_ip_nbo;

    int sock = -1;
    if (use_tcp) {
        fg_fault_set_stage(FG_SVC_WIFI_JOIN, FG_STAGE_STA_TCP, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, true);
        /* Brief 150 ms post-DHCP ARP/L2 settle before first TCP SYN (fixes M25 Trial 10 race). */
        if (!sta_gated_delay_ms(150U, step_out, stop_reason_out)) {
            return ESP_ERR_INVALID_STATE;
        }

        /* Bounded non-blocking TCP connect with 1 clean retry inside a 6 s total cap. */
        int64_t total_cdeadline = esp_timer_get_time() + 6000000LL;
        bool connected = false;
        for (uint32_t attempt = 0U; attempt < 2U && !connected; attempt++) {
            int64_t now = esp_timer_get_time();
            if (now >= total_cdeadline) {
                break;
            }
            if (attempt > 0U) {
                if (!sta_gated_delay_ms(150U, step_out, stop_reason_out)) {
                    return ESP_ERR_INVALID_STATE;
                }
            }
            sock = socket(AF_INET, SOCK_STREAM, 0);
            if (sock < 0) {
                *step_out = "sock_open";
                *stop_reason_out = "fault";
                return ESP_FAIL;
            }
            int fl = fcntl(sock, F_GETFL, 0);
            if (fl < 0 || fcntl(sock, F_SETFL, fl | O_NONBLOCK) < 0) {
                close(sock);
                *step_out = "tcp_nonblock";
                *stop_reason_out = "fault";
                return ESP_FAIL;
            }
            int crc_conn = connect(sock, (struct sockaddr *)&dst, sizeof(dst));
            if (crc_conn == 0) {
                connected = true;
            } else if (errno == EINPROGRESS) {
                int64_t attempt_deadline = esp_timer_get_time() + 2800000LL;
                if (attempt_deadline > total_cdeadline) {
                    attempt_deadline = total_cdeadline;
                }
                while (esp_timer_get_time() < attempt_deadline) {
                    fg_wdt_feed();
                    const char *gate_reason = NULL;
                    if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_STA, &gate_reason)) {
                        close(sock);
                        *step_out = gate_reason ? gate_reason : "disarmed";
                        *stop_reason_out = *step_out;
                        return ESP_ERR_INVALID_STATE;
                    }
                    fd_set wfds;
                    fd_set efds;
                    FD_ZERO(&wfds);
                    FD_ZERO(&efds);
                    FD_SET(sock, &wfds);
                    FD_SET(sock, &efds);
                    struct timeval ctv = { .tv_sec = 0, .tv_usec = 25000 }; /* 25 ms */
                    int sel = select(sock + 1, NULL, &wfds, &efds, &ctv);
                    if (sel > 0) {
                        int so_err = 0;
                        socklen_t so_len = sizeof(so_err);
                        if (getsockopt(sock, SOL_SOCKET, SO_ERROR, &so_err, &so_len) == 0 &&
                            so_err == 0 && FD_ISSET(sock, &wfds)) {
                            connected = true;
                        }
                        break;
                    } else if (sel < 0) {
                        break;
                    }
                }
            }
            if (connected) {
                (void)fcntl(sock, F_SETFL, fl);
                break;
            }
            close(sock);
            sock = -1;
        }
        if (!connected || sock < 0) {
            *step_out = "tcp_connect";
            *stop_reason_out = "timeout";
            return ESP_ERR_TIMEOUT;
        }
    } else {
        sock = socket(AF_INET, SOCK_DGRAM, 0);
        if (sock < 0) {
            *step_out = "sock_open";
            *stop_reason_out = "fault";
            return ESP_FAIL;
        }
    }

    struct timeval tv = { .tv_sec = 0, .tv_usec = 100000 }; /* 100 ms poll slices */
    (void)setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    (void)setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &tv, sizeof(tv));

    fg_fault_set_stage(FG_SVC_WIFI_JOIN, FG_STAGE_STA_EXCH, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    esp_err_t res = ESP_OK;
    for (uint32_t seq = 1U; seq <= count; seq++) {
        fg_wdt_feed();
        const char *gate_reason = NULL;
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_STA, &gate_reason)) {
            res = ESP_ERR_INVALID_STATE;
            *step_out = gate_reason ? gate_reason : "disarmed";
            *stop_reason_out = *step_out;
            break;
        }

        char data[32];
        snprintf(data, sizeof(data), "FG-STA-PING-%" PRIu32, seq);
        uint32_t crc = esp_rom_crc32_le(0U, (const uint8_t *)data, (uint32_t)strlen(data));
        char tx_buf[128];
        int tx_len = snprintf(tx_buf, sizeof(tx_buf),
                              "FGECHO seq=%" PRIu32 " crc=%08" PRIx32 " data=%s\n",
                              seq, crc, data);
        if (tx_len <= 0 || (size_t)tx_len >= sizeof(tx_buf)) {
            res = ESP_FAIL;
            *step_out = "tx_fmt";
            *stop_reason_out = "fault";
            break;
        }

        ssize_t sent = use_tcp
                           ? send(sock, tx_buf, (size_t)tx_len, 0)
                           : sendto(sock, tx_buf, (size_t)tx_len, 0,
                                    (struct sockaddr *)&dst, sizeof(dst));
        if (sent <= 0) {
            res = ESP_FAIL;
            *step_out = "sock_tx";
            *stop_reason_out = "fault";
            break;
        }
        out->tx_pkts++;
        out->tx_bytes += (uint32_t)sent;

        char rx_buf[WIFI_LAB_ECHO_MAX_BUF];
        int64_t rdeadline = esp_timer_get_time() + 1000000LL;
        bool got_reply = false;
        while (esp_timer_get_time() < rdeadline) {
            fg_wdt_feed();
            if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_STA, &gate_reason)) {
                res = ESP_ERR_INVALID_STATE;
                *step_out = gate_reason ? gate_reason : "disarmed";
                *stop_reason_out = *step_out;
                break;
            }
            ssize_t rlen = use_tcp
                               ? recv(sock, rx_buf, sizeof(rx_buf) - 1U, 0)
                               : recvfrom(sock, rx_buf, sizeof(rx_buf) - 1U, 0, NULL, NULL);
            if (rlen > 0) {
                rx_buf[rlen] = '\0';
                out->rx_pkts++;
                out->rx_bytes += (uint32_t)rlen;
                if (verify_fgack_response(rx_buf, (size_t)rlen, seq, data, crc)) {
                    got_reply = true;
                } else {
                    out->crc_err++;
                }
                break;
            }
        }
        if (res != ESP_OK) {
            break;
        }
        if (!got_reply) {
            res = ESP_ERR_TIMEOUT;
            *step_out = (out->crc_err > 0U) ? "crc_mismatch" : "echo_timeout";
            *stop_reason_out = (out->crc_err > 0U) ? "fault" : "timeout";
            break;
        }
    }

    close(sock);
    out->integrity_ok = (out->rx_pkts == count) && (out->tx_pkts == count) && (out->crc_err == 0U);
    return res;
}

esp_err_t wifi_lab_sta_join_ex(const char *ssid, const char *pass,
                               uint32_t timeout_ms, const char *peer_ip,
                               uint16_t port, uint32_t count, bool use_tcp,
                               wifi_lab_join_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->step = "validate";
    out->stop_reason = "fault";

    if (ssid == NULL || ssid[0] == '\0' || strlen(ssid) > 32U ||
        (pass != NULL && strlen(pass) > 64U) ||
        timeout_ms < 1000U || timeout_ms > 30000U ||
        (port != 0U && port < 1024U) ||
        count > 10U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }

    bool do_exchange = (peer_ip != NULL && peer_ip[0] != '\0') || (port != 0U);
    uint32_t peer_ip_nbo = 0U;
    if (peer_ip != NULL && peer_ip[0] != '\0') {
        struct in_addr ia;
        if (inet_aton(peer_ip, &ia) == 0) {
            out->err = ESP_ERR_INVALID_ARG;
            return out->err;
        }
        peer_ip_nbo = ia.s_addr;
    }

    if (fg_fault_is_rf_uncertain()) {
        out->step = "rf_uncertain";
        out->stop_reason = "rf_uncertain";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }
    fg_tx_gate_clear_cancel();
    if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_STA)) {
        out->step = "tx_gate";
        out->stop_reason = "tx_gate";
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
    err = ensure_netif_init();
    if (err != ESP_OK) {
        out->step = "netif_init";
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

    esp_netif_t *sta_netif = NULL;
    bool wifi_inited = false;
    bool wifi_started = false;
    bool wifi_handler_reg = false;
    bool ip_handler_reg = false;
    esp_event_handler_instance_t wifi_inst = NULL;
    esp_event_handler_instance_t ip_inst = NULL;
    wifi_lab_join_ctx_t jc = {0};
    StaticSemaphore_t sem_buf;
    jc.sem = xSemaphoreCreateBinaryStatic(&sem_buf);

    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";
    const char *stop_reason = "completed";
    int64_t t0 = esp_timer_get_time();

    sta_netif = esp_netif_create_default_wifi_sta();
    if (sta_netif == NULL) {
        first_err = ESP_ERR_NO_MEM;
        first_step = "netif_sta";
        stop_reason = "fault";
        goto cleanup;
    }

    fg_fault_set_stage(FG_SVC_WIFI_JOIN, FG_STAGE_WIFI_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_init"; stop_reason = "fault"; goto cleanup; }
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) { first_err = err; first_step = "set_storage"; stop_reason = "fault"; goto cleanup; }
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_sta"; stop_reason = "fault"; goto cleanup; }

    wifi_config_t wcfg = {0};
    memcpy(wcfg.sta.ssid, ssid, strlen(ssid));
    if (pass != NULL && pass[0] != '\0') {
        memcpy(wcfg.sta.password, pass, strlen(pass));
    }
    err = esp_wifi_set_config(WIFI_IF_STA, &wcfg);
    memset(&wcfg, 0, sizeof(wcfg)); /* scrub passphrase copy immediately */
    fg_secure_zero(&wcfg, sizeof(wcfg));
    if (err != ESP_OK) { first_err = err; first_step = "set_config"; stop_reason = "fault"; goto cleanup; }

    err = esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                              lab_join_event_cb, &jc, &wifi_inst);
    if (err != ESP_OK) { first_err = err; first_step = "event_reg"; stop_reason = "fault"; goto cleanup; }
    wifi_handler_reg = true;

    err = esp_event_handler_instance_register(IP_EVENT, IP_EVENT_STA_GOT_IP,
                                              lab_join_event_cb, &jc, &ip_inst);
    if (err != ESP_OK) { first_err = err; first_step = "ip_event_reg"; stop_reason = "fault"; goto cleanup; }
    ip_handler_reg = true;

    fg_fault_set_stage(FG_SVC_WIFI_JOIN, FG_STAGE_WIFI_START, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    err = esp_wifi_start();
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_start"; stop_reason = "fault"; goto cleanup; }
    wifi_started = true;

    /* Apply & readback-verify Wi-Fi max TX power BEFORE connect/probe/assoc frames. */
    err = fg_tx_power_apply_wifi(&out->tx_pwr_qdbm);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "tx_power";
        stop_reason = "tx_power_fault";
        goto cleanup;
    }

    const char *gate_reason = NULL;
    if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_STA, &gate_reason)) {
        first_err = ESP_ERR_INVALID_STATE;
        first_step = gate_reason ? gate_reason : "tx_gate";
        stop_reason = first_step;
        goto cleanup;
    }

    fg_fault_set_stage(FG_SVC_WIFI_JOIN, FG_STAGE_WIFI_RUN, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    err = esp_wifi_connect();
    if (err != ESP_OK) { first_err = err; first_step = "connect"; stop_reason = "fault"; goto cleanup; }

    /* Continuously check gate/expiry/cancel while awaiting association & DHCP IP. */
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000LL;
    while (!jc.connected && !jc.failed && esp_timer_get_time() < deadline) {
        fg_wdt_feed();
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_STA, &gate_reason)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = gate_reason ? gate_reason : "disarmed";
            stop_reason = first_step;
            goto cleanup;
        }
        (void)xSemaphoreTake(jc.sem, pdMS_TO_TICKS(WIFI_LAB_POLL_MS));
    }

    if (!jc.connected) {
        if (jc.failed) {
            first_err = ESP_FAIL;
            first_step = "disconnected";
            stop_reason = "peer_disconnect";
        } else {
            first_err = ESP_ERR_TIMEOUT;
            first_step = "timeout";
            stop_reason = "timeout";
        }
        goto cleanup;
    }

    wifi_ap_record_t ap = {0};
    if (esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
        out->channel = ap.primary;
        out->rssi = ap.rssi;
    }
    out->connected = true;

    /* Wait for DHCP IP (up to remaining timeout or 5 s). */
    fg_fault_set_stage(FG_SVC_WIFI_JOIN, FG_STAGE_STA_DHCP, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    int64_t ip_deadline = esp_timer_get_time() + 5000000LL;
    if (ip_deadline > deadline) ip_deadline = deadline;
    while (!jc.got_ip && !jc.failed && esp_timer_get_time() < ip_deadline) {
        fg_wdt_feed();
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_STA, &gate_reason)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = gate_reason ? gate_reason : "disarmed";
            stop_reason = first_step;
            goto cleanup;
        }
        (void)xSemaphoreTake(jc.sem, pdMS_TO_TICKS(WIFI_LAB_POLL_MS));
    }
    out->ip_acquired = jc.got_ip;

    if (do_exchange) {
        if (!jc.got_ip) {
            first_err = ESP_ERR_TIMEOUT;
            first_step = "dhcp_timeout";
            stop_reason = "timeout";
            goto cleanup;
        }
        uint32_t target_ip = (peer_ip_nbo != 0U) ? peer_ip_nbo : jc.gw_ip_nbo;
        uint16_t target_port = (port != 0U) ? port : WIFI_LAB_ECHO_PORT_DEFAULT;
        uint32_t pkts = (count > 0U) ? count : 3U;
        first_err = run_sta_local_exchange(target_ip, target_port, pkts, use_tcp,
                                           lease_id, out, &first_step, &stop_reason);
    }

cleanup:;
    bool td_fault = false;
    fg_stage_id_t td_stage = FG_STAGE_WIFI_STOP;
    if (wifi_started) {
        fg_fault_set_stage(FG_SVC_WIFI_JOIN, FG_STAGE_WIFI_STOP, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
        (void)esp_wifi_disconnect();
        esp_err_t se = esp_wifi_stop();
        if (se != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_STOP;
            if (first_err == ESP_OK) { first_err = se; first_step = "esp_wifi_stop"; stop_reason = "fault"; }
        }
    }
    if (ip_handler_reg) {
        (void)esp_event_handler_instance_unregister(IP_EVENT, IP_EVENT_STA_GOT_IP, ip_inst);
    }
    if (wifi_handler_reg) {
        (void)esp_event_handler_instance_unregister(WIFI_EVENT, ESP_EVENT_ANY_ID, wifi_inst);
    }
    if (wifi_inited) {
        fg_fault_set_stage(FG_SVC_WIFI_JOIN, FG_STAGE_WIFI_DEINIT, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
        esp_err_t de = esp_wifi_deinit();
        if (de != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_DEINIT;
            if (first_err == ESP_OK) { first_err = de; first_step = "esp_wifi_deinit"; stop_reason = "fault"; }
        }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
    if (sta_netif != NULL) {
        esp_netif_destroy_default_wifi(sta_netif);
    }
    if (td_fault) {
        fg_fault_mark_rf_uncertain(FG_SVC_WIFI_JOIN, td_stage, lease_id,
                                   "wifi_sta_teardown_fail", false);
    }
    out->elapsed_us = esp_timer_get_time() - t0;
    out->guard = radio_hal_check_guard(true);
    out->err = first_err;
    out->step = first_step;
    out->stop_reason = stop_reason;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0 && strcmp(first_step, "timeout") != 0 &&
        strcmp(first_step, "expired") != 0 && strcmp(first_step, "cancelled") != 0 &&
        strcmp(first_step, "disarmed") != 0 && strcmp(first_step, "rf_uncertain") != 0 &&
        strcmp(stop_reason, "peer_disconnect") != 0) {
        fg_tx_gate_disarm(strcmp(stop_reason, "tx_power_fault") == 0 ? "tx_power_fault" : "fault");
    }
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, out->ok, first_step);
    fg_fault_set_idle();
    return first_err;
}

esp_err_t wifi_lab_sta_join(const char *ssid, const char *pass,
                            uint32_t timeout_ms, wifi_lab_join_result_t *out)
{
    return wifi_lab_sta_join_ex(ssid, pass, timeout_ms, NULL, 0U, 0U, false, out);
}

/* ---------- SoftAP WPA2-PSK Closed Lab + Local Bidirectional Echo ---------- */

static volatile uint32_t s_ap_sta_joined = 0U;

static void lab_ap_event_cb(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    (void)data;
    if (base == WIFI_EVENT && id == WIFI_EVENT_AP_STACONNECTED) {
        s_ap_sta_joined++;
    }
}

static int open_nonblock_udp_server(uint16_t port)
{
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    if (s < 0) return -1;
    int one = 1;
    (void)setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    int fl = fcntl(s, F_GETFL, 0);
    if (fl >= 0) (void)fcntl(s, F_SETFL, fl | O_NONBLOCK);
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(s, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        close(s);
        return -1;
    }
    return s;
}

static int open_nonblock_tcp_server(uint16_t port)
{
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) return -1;
    int one = 1;
    (void)setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    int fl = fcntl(s, F_GETFL, 0);
    if (fl >= 0) (void)fcntl(s, F_SETFL, fl | O_NONBLOCK);
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_port = htons(port);
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(s, (struct sockaddr *)&addr, sizeof(addr)) != 0 || listen(s, 1) != 0) {
        close(s);
        return -1;
    }
    return s;
}

esp_err_t wifi_lab_softap_run_ex(const char *ssid, const char *pass,
                                 uint8_t channel, uint32_t duration_ms,
                                 uint16_t port, wifi_lab_ap_result_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    uint16_t use_port = (port != 0U) ? port : WIFI_LAB_ECHO_PORT_DEFAULT;
    out->channel = channel;
    out->duration_ms = duration_ms;
    out->port = use_port;
    out->step = "validate";
    out->stop_reason = "fault";

    size_t ssid_len = (ssid != NULL) ? strlen(ssid) : 0U;
    size_t pass_len = (pass != NULL) ? strlen(pass) : 0U;
    if (ssid_len == 0U || ssid_len > 32U || pass_len < 8U || pass_len > 32U ||
        channel < 1U || channel > 13U || duration_ms < 1000U || duration_ms > 30000U ||
        use_port < 1024U) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (fg_fault_is_rf_uncertain()) {
        out->step = "rf_uncertain";
        out->stop_reason = "rf_uncertain";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }
    fg_tx_gate_clear_cancel();
    if (!fg_tx_gate_check(FG_TX_SCOPE_WIFI_AP)) {
        out->step = "tx_gate";
        out->stop_reason = "tx_gate";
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
    err = ensure_netif_init();
    if (err != ESP_OK) {
        out->step = "netif_init";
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

    esp_netif_t *ap_netif = NULL;
    bool wifi_inited = false;
    bool wifi_started = false;
    bool handler_reg = false;
    esp_event_handler_instance_t inst = NULL;
    int udp_sock = -1;
    int tcp_listen = -1;
    int tcp_client = -1;
    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";
    const char *stop_reason = "completed";
    int64_t t0 = esp_timer_get_time();
    s_ap_sta_joined = 0U;

    ap_netif = esp_netif_create_default_wifi_ap();
    if (ap_netif == NULL) {
        first_err = ESP_ERR_NO_MEM;
        first_step = "netif_ap";
        stop_reason = "fault";
        goto cleanup;
    }

    fg_fault_set_stage(FG_SVC_WIFI_AP, FG_STAGE_WIFI_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_init"; stop_reason = "fault"; goto cleanup; }
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) { first_err = err; first_step = "set_storage"; stop_reason = "fault"; goto cleanup; }

    err = esp_event_handler_instance_register(WIFI_EVENT, ESP_EVENT_ANY_ID,
                                              lab_ap_event_cb, NULL, &inst);
    if (err != ESP_OK) { first_err = err; first_step = "event_reg"; stop_reason = "fault"; goto cleanup; }
    handler_reg = true;

    /*
     * STRICT INITIAL-FRAME TX POWER & CONFIG ORDERING (ESP-IDF v6.1.1):
     * 1. Pre-load WPA2-PSK AP config into RAM while Wi-Fi is stopped (0 RF frames)
     *    and scrub passphrase buffer immediately.
     * 2. Start Wi-Fi in silent STA mode (no connect/scan -> 0 RF frames emitted).
     * 3. Apply and readback-verify the Wi-Fi max TX power cap (default 2.0 dBm);
     *    fail closed if set/readback fails or exceeds cap.
     * 4. ONLY THEN transition to WIFI_MODE_AP so even beacon #1 uses BOTH the
     *    exact WPA2-PSK lab config AND the verified TX power cap.
     * 5. Re-verify TX power readback immediately after mode transition.
     */
    err = esp_wifi_set_mode(WIFI_MODE_AP);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_cfg"; stop_reason = "fault"; goto cleanup; }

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
    fg_secure_zero(&wcfg, sizeof(wcfg));
    if (err != ESP_OK) { first_err = err; first_step = "set_config"; stop_reason = "fault"; goto cleanup; }

    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_pre"; stop_reason = "fault"; goto cleanup; }
    err = esp_wifi_start();
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_start"; stop_reason = "fault"; goto cleanup; }
    wifi_started = true;

    err = fg_tx_power_apply_wifi(&out->tx_pwr_qdbm);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "tx_power_pre";
        stop_reason = "tx_power_fault";
        goto cleanup;
    }

    const char *gate_reason = NULL;
    if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_AP, &gate_reason)) {
        first_err = ESP_ERR_INVALID_STATE;
        first_step = gate_reason ? gate_reason : "tx_gate";
        stop_reason = first_step;
        goto cleanup;
    }

    err = esp_wifi_set_mode(WIFI_MODE_AP);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_ap"; stop_reason = "fault"; goto cleanup; }

    /* Post-transition power readback verification: fail closed on any drift. */
    err = fg_tx_power_apply_wifi(&out->tx_pwr_qdbm);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "tx_power_post";
        stop_reason = "tx_power_fault";
        goto cleanup;
    }

    udp_sock = open_nonblock_udp_server(use_port);
    tcp_listen = open_nonblock_tcp_server(use_port);
    if (udp_sock < 0 || tcp_listen < 0) {
        first_err = ESP_FAIL;
        first_step = "echo_sock";
        stop_reason = "fault";
        goto cleanup;
    }

    fg_fault_set_stage(FG_SVC_WIFI_AP, FG_STAGE_WIFI_RUN, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    int64_t deadline = esp_timer_get_time() + (int64_t)duration_ms * 1000LL;
    char rx_buf[WIFI_LAB_ECHO_MAX_BUF];
    char tx_buf[WIFI_LAB_ECHO_MAX_BUF];

    while (esp_timer_get_time() < deadline) {
        fg_wdt_feed();
        if (!fg_tx_gate_poll_active(FG_TX_SCOPE_WIFI_AP, &gate_reason)) {
            first_err = ESP_ERR_INVALID_STATE;
            first_step = gate_reason ? gate_reason : "disarmed";
            stop_reason = first_step;
            break;
        }

        fd_set rfds;
        FD_ZERO(&rfds);
        int maxfd = -1;
        if (udp_sock >= 0) { FD_SET(udp_sock, &rfds); if (udp_sock > maxfd) maxfd = udp_sock; }
        if (tcp_listen >= 0) { FD_SET(tcp_listen, &rfds); if (tcp_listen > maxfd) maxfd = tcp_listen; }
        if (tcp_client >= 0) { FD_SET(tcp_client, &rfds); if (tcp_client > maxfd) maxfd = tcp_client; }

        struct timeval tv = { .tv_sec = 0, .tv_usec = 25000 }; /* 25 ms */
        int ready = (maxfd >= 0) ? select(maxfd + 1, &rfds, NULL, NULL, &tv) : 0;
        if (ready <= 0) {
            continue;
        }

        if (udp_sock >= 0 && FD_ISSET(udp_sock, &rfds)) {
            struct sockaddr_in from;
            socklen_t flen = sizeof(from);
            ssize_t r = recvfrom(udp_sock, rx_buf, sizeof(rx_buf) - 1U, 0,
                                 (struct sockaddr *)&from, &flen);
            if (r > 0 && out->rx_pkts < WIFI_LAB_AP_MAX_PKTS &&
                out->rx_bytes + (uint32_t)r <= WIFI_LAB_AP_MAX_BYTES) {
                out->rx_pkts++;
                out->rx_bytes += (uint32_t)r;
                bool cerr = false;
                size_t tlen = process_fgecho_message(rx_buf, (size_t)r, out->rx_pkts,
                                                     tx_buf, sizeof(tx_buf), &cerr);
                if (cerr) out->crc_err++;
                if (tlen > 0U) {
                    ssize_t w = sendto(udp_sock, tx_buf, tlen, 0,
                                       (struct sockaddr *)&from, flen);
                    if (w > 0) {
                        out->tx_pkts++;
                        out->tx_bytes += (uint32_t)w;
                    }
                }
            }
        }

        if (tcp_listen >= 0 && FD_ISSET(tcp_listen, &rfds)) {
            int c = accept(tcp_listen, NULL, NULL);
            if (c >= 0) {
                if (tcp_client >= 0) {
                    close(tcp_client);
                }
                int fl = fcntl(c, F_GETFL, 0);
                if (fl >= 0) (void)fcntl(c, F_SETFL, fl | O_NONBLOCK);
                tcp_client = c;
            }
        }

        if (tcp_client >= 0 && FD_ISSET(tcp_client, &rfds)) {
            ssize_t r = recv(tcp_client, rx_buf, sizeof(rx_buf) - 1U, 0);
            if (r <= 0) {
                close(tcp_client);
                tcp_client = -1;
            } else if (out->rx_pkts < WIFI_LAB_AP_MAX_PKTS &&
                       out->rx_bytes + (uint32_t)r <= WIFI_LAB_AP_MAX_BYTES) {
                out->rx_pkts++;
                out->rx_bytes += (uint32_t)r;
                bool cerr = false;
                size_t tlen = process_fgecho_message(rx_buf, (size_t)r, out->rx_pkts,
                                                     tx_buf, sizeof(tx_buf), &cerr);
                if (cerr) out->crc_err++;
                if (tlen > 0U) {
                    ssize_t w = send(tcp_client, tx_buf, tlen, 0);
                    if (w > 0) {
                        out->tx_pkts++;
                        out->tx_bytes += (uint32_t)w;
                    }
                }
            }
        }
    }

cleanup:;
    if (tcp_client >= 0) close(tcp_client);
    if (tcp_listen >= 0) close(tcp_listen);
    if (udp_sock >= 0) close(udp_sock);
    bool td_fault = false;
    fg_stage_id_t td_stage = FG_STAGE_WIFI_STOP;
    if (wifi_started) {
        fg_fault_set_stage(FG_SVC_WIFI_AP, FG_STAGE_WIFI_STOP, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
        esp_err_t se = esp_wifi_stop();
        if (se != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_STOP;
            if (first_err == ESP_OK) { first_err = se; first_step = "esp_wifi_stop"; stop_reason = "fault"; }
        }
    }
    if (handler_reg) {
        (void)esp_event_handler_instance_unregister(WIFI_EVENT, ESP_EVENT_ANY_ID, inst);
    }
    if (wifi_inited) {
        fg_fault_set_stage(FG_SVC_WIFI_AP, FG_STAGE_WIFI_DEINIT, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
        esp_err_t de = esp_wifi_deinit();
        if (de != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_DEINIT;
            if (first_err == ESP_OK) { first_err = de; first_step = "esp_wifi_deinit"; stop_reason = "fault"; }
        }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
    if (ap_netif != NULL) {
        esp_netif_destroy_default_wifi(ap_netif);
    }
    if (td_fault) {
        fg_fault_mark_rf_uncertain(FG_SVC_WIFI_AP, td_stage, lease_id,
                                   "wifi_ap_teardown_fail", false);
    }
    out->sta_joined = s_ap_sta_joined;
    out->clients_connected = s_ap_sta_joined;
    out->integrity_ok = (out->rx_pkts > 0U) && (out->tx_pkts > 0U) && (out->crc_err == 0U);
    out->elapsed_us = esp_timer_get_time() - t0;
    out->guard = radio_hal_check_guard(true);
    out->err = first_err;
    out->step = first_step;
    out->stop_reason = stop_reason;
    out->ok = (first_err == ESP_OK);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0 &&
        strcmp(first_step, "expired") != 0 && strcmp(first_step, "cancelled") != 0 &&
        strcmp(first_step, "disarmed") != 0 && strcmp(first_step, "rf_uncertain") != 0) {
        fg_tx_gate_disarm(strcmp(stop_reason, "tx_power_fault") == 0 ? "tx_power_fault" : "fault");
    }
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, out->ok, first_step);
    fg_fault_set_idle();
    return first_err;
}

esp_err_t wifi_lab_softap_run(const char *ssid, const char *pass,
                              uint8_t channel, uint32_t duration_ms,
                              wifi_lab_ap_result_t *out)
{
    return wifi_lab_softap_run_ex(ssid, pass, channel, duration_ms,
                                  WIFI_LAB_ECHO_PORT_DEFAULT, out);
}

/* ---------- Authenticated / Encrypted ESP-NOW Peer Exchange ---------- */

#define FG_ESPNOW_MAGIC       0x46474E50U /* "FGNP" */
#define FG_ESPNOW_TYPE_REQ    1U
#define FG_ESPNOW_TYPE_ACK    2U
#define FG_ESPNOW_FLAG_ENC    (1U << 0)
#define FG_ESPNOW_FLAG_KEYED  (1U << 1)
#define FG_ESPNOW_MAX_PAYLOAD 32U

typedef struct __attribute__((packed)) {
    uint32_t magic;
    uint8_t type;
    uint8_t flags;
    uint16_t seq;
    uint16_t payload_len;
    uint16_t rsv;
    uint32_t crc32;
    uint32_t auth_tag;
    uint8_t payload[FG_ESPNOW_MAX_PAYLOAD];
} fg_espnow_frame_t;

static void espnow_derive_keys(const char *key, uint8_t pmk[16], uint8_t lmk[16])
{
    static const char k_domain[] = "FG-ESPNOW-KEY-v1:";
    uint8_t in[64];
    size_t dlen = sizeof(k_domain) - 1U;
    size_t klen = strlen(key);
    if (dlen + klen > sizeof(in)) {
        klen = sizeof(in) - dlen;
    }
    memcpy(in, k_domain, dlen);
    memcpy(in + dlen, key, klen);

    uint8_t digest[32];
    esp_sha(SHA2_256, in, dlen + klen, digest);
    memcpy(pmk, digest, 16U);
    memcpy(lmk, digest + 16U, 16U);
    fg_secure_zero(in, sizeof(in));
    fg_secure_zero(digest, sizeof(digest));
}

static uint32_t espnow_frame_crc(const fg_espnow_frame_t *f)
{
    uint32_t c = esp_rom_crc32_le(0U, (const uint8_t *)f, 12U); /* magic..rsv */
    if (f->payload_len > 0U && f->payload_len <= FG_ESPNOW_MAX_PAYLOAD) {
        c = esp_rom_crc32_le(c, f->payload, f->payload_len);
    }
    return c;
}

static uint32_t espnow_frame_auth_tag(const uint8_t key16[16], const fg_espnow_frame_t *f)
{
    uint8_t buf[16U + 12U + FG_ESPNOW_MAX_PAYLOAD + 16U];
    size_t pos = 0U;
    memcpy(buf + pos, key16, 16U);
    pos += 16U;
    memcpy(buf + pos, (const uint8_t *)f, 12U);
    pos += 12U;
    if (f->payload_len > 0U && f->payload_len <= FG_ESPNOW_MAX_PAYLOAD) {
        memcpy(buf + pos, f->payload, f->payload_len);
        pos += f->payload_len;
    }
    memcpy(buf + pos, key16, 16U);
    pos += 16U;

    uint8_t digest[32];
    esp_sha(SHA2_256, buf, pos, digest);
    uint32_t tag = (uint32_t)digest[0] |
                   ((uint32_t)digest[1] << 8U) |
                   ((uint32_t)digest[2] << 16U) |
                   ((uint32_t)digest[3] << 24U);
    fg_secure_zero(buf, sizeof(buf));
    fg_secure_zero(digest, sizeof(digest));
    return tag;
}

static size_t espnow_pack_frame(fg_espnow_frame_t *f, uint8_t type, uint16_t seq,
                                const uint8_t *data, uint16_t len,
                                bool encrypted, const uint8_t *key16)
{
    memset(f, 0, sizeof(*f));
    if (len > FG_ESPNOW_MAX_PAYLOAD) len = FG_ESPNOW_MAX_PAYLOAD;
    f->magic = FG_ESPNOW_MAGIC;
    f->type = type;
    f->flags = (encrypted ? FG_ESPNOW_FLAG_ENC : 0U) | ((key16 != NULL) ? FG_ESPNOW_FLAG_KEYED : 0U);
    f->seq = seq;
    f->payload_len = len;
    if (data != NULL && len > 0U) {
        memcpy(f->payload, data, len);
    }
    f->crc32 = espnow_frame_crc(f);
    f->auth_tag = (key16 != NULL) ? espnow_frame_auth_tag(key16, f) : 0U;
    return 20U + (size_t)len;
}

static bool espnow_verify_frame(const uint8_t *raw, size_t raw_len,
                                const uint8_t *key16, fg_espnow_frame_t *out,
                                bool *crc_bad, bool *auth_bad)
{
    *crc_bad = false;
    *auth_bad = false;
    if (raw == NULL || raw_len < 20U || raw_len > sizeof(fg_espnow_frame_t)) {
        *crc_bad = true;
        return false;
    }
    memset(out, 0, sizeof(*out));
    memcpy(out, raw, raw_len);
    if (out->magic != FG_ESPNOW_MAGIC ||
        out->payload_len > FG_ESPNOW_MAX_PAYLOAD ||
        raw_len < 20U + (size_t)out->payload_len) {
        *crc_bad = true;
        return false;
    }
    if (espnow_frame_crc(out) != out->crc32) {
        *crc_bad = true;
        return false;
    }
    if (key16 != NULL) {
        if ((out->flags & FG_ESPNOW_FLAG_KEYED) == 0U ||
            espnow_frame_auth_tag(key16, out) != out->auth_tag) {
            *auth_bad = true;
            return false;
        }
    }
    return true;
}

typedef struct {
    portMUX_TYPE mux;
    SemaphoreHandle_t rx_sem;
    SemaphoreHandle_t tx_sem;
    bool has_peer;
    bool has_key;
    uint8_t peer_mac[6];
    uint8_t lmk[16];
    bool rx_pending;
    fg_espnow_frame_t rx_frame;
    uint32_t rx_frame_len;
    volatile uint32_t send_acked;
    volatile uint32_t crc_err;
    volatile uint32_t auth_err;
} espnow_ctx_t;

static espnow_ctx_t *s_enow = NULL;

static void espnow_send_cb(const esp_now_send_info_t *tx_info, esp_now_send_status_t status)
{
    (void)tx_info;
    espnow_ctx_t *ctx = s_enow;
    if (ctx == NULL) {
        return;
    }
    if (status == ESP_NOW_SEND_SUCCESS) {
        ctx->send_acked++;
    }
    if (ctx->tx_sem != NULL) {
        xSemaphoreGive(ctx->tx_sem);
    }
}

static void espnow_recv_cb(const esp_now_recv_info_t *info, const uint8_t *data, int len)
{
    espnow_ctx_t *ctx = s_enow;
    if (ctx == NULL || info == NULL || info->src_addr == NULL || data == NULL || len <= 0) {
        return;
    }
    if (ctx->has_peer && memcmp(info->src_addr, ctx->peer_mac, 6U) != 0) {
        ctx->auth_err++;
        return;
    }
    fg_espnow_frame_t frame;
    bool crc_bad = false;
    bool auth_bad = false;
    if (!espnow_verify_frame(data, (size_t)len, ctx->has_key ? ctx->lmk : NULL,
                             &frame, &crc_bad, &auth_bad)) {
        if (crc_bad) ctx->crc_err++;
        if (auth_bad) ctx->auth_err++;
        return;
    }
    portENTER_CRITICAL(&ctx->mux);
    ctx->rx_frame = frame;
    ctx->rx_frame_len = (uint32_t)len;
    ctx->rx_pending = true;
    portEXIT_CRITICAL(&ctx->mux);
    if (ctx->rx_sem != NULL) {
        xSemaphoreGive(ctx->rx_sem);
    }
}

static bool mac_is_multicast_or_zero(const uint8_t mac[6])
{
    if ((mac[0] & 0x01U) != 0U) return true; /* multicast / broadcast */
    uint8_t all_or = mac[0] | mac[1] | mac[2] | mac[3] | mac[4] | mac[5];
    return (all_or == 0U);
}

esp_err_t wifi_lab_espnow_run(const wifi_lab_espnow_params_t *params,
                              wifi_lab_espnow_result_t *out)
{
    if (out == NULL || params == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));
    out->channel = params->channel;
    out->listen_mode = params->listen_mode;
    out->peer_bound = params->has_peer;
    out->requested = params->listen_mode ? 0U : params->count;
    out->step = "validate";
    out->stop_reason = "fault";

    const char *payload = (params->msg != NULL && params->msg[0] != '\0')
                              ? params->msg
                              : "FG-ESPNOW-PING";
    size_t msg_len = strlen(payload);
    size_t key_len = (params->has_key && params->key != NULL) ? strlen(params->key) : 0U;

    if (params->channel < 1U || params->channel > 13U || msg_len > FG_ESPNOW_MAX_PAYLOAD) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (params->listen_mode) {
        if (!params->has_peer || params->duration_ms < 500U || params->duration_ms > 30000U) {
            out->err = ESP_ERR_INVALID_ARG;
            return out->err;
        }
    } else {
        if (params->count < 1U || params->count > 10U) {
            out->err = ESP_ERR_INVALID_ARG;
            return out->err;
        }
    }
    if (params->has_peer && mac_is_multicast_or_zero(params->peer_mac)) {
        out->err = ESP_ERR_INVALID_ARG;
        return out->err;
    }
    if (params->has_key) {
        if (!params->has_peer || key_len < 8U || key_len > 32U) {
            out->err = ESP_ERR_INVALID_ARG;
            return out->err;
        }
    }
    if (fg_fault_is_rf_uncertain()) {
        out->step = "rf_uncertain";
        out->stop_reason = "rf_uncertain";
        out->err = ESP_ERR_INVALID_STATE;
        out->guard = radio_hal_check_guard(true);
        return out->err;
    }

    fg_tx_gate_clear_cancel();
    if (!fg_tx_gate_check(FG_TX_SCOPE_ESPNOW)) {
        out->step = "tx_gate";
        out->stop_reason = "tx_gate";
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

    uint8_t pmk[16] = {0};
    uint8_t lmk[16] = {0};
    bool encrypt = params->has_peer && params->has_key;
    if (encrypt) {
        espnow_derive_keys(params->key, pmk, lmk);
    }
    out->encrypted = encrypt;

    espnow_ctx_t ctx;
    StaticSemaphore_t enow_rx_buf;
    StaticSemaphore_t enow_tx_buf;
    memset(&ctx, 0, sizeof(ctx));
    portMUX_INITIALIZE(&ctx.mux);
    ctx.has_peer = params->has_peer;
    ctx.has_key = encrypt;
    if (params->has_peer) {
        memcpy(ctx.peer_mac, params->peer_mac, 6U);
    }
    memcpy(ctx.lmk, lmk, 16U);
    ctx.rx_sem = xSemaphoreCreateBinaryStatic(&enow_rx_buf);
    ctx.tx_sem = xSemaphoreCreateBinaryStatic(&enow_tx_buf);
    s_enow = &ctx;

    bool wifi_inited = false;
    bool wifi_started = false;
    bool espnow_inited = false;
    esp_err_t first_err = ESP_OK;
    const char *first_step = "ok";
    const char *stop_reason = "completed";
    int64_t t0 = esp_timer_get_time();

    fg_fault_set_stage(FG_SVC_ESPNOW, FG_STAGE_WIFI_INIT, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&cfg);
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_init"; stop_reason = "fault"; goto cleanup; }
    wifi_inited = true;

    err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
    if (err != ESP_OK) { first_err = err; first_step = "set_storage"; stop_reason = "fault"; goto cleanup; }
    err = esp_wifi_set_mode(WIFI_MODE_STA);
    if (err != ESP_OK) { first_err = err; first_step = "set_mode_sta"; stop_reason = "fault"; goto cleanup; }
    fg_fault_set_stage(FG_SVC_ESPNOW, FG_STAGE_WIFI_START, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    err = esp_wifi_start();
    if (err != ESP_OK) { first_err = err; first_step = "esp_wifi_start"; stop_reason = "fault"; goto cleanup; }
    wifi_started = true;

    /* Apply & readback-verify Wi-Fi max TX power BEFORE ESP-NOW init/TX. */
    err = fg_tx_power_apply_wifi(&out->tx_pwr_qdbm);
    if (err != ESP_OK) {
        first_err = err;
        first_step = "tx_power";
        stop_reason = "tx_power_fault";
        goto cleanup;
    }

    err = esp_wifi_set_channel(params->channel, WIFI_SECOND_CHAN_NONE);
    if (err != ESP_OK) { first_err = err; first_step = "set_channel"; stop_reason = "fault"; goto cleanup; }

    err = esp_now_init();
    if (err != ESP_OK) { first_err = err; first_step = "espnow_init"; stop_reason = "fault"; goto cleanup; }
    espnow_inited = true;

    if (encrypt) {
        err = esp_now_set_pmk(pmk);
        if (err != ESP_OK) { first_err = err; first_step = "espnow_pmk"; stop_reason = "fault"; goto cleanup; }
    }

    err = esp_now_register_send_cb(espnow_send_cb);
    if (err != ESP_OK) { first_err = err; first_step = "send_cb"; stop_reason = "fault"; goto cleanup; }
    err = esp_now_register_recv_cb(espnow_recv_cb);
    if (err != ESP_OK) { first_err = err; first_step = "recv_cb"; stop_reason = "fault"; goto cleanup; }

    static const uint8_t k_bcast[6] = { 0xff, 0xff, 0xff, 0xff, 0xff, 0xff };
    const uint8_t *dst_mac = params->has_peer ? params->peer_mac : k_bcast;
    esp_now_peer_info_t peer = {0};
    memcpy(peer.peer_addr, dst_mac, 6U);
    peer.channel = params->channel;
    peer.ifidx = WIFI_IF_STA;
    peer.encrypt = encrypt;
    if (encrypt) {
        memcpy(peer.lmk, lmk, 16U);
    }
    err = esp_now_add_peer(&peer);
    fg_secure_zero(&peer, sizeof(peer));
    if (err != ESP_OK) { first_err = err; first_step = "add_peer"; stop_reason = "fault"; goto cleanup; }

    const char *gate_reason = NULL;
    fg_fault_set_stage(FG_SVC_ESPNOW, FG_STAGE_WIFI_RUN, lease_id,
                       (uint8_t)RADIO_OWNER_WIFI_RX, true);
    if (params->listen_mode) {
        int64_t deadline = esp_timer_get_time() + (int64_t)params->duration_ms * 1000LL;
        while (esp_timer_get_time() < deadline) {
            fg_wdt_feed();
            if (!fg_tx_gate_poll_active(FG_TX_SCOPE_ESPNOW, &gate_reason)) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = gate_reason ? gate_reason : "disarmed";
                stop_reason = first_step;
                break;
            }
            if (xSemaphoreTake(ctx.rx_sem, pdMS_TO_TICKS(WIFI_LAB_POLL_MS)) == pdTRUE) {
                fg_espnow_frame_t rxf;
                uint32_t rxlen = 0U;
                bool have = false;
                portENTER_CRITICAL(&ctx.mux);
                if (ctx.rx_pending) {
                    rxf = ctx.rx_frame;
                    rxlen = ctx.rx_frame_len;
                    ctx.rx_pending = false;
                    have = true;
                }
                portEXIT_CRITICAL(&ctx.mux);
                if (have && rxf.type == FG_ESPNOW_TYPE_REQ) {
                    out->rx_pkts++;
                    out->rx_bytes += rxlen;
                    fg_espnow_frame_t ack;
                    size_t ack_len = espnow_pack_frame(&ack, FG_ESPNOW_TYPE_ACK, rxf.seq,
                                                       rxf.payload, rxf.payload_len,
                                                       encrypt, encrypt ? lmk : NULL);
                    if (esp_now_send(dst_mac, (const uint8_t *)&ack, ack_len) == ESP_OK) {
                        out->sent++;
                        out->acks_ok++;
                        out->tx_bytes += (uint32_t)ack_len;
                    }
                }
            }
        }
    } else {
        uint32_t ack_wait_ms = (params->duration_ms >= 200U && params->duration_ms <= 5000U)
                                   ? params->duration_ms
                                   : 500U;
        for (uint32_t seq = 1U; seq <= params->count; seq++) {
            fg_wdt_feed();
            if (!fg_tx_gate_poll_active(FG_TX_SCOPE_ESPNOW, &gate_reason)) {
                first_err = ESP_ERR_INVALID_STATE;
                first_step = gate_reason ? gate_reason : "disarmed";
                stop_reason = first_step;
                break;
            }
            fg_espnow_frame_t req;
            size_t req_len = espnow_pack_frame(&req, FG_ESPNOW_TYPE_REQ, (uint16_t)seq,
                                               (const uint8_t *)payload, (uint16_t)msg_len,
                                               encrypt, encrypt ? lmk : NULL);
            (void)xSemaphoreTake(ctx.tx_sem, 0);
            (void)xSemaphoreTake(ctx.rx_sem, 0);
            err = esp_now_send(dst_mac, (const uint8_t *)&req, req_len);
            if (err != ESP_OK) {
                first_err = err;
                first_step = "espnow_send";
                stop_reason = "fault";
                break;
            }
            out->sent++;
            out->tx_bytes += (uint32_t)req_len;

            /* Wait briefly for MAC TX callback. */
            (void)xSemaphoreTake(ctx.tx_sem, pdMS_TO_TICKS(100));

            if (params->has_peer) {
                /* Wait for authenticated peer ACK matching seq + payload + CRC32. */
                int64_t adeadline = esp_timer_get_time() + (int64_t)ack_wait_ms * 1000LL;
                while (esp_timer_get_time() < adeadline) {
                    fg_wdt_feed();
                    if (!fg_tx_gate_poll_active(FG_TX_SCOPE_ESPNOW, &gate_reason)) {
                        first_err = ESP_ERR_INVALID_STATE;
                        first_step = gate_reason ? gate_reason : "disarmed";
                        stop_reason = first_step;
                        break;
                    }
                    if (xSemaphoreTake(ctx.rx_sem, pdMS_TO_TICKS(20)) == pdTRUE) {
                        fg_espnow_frame_t rxf;
                        uint32_t rxlen = 0U;
                        bool have = false;
                        portENTER_CRITICAL(&ctx.mux);
                        if (ctx.rx_pending) {
                            rxf = ctx.rx_frame;
                            rxlen = ctx.rx_frame_len;
                            ctx.rx_pending = false;
                            have = true;
                        }
                        portEXIT_CRITICAL(&ctx.mux);
                        if (have && rxf.type == FG_ESPNOW_TYPE_ACK) {
                            out->rx_pkts++;
                            out->rx_bytes += rxlen;
                            if (rxf.seq == (uint16_t)seq &&
                                rxf.payload_len == (uint16_t)msg_len &&
                                memcmp(rxf.payload, payload, msg_len) == 0) {
                                out->acks_ok++;
                                break;
                            } else {
                                ctx.crc_err++;
                            }
                        }
                    }
                }
                if (first_err != ESP_OK) {
                    break;
                }
            } else if (seq < params->count) {
                vTaskDelay(pdMS_TO_TICKS(20));
            }
        }
    }

cleanup:;
    bool td_fault = false;
    fg_stage_id_t td_stage = FG_STAGE_WIFI_STOP;
    if (espnow_inited) {
        (void)esp_now_unregister_recv_cb();
        (void)esp_now_unregister_send_cb();
        esp_err_t ee = esp_now_deinit();
        if (ee != ESP_OK) {
            td_fault = true;
            if (first_err == ESP_OK) { first_err = ee; first_step = "espnow_deinit"; stop_reason = "fault"; }
        }
    }
    s_enow = NULL;
    fg_secure_zero(pmk, sizeof(pmk));
    fg_secure_zero(lmk, sizeof(lmk));
    fg_secure_zero(ctx.lmk, sizeof(ctx.lmk));

    if (wifi_started) {
        fg_fault_set_stage(FG_SVC_ESPNOW, FG_STAGE_WIFI_STOP, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
        esp_err_t se = esp_wifi_stop();
        if (se != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_STOP;
            if (first_err == ESP_OK) { first_err = se; first_step = "esp_wifi_stop"; stop_reason = "fault"; }
        }
    }
    if (wifi_inited) {
        fg_fault_set_stage(FG_SVC_ESPNOW, FG_STAGE_WIFI_DEINIT, lease_id,
                           (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
        esp_err_t de = esp_wifi_deinit();
        if (de != ESP_OK) {
            td_fault = true;
            td_stage = FG_STAGE_WIFI_DEINIT;
            if (first_err == ESP_OK) { first_err = de; first_step = "esp_wifi_deinit"; stop_reason = "fault"; }
        }
        vTaskDelay(pdMS_TO_TICKS(2));
    }
    if (td_fault) {
        fg_fault_mark_rf_uncertain(FG_SVC_ESPNOW, td_stage, lease_id,
                                   "espnow_teardown_fail", false);
    }
    out->send_acked = ctx.send_acked;
    out->crc_err = ctx.crc_err;
    out->auth_err = ctx.auth_err;
    out->integrity_ok = params->has_peer &&
                        (params->listen_mode ? (out->acks_ok > 0U) : (out->acks_ok == params->count)) &&
                        (out->crc_err == 0U) && (out->auth_err == 0U);
    out->elapsed_us = esp_timer_get_time() - t0;
    out->guard = radio_hal_check_guard(true);
    out->err = first_err;
    out->step = first_step;
    out->stop_reason = stop_reason;
    out->ok = (first_err == ESP_OK) && (params->listen_mode || out->sent == params->count);
    if (!out->ok && strcmp(first_step, "tx_gate") != 0 &&
        strcmp(first_step, "expired") != 0 && strcmp(first_step, "cancelled") != 0 &&
        strcmp(first_step, "disarmed") != 0 && strcmp(first_step, "rf_uncertain") != 0) {
        fg_tx_gate_disarm(strcmp(stop_reason, "tx_power_fault") == 0 ? "tx_power_fault" : "fault");
    }
    (void)radio_hal_release(RADIO_OWNER_WIFI_RX, out->ok, first_step);
    fg_fault_set_idle();
    return first_err;
}

esp_err_t wifi_lab_espnow_ping(uint8_t channel, uint32_t count, const char *msg,
                               wifi_lab_espnow_result_t *out)
{
    wifi_lab_espnow_params_t p;
    memset(&p, 0, sizeof(p));
    p.channel = channel;
    p.count = count;
    p.msg = msg;
    return wifi_lab_espnow_run(&p, out);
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

    /* Verify FGECHO/FGACK IEEE CRC32 envelope (valid accepted, bad CRC rejected). */
    const char *msg = "hello_rc1";
    uint32_t crc = esp_rom_crc32_le(0U, (const uint8_t *)msg, (uint32_t)strlen(msg));
    char req[96], rsp[128];
    snprintf(req, sizeof(req), "FGECHO seq=7 crc=%08" PRIx32 " data=%s\n", crc, msg);
    bool cerr_good = false, cerr_bad = false;
    size_t rlen = process_fgecho_message(req, strlen(req), 1U, rsp, sizeof(rsp), &cerr_good);
    bool ack_ok = (!cerr_good) && verify_fgack_response(rsp, rlen, 7U, msg, crc);
    snprintf(req, sizeof(req), "FGECHO seq=7 crc=deadbeef data=%s\n", msg);
    (void)process_fgecho_message(req, strlen(req), 2U, rsp, sizeof(rsp), &cerr_bad);
    out->echo_crc_ok = ack_ok && cerr_bad;

    /* Verify ESP-NOW authenticated frame integrity & tamper/key rejection (zero RF). */
    uint8_t pmk1[16], lmk1[16], pmk2[16], lmk2[16];
    espnow_derive_keys("LabKeyTest01", pmk1, lmk1);
    espnow_derive_keys("WrongKeyTest", pmk2, lmk2);
    fg_espnow_frame_t frm, decoded;
    size_t flen = espnow_pack_frame(&frm, FG_ESPNOW_TYPE_REQ, 3U,
                                    (const uint8_t *)"ping", 4U, true, lmk1);
    bool cb = false, ab = false;
    bool ok_good = espnow_verify_frame((const uint8_t *)&frm, flen, lmk1, &decoded, &cb, &ab) &&
                   !cb && !ab && decoded.seq == 3U && decoded.payload_len == 4U;
    bool ok_wrong_key = !espnow_verify_frame((const uint8_t *)&frm, flen, lmk2, &decoded, &cb, &ab) && ab;
    frm.payload[0] ^= 0xFFU;
    bool ok_tamper = !espnow_verify_frame((const uint8_t *)&frm, flen, lmk1, &decoded, &cb, &ab) && cb;
    /* Broadcast MAC must be rejected for encrypted peer mode. */
    wifi_lab_espnow_params_t bad_ep = {
        .channel = 11U, .count = 1U, .msg = "x", .has_peer = true,
        .peer_mac = { 0xff, 0xff, 0xff, 0xff, 0xff, 0xff },
        .has_key = true, .key = "LabKeyTest01",
    };
    bool ok_bcast_rej = (wifi_lab_espnow_run(&bad_ep, &en) == ESP_ERR_INVALID_ARG);
    out->espnow_frame_ok = ok_good && ok_tamper;
    out->espnow_auth_ok = ok_wrong_key && ok_bcast_rej;

    fg_tx_gate_restore(&snap);
    out->ok = out->ap_disarmed_rejected && out->espnow_disarmed_rejected &&
              out->bad_pass_rejected && out->bad_ch_rejected && out->bad_count_rejected &&
              out->echo_crc_ok && out->espnow_frame_ok && out->espnow_auth_ok;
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
        out->stop_reason = "build_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t wifi_lab_sta_join_ex(const char *ssid, const char *pass,
                               uint32_t timeout_ms, const char *peer_ip,
                               uint16_t port, uint32_t count, bool use_tcp,
                               wifi_lab_join_result_t *out)
{
    (void)ssid; (void)pass; (void)timeout_ms; (void)peer_ip;
    (void)port; (void)count; (void)use_tcp;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->step = "tx_disabled";
        out->stop_reason = "build_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t wifi_lab_sta_join(const char *ssid, const char *pass,
                            uint32_t timeout_ms, wifi_lab_join_result_t *out)
{
    return wifi_lab_sta_join_ex(ssid, pass, timeout_ms, NULL, 0U, 0U, false, out);
}

esp_err_t wifi_lab_softap_run_ex(const char *ssid, const char *pass,
                                 uint8_t channel, uint32_t duration_ms,
                                 uint16_t port, wifi_lab_ap_result_t *out)
{
    (void)ssid; (void)pass; (void)channel; (void)duration_ms; (void)port;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->step = "tx_disabled";
        out->stop_reason = "build_disabled";
        out->err = ESP_ERR_NOT_SUPPORTED;
        out->guard = radio_hal_check_guard(true);
    }
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t wifi_lab_softap_run(const char *ssid, const char *pass,
                              uint8_t channel, uint32_t duration_ms,
                              wifi_lab_ap_result_t *out)
{
    return wifi_lab_softap_run_ex(ssid, pass, channel, duration_ms,
                                  WIFI_LAB_ECHO_PORT_DEFAULT, out);
}

esp_err_t wifi_lab_espnow_run(const wifi_lab_espnow_params_t *params,
                              wifi_lab_espnow_result_t *out)
{
    (void)params;
    if (out != NULL) {
        memset(out, 0, sizeof(*out));
        out->step = "tx_disabled";
        out->stop_reason = "build_disabled";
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
        out->stop_reason = "build_disabled";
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
