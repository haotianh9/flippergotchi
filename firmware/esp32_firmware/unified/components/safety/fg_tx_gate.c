/*
 * FlipperGotchi Radio OS — Fail-closed TX safety gate implementation.
 * Zero heap allocation; protected by FreeRTOS critical section.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "fg_tx_gate.h"

#include <string.h>
#include "esp_timer.h"
#include "fg_fault_diag.h"
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"

#if defined(CONFIG_FG_LAB_TX_ENABLE) && CONFIG_FG_LAB_TX_ENABLE
#define FG_LAB_TX_BUILT 1
#else
#define FG_LAB_TX_BUILT 0
#endif

#if FG_LAB_TX_BUILT && defined(CONFIG_FG_LAB_SDR_TX_ENABLE) && CONFIG_FG_LAB_SDR_TX_ENABLE
#define FG_LAB_SDR_TX_BUILT 1
#else
#define FG_LAB_SDR_TX_BUILT 0
#endif

#if FG_LAB_TX_BUILT && defined(CONFIG_FG_LAB_TX_AUTO_ARM) && CONFIG_FG_LAB_TX_AUTO_ARM
#define FG_LAB_AUTO_ARM_BUILT 1
#else
#define FG_LAB_AUTO_ARM_BUILT 0
#endif

typedef fg_tx_gate_snapshot_t fg_tx_gate_state_t;

static portMUX_TYPE s_gate_mux = portMUX_INITIALIZER_UNLOCKED;
static fg_tx_gate_state_t s_gate = {
    .armed = false,
    .auto_arm_active = false,
    .last_reason = "boot",
};

static fg_tx_cancel_poll_fn s_cancel_cb = NULL;
static void *s_cancel_ctx = NULL;
static volatile bool s_cancel_requested = false;
static const char *s_cancel_reason = "cancelled";

static uint32_t built_scope_mask(void)
{
    if (!fg_tx_gate_is_build_enabled()) {
        return FG_TX_SCOPE_NONE;
    }
    return fg_tx_gate_is_sdr_tx_enabled() ? FG_TX_SCOPE_ALL : FG_TX_SCOPE_STD_ALL;
}

void fg_tx_gate_init(void)
{
    portENTER_CRITICAL(&s_gate_mux);
    memset(&s_gate, 0, sizeof(s_gate));
    s_cancel_requested = false;
    s_cancel_reason = "cancelled";
#if FG_LAB_AUTO_ARM_BUILT
    s_gate.armed = true;
    s_gate.auto_arm_active = true;
    s_gate.scope_mask = built_scope_mask();
    s_gate.deadline_us = 0;
    s_gate.last_reason = "lab_auto";
#else
    s_gate.armed = false;
    s_gate.auto_arm_active = false;
    s_gate.last_reason = "boot";
#endif
    portEXIT_CRITICAL(&s_gate_mux);
}

bool fg_tx_gate_is_build_enabled(void)
{
    return (FG_LAB_TX_BUILT != 0);
}

bool fg_tx_gate_is_sdr_tx_enabled(void)
{
    return (FG_LAB_SDR_TX_BUILT != 0);
}

bool fg_tx_gate_is_auto_arm_enabled(void)
{
    return (FG_LAB_AUTO_ARM_BUILT != 0);
}

bool fg_tx_gate_is_armed(void)
{
    int64_t now_us = esp_timer_get_time();
    bool armed = false;
    portENTER_CRITICAL(&s_gate_mux);
    if (s_gate.armed && !s_gate.auto_arm_active && now_us >= s_gate.deadline_us) {
        s_gate.armed = false;
        s_gate.auto_arm_active = false;
        s_gate.scope_mask = FG_TX_SCOPE_NONE;
        s_gate.deadline_us = 0;
        s_gate.expiry_count++;
        s_gate.disarm_count++;
        s_gate.last_reason = "expired";
    }
    armed = s_gate.armed;
    portEXIT_CRITICAL(&s_gate_mux);
    return armed;
}

static esp_err_t gate_arm_core(uint32_t scope_mask, uint32_t duration_ms,
                               uint32_t session_id, bool enforce_build_flag)
{
    if (fg_fault_is_rf_uncertain()) {
        portENTER_CRITICAL(&s_gate_mux);
        s_gate.deny_count++;
        s_gate.last_reason = "rf_uncertain";
        portEXIT_CRITICAL(&s_gate_mux);
        return ESP_ERR_INVALID_STATE;
    }
    if (enforce_build_flag && !fg_tx_gate_is_build_enabled()) {
        portENTER_CRITICAL(&s_gate_mux);
        s_gate.deny_count++;
        s_gate.last_reason = "build_disabled";
        portEXIT_CRITICAL(&s_gate_mux);
        return ESP_ERR_NOT_SUPPORTED;
    }
    if (scope_mask == FG_TX_SCOPE_NONE || (scope_mask & ~FG_TX_SCOPE_ALL) != 0U ||
        duration_ms < FG_TX_ARM_MIN_MS || duration_ms > FG_TX_ARM_MAX_MS) {
        portENTER_CRITICAL(&s_gate_mux);
        s_gate.deny_count++;
        s_gate.last_reason = "bad_arm_arg";
        portEXIT_CRITICAL(&s_gate_mux);
        return ESP_ERR_INVALID_ARG;
    }

    if (enforce_build_flag && !fg_tx_gate_is_sdr_tx_enabled()) {
        if (scope_mask == FG_TX_SCOPE_SDR_TX) {
            portENTER_CRITICAL(&s_gate_mux);
            s_gate.deny_count++;
            s_gate.last_reason = "sdr_tx_disabled";
            portEXIT_CRITICAL(&s_gate_mux);
            return ESP_ERR_NOT_SUPPORTED;
        }
        scope_mask &= ~FG_TX_SCOPE_SDR_TX;
        if (scope_mask == FG_TX_SCOPE_NONE) {
            portENTER_CRITICAL(&s_gate_mux);
            s_gate.deny_count++;
            s_gate.last_reason = "sdr_tx_disabled";
            portEXIT_CRITICAL(&s_gate_mux);
            return ESP_ERR_NOT_SUPPORTED;
        }
    }

    int64_t now_us = esp_timer_get_time();
    portENTER_CRITICAL(&s_gate_mux);
    s_gate.armed = true;
    s_gate.auto_arm_active = false;
    s_gate.scope_mask = scope_mask;
    s_gate.session_id = session_id;
    s_gate.deadline_us = now_us + (int64_t)duration_ms * 1000LL;
    s_gate.arm_count++;
    s_gate.last_reason = "armed";
    s_cancel_requested = false;
    s_cancel_reason = "cancelled";
    portEXIT_CRITICAL(&s_gate_mux);
    return ESP_OK;
}

esp_err_t fg_tx_gate_arm(uint32_t scope_mask, uint32_t duration_ms, uint32_t session_id)
{
    return gate_arm_core(scope_mask, duration_ms, session_id, true);
}

esp_err_t fg_tx_gate_selftest_arm(uint32_t scope_mask, uint32_t duration_ms)
{
    return gate_arm_core(scope_mask, duration_ms, 0x5A5AU, false);
}

esp_err_t fg_tx_gate_set_lab_auto(uint32_t session_id)
{
    if (fg_fault_is_rf_uncertain()) {
        portENTER_CRITICAL(&s_gate_mux);
        s_gate.deny_count++;
        s_gate.last_reason = "rf_uncertain";
        portEXIT_CRITICAL(&s_gate_mux);
        return ESP_ERR_INVALID_STATE;
    }
    if (!fg_tx_gate_is_auto_arm_enabled()) {
        portENTER_CRITICAL(&s_gate_mux);
        s_gate.deny_count++;
        s_gate.last_reason = "auto_arm_disabled";
        portEXIT_CRITICAL(&s_gate_mux);
        return ESP_ERR_NOT_SUPPORTED;
    }
    portENTER_CRITICAL(&s_gate_mux);
    s_gate.armed = true;
    s_gate.auto_arm_active = true;
    s_gate.scope_mask = built_scope_mask();
    s_gate.session_id = session_id;
    s_gate.deadline_us = 0;
    s_gate.arm_count++;
    s_gate.last_reason = "lab_auto";
    s_cancel_requested = false;
    s_cancel_reason = "cancelled";
    portEXIT_CRITICAL(&s_gate_mux);
    return ESP_OK;
}

bool fg_tx_gate_check(uint32_t scope_bit)
{
    if (fg_fault_is_rf_uncertain()) {
        portENTER_CRITICAL(&s_gate_mux);
        s_gate.deny_count++;
        s_gate.last_reason = "rf_uncertain";
        portEXIT_CRITICAL(&s_gate_mux);
        return false;
    }
    int64_t now_us = esp_timer_get_time();
    bool allowed = false;

    portENTER_CRITICAL(&s_gate_mux);
    if (!s_gate.armed) {
        s_gate.deny_count++;
    } else if (!s_gate.auto_arm_active && now_us >= s_gate.deadline_us) {
        s_gate.armed = false;
        s_gate.auto_arm_active = false;
        s_gate.scope_mask = FG_TX_SCOPE_NONE;
        s_gate.deadline_us = 0;
        s_gate.expiry_count++;
        s_gate.disarm_count++;
        s_gate.deny_count++;
        s_gate.last_reason = "expired";
    } else if (scope_bit == FG_TX_SCOPE_NONE || (s_gate.scope_mask & scope_bit) != scope_bit) {
        s_gate.deny_count++;
    } else {
        allowed = true;
    }
    portEXIT_CRITICAL(&s_gate_mux);

    return allowed;
}

void fg_tx_gate_disarm(const char *reason)
{
    bool is_routine_stop = (reason != NULL && strcmp(reason, "stop") == 0);
    portENTER_CRITICAL(&s_gate_mux);
    if (is_routine_stop && s_gate.auto_arm_active && s_gate.armed) {
        /* Preserve lab auto-arm across routine stop/stopscan calls on private_lab. */
        portEXIT_CRITICAL(&s_gate_mux);
        return;
    }
    if (s_gate.armed) {
        s_gate.armed = false;
        s_gate.auto_arm_active = false;
        s_gate.scope_mask = FG_TX_SCOPE_NONE;
        s_gate.deadline_us = 0;
        s_gate.disarm_count++;
        s_gate.last_reason = (reason != NULL && reason[0] != '\0') ? reason : "disarmed";
    } else if (reason != NULL && reason[0] != '\0') {
        s_gate.last_reason = reason;
    }
    portEXIT_CRITICAL(&s_gate_mux);
}

void fg_tx_gate_set_cancel_cb(fg_tx_cancel_poll_fn cb, void *ctx)
{
    portENTER_CRITICAL(&s_gate_mux);
    s_cancel_cb = cb;
    s_cancel_ctx = ctx;
    portEXIT_CRITICAL(&s_gate_mux);
}

void fg_tx_gate_clear_cancel(void)
{
    portENTER_CRITICAL(&s_gate_mux);
    s_cancel_requested = false;
    s_cancel_reason = "cancelled";
    portEXIT_CRITICAL(&s_gate_mux);
}

void fg_tx_gate_request_cancel(const char *reason)
{
    const char *r = (reason != NULL && reason[0] != '\0') ? reason : "cancelled";
    portENTER_CRITICAL(&s_gate_mux);
    if (!s_cancel_requested) {
        s_gate.cancel_count++;
    }
    s_cancel_requested = true;
    s_cancel_reason = r;
    portEXIT_CRITICAL(&s_gate_mux);
}

bool fg_tx_gate_poll_active(uint32_t scope_bit, const char **reason_out)
{
    if (reason_out != NULL) {
        *reason_out = NULL;
    }
    if (fg_fault_is_rf_uncertain()) {
        fg_tx_gate_disarm("rf_uncertain");
        if (reason_out != NULL) {
            *reason_out = "rf_uncertain";
        }
        return false;
    }

    fg_tx_cancel_poll_fn cb = NULL;
    void *cb_ctx = NULL;
    bool already_cancelled = false;
    const char *creason = "cancelled";

    portENTER_CRITICAL(&s_gate_mux);
    cb = s_cancel_cb;
    cb_ctx = s_cancel_ctx;
    already_cancelled = s_cancel_requested;
    creason = s_cancel_reason ? s_cancel_reason : "cancelled";
    portEXIT_CRITICAL(&s_gate_mux);

    if (already_cancelled) {
        fg_tx_gate_disarm(creason);
        if (reason_out != NULL) {
            *reason_out = creason;
        }
        return false;
    }

    if (cb != NULL) {
        const char *poll_reason = NULL;
        if (cb(cb_ctx, &poll_reason)) {
            const char *r = (poll_reason != NULL && poll_reason[0] != '\0') ? poll_reason : "cancelled";
            fg_tx_gate_request_cancel(r);
            fg_tx_gate_disarm(r);
            if (reason_out != NULL) {
                *reason_out = r;
            }
            return false;
        }
    }

    int64_t now_us = esp_timer_get_time();
    bool allowed = false;
    const char *fail_reason = NULL;

    portENTER_CRITICAL(&s_gate_mux);
    if (!s_gate.armed) {
        fail_reason = (s_gate.last_reason != NULL && s_gate.last_reason[0] != '\0')
                          ? s_gate.last_reason
                          : "disarmed";
    } else if (!s_gate.auto_arm_active && now_us >= s_gate.deadline_us) {
        s_gate.armed = false;
        s_gate.auto_arm_active = false;
        s_gate.scope_mask = FG_TX_SCOPE_NONE;
        s_gate.deadline_us = 0;
        s_gate.expiry_count++;
        s_gate.disarm_count++;
        s_gate.last_reason = "expired";
        fail_reason = "expired";
    } else if (scope_bit == FG_TX_SCOPE_NONE || (s_gate.scope_mask & scope_bit) != scope_bit) {
        fail_reason = "wrong_scope";
    } else {
        allowed = true;
    }
    portEXIT_CRITICAL(&s_gate_mux);

    if (!allowed && reason_out != NULL) {
        *reason_out = fail_reason ? fail_reason : "disarmed";
    }
    return allowed;
}

void fg_tx_gate_get_status(fg_tx_gate_status_t *out)
{
    if (out == NULL) {
        return;
    }
    int64_t now_us = esp_timer_get_time();

    portENTER_CRITICAL(&s_gate_mux);
    if (s_gate.armed && !s_gate.auto_arm_active && now_us >= s_gate.deadline_us) {
        s_gate.armed = false;
        s_gate.auto_arm_active = false;
        s_gate.scope_mask = FG_TX_SCOPE_NONE;
        s_gate.deadline_us = 0;
        s_gate.expiry_count++;
        s_gate.disarm_count++;
        s_gate.last_reason = "expired";
    }
    memset(out, 0, sizeof(*out));
    out->build_enabled = fg_tx_gate_is_build_enabled();
    out->sdr_tx_build_enabled = fg_tx_gate_is_sdr_tx_enabled();
    out->auto_arm_built = fg_tx_gate_is_auto_arm_enabled();
    out->auto_arm_active = s_gate.armed && s_gate.auto_arm_active;
    out->armed = s_gate.armed;
    out->scope_mask = s_gate.scope_mask;
    out->session_id = s_gate.session_id;
    out->arm_count = s_gate.arm_count;
    out->disarm_count = s_gate.disarm_count;
    out->deny_count = s_gate.deny_count;
    out->expiry_count = s_gate.expiry_count;
    out->cancel_count = s_gate.cancel_count;
    if (s_gate.armed && !s_gate.auto_arm_active && s_gate.deadline_us > now_us) {
        out->remaining_ms = (uint32_t)((s_gate.deadline_us - now_us) / 1000LL);
    }
    out->last_reason = s_gate.last_reason ? s_gate.last_reason : "unknown";
    portEXIT_CRITICAL(&s_gate_mux);
}

void fg_tx_gate_save(fg_tx_gate_snapshot_t *out)
{
    if (out == NULL) {
        return;
    }
    portENTER_CRITICAL(&s_gate_mux);
    *out = s_gate;
    portEXIT_CRITICAL(&s_gate_mux);
}

void fg_tx_gate_restore(const fg_tx_gate_snapshot_t *snap)
{
    if (snap == NULL) {
        return;
    }
    portENTER_CRITICAL(&s_gate_mux);
    s_gate = *snap;
    s_cancel_requested = false;
    s_cancel_reason = "cancelled";
    portEXIT_CRITICAL(&s_gate_mux);
}

bool fg_tx_gate_parse_scope(const char *name, uint32_t *out)
{
    if (name == NULL || out == NULL) {
        return false;
    }
    if (strcmp(name, "wifi_scan") == 0) { *out = FG_TX_SCOPE_WIFI_SCAN; return true; }
    if (strcmp(name, "wifi_sta") == 0)  { *out = FG_TX_SCOPE_WIFI_STA;  return true; }
    if (strcmp(name, "ble_adv") == 0)   { *out = FG_TX_SCOPE_BLE_ADV;   return true; }
    if (strcmp(name, "sdr_tx") == 0)    { *out = FG_TX_SCOPE_SDR_TX;    return true; }
    if (strcmp(name, "ble_gatt") == 0)  { *out = FG_TX_SCOPE_BLE_GATT;  return true; }
    if (strcmp(name, "wifi_ap") == 0)   { *out = FG_TX_SCOPE_WIFI_AP;   return true; }
    if (strcmp(name, "espnow") == 0)    { *out = FG_TX_SCOPE_ESPNOW;    return true; }
    if (strcmp(name, "std_all") == 0)   { *out = FG_TX_SCOPE_STD_ALL;   return true; }
    if (strcmp(name, "all") == 0)       { *out = FG_TX_SCOPE_ALL;       return true; }
    return false;
}

const char *fg_tx_gate_scope_name(uint32_t scope_mask)
{
    if (scope_mask == FG_TX_SCOPE_NONE)      return "none";
    if (scope_mask == FG_TX_SCOPE_WIFI_SCAN) return "wifi_scan";
    if (scope_mask == FG_TX_SCOPE_WIFI_STA)  return "wifi_sta";
    if (scope_mask == FG_TX_SCOPE_BLE_ADV)   return "ble_adv";
    if (scope_mask == FG_TX_SCOPE_SDR_TX)    return "sdr_tx";
    if (scope_mask == FG_TX_SCOPE_BLE_GATT)  return "ble_gatt";
    if (scope_mask == FG_TX_SCOPE_WIFI_AP)   return "wifi_ap";
    if (scope_mask == FG_TX_SCOPE_ESPNOW)    return "espnow";
    if (scope_mask == FG_TX_SCOPE_STD_ALL)   return "std_all";
    if (scope_mask == FG_TX_SCOPE_ALL)       return "all";
    return "mixed";
}

static bool selftest_cancel_cb(void *ctx, const char **reason_out)
{
    bool *trigger = (bool *)ctx;
    if (trigger != NULL && *trigger) {
        if (reason_out != NULL) {
            *reason_out = "cancelled";
        }
        return true;
    }
    return false;
}

bool fg_tx_gate_selftest(fg_tx_gate_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));

    /* Save and restore live gate state and cancel callback so selftest leaves zero residue. */
    fg_tx_gate_snapshot_t saved;
    fg_tx_gate_save(&saved);
    portENTER_CRITICAL(&s_gate_mux);
    fg_tx_cancel_poll_fn saved_cb = s_cancel_cb;
    void *saved_ctx = s_cancel_ctx;
    memset(&s_gate, 0, sizeof(s_gate));
    s_gate.last_reason = "selftest";
    s_cancel_cb = NULL;
    s_cancel_ctx = NULL;
    s_cancel_requested = false;
    portEXIT_CRITICAL(&s_gate_mux);

    /* 1. Fresh state is disarmed and denies all scopes. */
    out->boot_disarmed_ok = !fg_tx_gate_check(FG_TX_SCOPE_WIFI_SCAN) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_WIFI_STA) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_BLE_ADV) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_SDR_TX) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_WIFI_AP) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_ESPNOW);

    /* 2. Bad arm args rejected. */
    out->bad_args_rejected =
        (gate_arm_core(FG_TX_SCOPE_NONE, 2000U, 1U, false) == ESP_ERR_INVALID_ARG) &&
        (gate_arm_core(FG_TX_SCOPE_WIFI_SCAN, 500U, 1U, false) == ESP_ERR_INVALID_ARG) &&
        (gate_arm_core(FG_TX_SCOPE_WIFI_SCAN, 70000U, 1U, false) == ESP_ERR_INVALID_ARG) &&
        (gate_arm_core(0x80U, 2000U, 1U, false) == ESP_ERR_INVALID_ARG);

    /* 3. Armed for wifi_scan allows wifi_scan only and rejects other scopes. */
    bool arm_ok = (gate_arm_core(FG_TX_SCOPE_WIFI_SCAN, 5000U, 99U, false) == ESP_OK);
    out->wrong_scope_rejected = arm_ok &&
                                fg_tx_gate_check(FG_TX_SCOPE_WIFI_SCAN) &&
                                !fg_tx_gate_check(FG_TX_SCOPE_WIFI_STA) &&
                                !fg_tx_gate_check(FG_TX_SCOPE_BLE_ADV) &&
                                !fg_tx_gate_check(FG_TX_SCOPE_SDR_TX) &&
                                !fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT) &&
                                !fg_tx_gate_check(FG_TX_SCOPE_WIFI_AP) &&
                                !fg_tx_gate_check(FG_TX_SCOPE_ESPNOW);

    /* 3b. Armed for sdr_tx allows sdr_tx only. */
    bool arm_sdr = (gate_arm_core(FG_TX_SCOPE_SDR_TX, 5000U, 99U, false) == ESP_OK);
    out->sdr_scope_ok = arm_sdr &&
                        fg_tx_gate_check(FG_TX_SCOPE_SDR_TX) &&
                        !fg_tx_gate_check(FG_TX_SCOPE_WIFI_SCAN) &&
                        !fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT);

    /* 3c. Extended RC1 scopes (ble_gatt, wifi_ap, espnow) isolate cleanly. */
    bool gatt_ok = (gate_arm_core(FG_TX_SCOPE_BLE_GATT, 5000U, 99U, false) == ESP_OK) &&
                   fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT) &&
                   !fg_tx_gate_check(FG_TX_SCOPE_WIFI_AP) &&
                   !fg_tx_gate_check(FG_TX_SCOPE_ESPNOW);
    bool ap_ok = (gate_arm_core(FG_TX_SCOPE_WIFI_AP, 5000U, 99U, false) == ESP_OK) &&
                 fg_tx_gate_check(FG_TX_SCOPE_WIFI_AP) &&
                 !fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT) &&
                 !fg_tx_gate_check(FG_TX_SCOPE_ESPNOW);
    bool en_ok = (gate_arm_core(FG_TX_SCOPE_ESPNOW, 5000U, 99U, false) == ESP_OK) &&
                 fg_tx_gate_check(FG_TX_SCOPE_ESPNOW) &&
                 !fg_tx_gate_check(FG_TX_SCOPE_WIFI_AP);
    out->ext_scopes_ok = gatt_ok && ap_ok && en_ok;

    /* 4. Mid-operation expiry auto-disarms cleanly via poll_active(). */
    const char *poll_reason = NULL;
    bool poll_before_exp = fg_tx_gate_poll_active(FG_TX_SCOPE_ESPNOW, &poll_reason);
    portENTER_CRITICAL(&s_gate_mux);
    s_gate.deadline_us = esp_timer_get_time() - 1000LL;
    portEXIT_CRITICAL(&s_gate_mux);
    bool poll_after_exp = fg_tx_gate_poll_active(FG_TX_SCOPE_ESPNOW, &poll_reason);
    out->expiry_ok = poll_before_exp && !poll_after_exp &&
                     (poll_reason != NULL && strcmp(poll_reason, "expired") == 0) &&
                     !s_gate.armed;

    /* 5. Manual disarm closes gate immediately. */
    bool arm2 = (gate_arm_core(FG_TX_SCOPE_ALL, 5000U, 100U, false) == ESP_OK);
    fg_tx_gate_disarm("selftest_manual");
    out->manual_disarm_ok = arm2 && !fg_tx_gate_check(FG_TX_SCOPE_WIFI_SCAN) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_BLE_GATT) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_WIFI_AP) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_ESPNOW) &&
                            !fg_tx_gate_check(FG_TX_SCOPE_SDR_TX);

    /* 6. Fault disarm closes gate immediately. */
    bool arm3 = (gate_arm_core(FG_TX_SCOPE_BLE_ADV, 5000U, 101U, false) == ESP_OK);
    fg_tx_gate_disarm("fault");
    out->fault_disarm_ok = arm3 && !fg_tx_gate_check(FG_TX_SCOPE_BLE_ADV);

    /* 7. Mid-operation cancel callback immediately denies and disarms. */
    bool cancel_trig = false;
    fg_tx_gate_set_cancel_cb(selftest_cancel_cb, &cancel_trig);
    bool arm4 = (gate_arm_core(FG_TX_SCOPE_BLE_GATT, 5000U, 102U, false) == ESP_OK);
    bool before_cancel = fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_GATT, &poll_reason);
    cancel_trig = true;
    bool after_cancel = fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_GATT, &poll_reason);
    out->cancel_poll_ok = arm4 && before_cancel && !after_cancel &&
                          (poll_reason != NULL && strcmp(poll_reason, "cancelled") == 0) &&
                          !s_gate.armed;

    out->ok = out->boot_disarmed_ok && out->bad_args_rejected &&
              out->wrong_scope_rejected && out->sdr_scope_ok &&
              out->ext_scopes_ok && out->expiry_ok &&
              out->manual_disarm_ok && out->fault_disarm_ok &&
              out->cancel_poll_ok;

    fg_tx_gate_restore(&saved);
    fg_tx_gate_set_cancel_cb(saved_cb, saved_ctx);
    return out->ok;
}
