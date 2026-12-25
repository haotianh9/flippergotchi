/*
 * FlipperGotchi Radio OS — Lab-only fail-closed TX safety gate.
 *
 * Boots DISARMED. Standard public-IDF lab TX operations (active Wi-Fi scan,
 * STA join, non-connectable BLE test beacon) MUST call fg_tx_gate_check(scope)
 * before transmitting. Raw SDR DAC TX and raw 802.11 injection remain
 * forbidden in every build profile.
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
#define FG_TX_SCOPE_ALL       0x7U

#define FG_TX_ARM_MIN_MS      1000U
#define FG_TX_ARM_MAX_MS      60000U

typedef struct {
    bool build_enabled;
    bool armed;
    uint32_t scope_mask;
    uint32_t session_id;
    uint32_t arm_count;
    uint32_t disarm_count;
    uint32_t deny_count;
    uint32_t expiry_count;
    uint32_t remaining_ms;
    const char *last_reason;
} fg_tx_gate_status_t;

typedef struct {
    bool ok;
    bool boot_disarmed_ok;
    bool bad_args_rejected;
    bool wrong_scope_rejected;
    bool expiry_ok;
    bool manual_disarm_ok;
    bool fault_disarm_ok;
} fg_tx_gate_selftest_t;

void fg_tx_gate_init(void);
bool fg_tx_gate_is_build_enabled(void);

esp_err_t fg_tx_gate_arm(uint32_t scope_mask, uint32_t duration_ms, uint32_t session_id);
bool fg_tx_gate_check(uint32_t scope_bit);
void fg_tx_gate_disarm(const char *reason);
void fg_tx_gate_get_status(fg_tx_gate_status_t *out);

bool fg_tx_gate_parse_scope(const char *name, uint32_t *out);
const char *fg_tx_gate_scope_name(uint32_t scope_mask);

bool fg_tx_gate_selftest(fg_tx_gate_selftest_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_TX_GATE_H_ */
