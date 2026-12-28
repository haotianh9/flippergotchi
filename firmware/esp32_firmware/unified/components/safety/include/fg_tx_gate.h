/*
 * FlipperGotchi Radio OS — Fail-closed TX safety gate.
 *
 * Boots strictly DISARMED (armed=0, scope=none) unless CONFIG_FG_LAB_TX_AUTO_ARM
 * is enabled (private_lab bench profile only). Standard public-IDF Wi-Fi/BLE
 * TX and bounded S3 SDR DAC TX MUST call fg_tx_gate_check(scope) on entry and
 * fg_tx_gate_poll_active(scope, &reason) continuously throughout their lifetime.
 * Raw 802.11 injection remains forbidden in every build profile.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_TX_GATE_H_
#define FG_UNIFIED_TX_GATE_H_

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

#define FG_TX_SCOPE_NONE      0U
#define FG_TX_SCOPE_WIFI_SCAN (1U << 0)
#define FG_TX_SCOPE_WIFI_STA  (1U << 1)
#define FG_TX_SCOPE_BLE_ADV   (1U << 2)
#define FG_TX_SCOPE_SDR_TX    (1U << 3)
#define FG_TX_SCOPE_BLE_GATT  (1U << 4)
#define FG_TX_SCOPE_WIFI_AP   (1U << 5)
#define FG_TX_SCOPE_ESPNOW    (1U << 6)
#define FG_TX_SCOPE_STD_ALL   0x77U
#define FG_TX_SCOPE_ALL       0x7FU

#define FG_TX_ARM_MIN_MS      1000U
#define FG_TX_ARM_MAX_MS      60000U

typedef bool (*fg_tx_cancel_poll_fn)(void *ctx, const char **reason_out);

typedef struct {
    bool build_enabled;
    bool sdr_tx_build_enabled;
    bool auto_arm_built;
    bool auto_arm_active;
    bool armed;
    uint32_t scope_mask;
    uint32_t session_id;
    uint32_t arm_count;
    uint32_t disarm_count;
    uint32_t deny_count;
    uint32_t expiry_count;
    uint32_t cancel_count;
    uint32_t remaining_ms;
    const char *last_reason;
} fg_tx_gate_status_t;

typedef struct {
    bool ok;
    bool boot_disarmed_ok;
    bool bad_args_rejected;
    bool wrong_scope_rejected;
    bool sdr_scope_ok;
    bool ext_scopes_ok;
    bool expiry_ok;
    bool manual_disarm_ok;
    bool fault_disarm_ok;
    bool cancel_poll_ok;
} fg_tx_gate_selftest_t;

typedef struct {
    bool armed;
    bool auto_arm_active;
    uint32_t scope_mask;
    uint32_t session_id;
    int64_t deadline_us;
    uint32_t arm_count;
    uint32_t disarm_count;
    uint32_t deny_count;
    uint32_t expiry_count;
    uint32_t cancel_count;
    const char *last_reason;
} fg_tx_gate_snapshot_t;

void fg_tx_gate_init(void);
bool fg_tx_gate_is_build_enabled(void);
bool fg_tx_gate_is_sdr_tx_enabled(void);
bool fg_tx_gate_is_auto_arm_enabled(void);
bool fg_tx_gate_is_armed(void);

esp_err_t fg_tx_gate_arm(uint32_t scope_mask, uint32_t duration_ms, uint32_t session_id);
esp_err_t fg_tx_gate_set_lab_auto(uint32_t session_id);
bool fg_tx_gate_check(uint32_t scope_bit);
void fg_tx_gate_disarm(const char *reason);

/* Continuous operation-lifetime authorization + cancellation polling. */
void fg_tx_gate_set_cancel_cb(fg_tx_cancel_poll_fn cb, void *ctx);
void fg_tx_gate_clear_cancel(void);
void fg_tx_gate_request_cancel(const char *reason);
bool fg_tx_gate_poll_active(uint32_t scope_bit, const char **reason_out);

void fg_tx_gate_get_status(fg_tx_gate_status_t *out);
void fg_tx_gate_save(fg_tx_gate_snapshot_t *out);
void fg_tx_gate_restore(const fg_tx_gate_snapshot_t *snap);

bool fg_tx_gate_parse_scope(const char *name, uint32_t *out);
const char *fg_tx_gate_scope_name(uint32_t scope_mask);

bool fg_tx_gate_selftest(fg_tx_gate_selftest_t *out);
/* Internal selftest helper used by fg_fault_selftest() inside save/restore (zero RF). */
esp_err_t fg_tx_gate_selftest_arm(uint32_t scope_mask, uint32_t duration_ms);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_TX_GATE_H_ */
