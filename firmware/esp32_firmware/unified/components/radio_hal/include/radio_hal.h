/*
 * FlipperGotchi Radio OS — R2 Radio HAL exclusive RF lease interface.
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_RADIO_HAL_H_
#define FG_UNIFIED_RADIO_HAL_H_

#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Fixed ESP32-S3 MAC dump bank reservation (three 64 KiB banks, 192 KiB total). */
#define RADIO_HAL_DUMP_BANK2_ADDR  0x3fcb0000U
#define RADIO_HAL_DUMP_BANK1_ADDR  0x3fcc0000U
#define RADIO_HAL_DUMP_BANK0_ADDR  0x3fcd0000U
#define RADIO_HAL_DUMP_BANK_SIZE   0x10000U
#define RADIO_HAL_DUMP_END_ADDR    0x3fce0000U
#define RADIO_HAL_IRAM_GUARD_ADDR  0x403a0000U
#define RADIO_HAL_DRAM_GUARD_ADDR  0x3fcb0000U

typedef enum {
    RADIO_OWNER_IDLE = 0,
    RADIO_OWNER_WIFI_RX = 1,
    RADIO_OWNER_SDR_RX = 2,
    RADIO_OWNER_BLE_RX = 3,
    RADIO_OWNER_SDR_TX = 4,
} radio_owner_t;

typedef struct {
    bool bank0_ok;
    bool bank1_ok;
    bool bank2_ok;
    bool static_bounds_ok;
    bool all_ok;
} radio_guard_status_t;

typedef struct {
    radio_owner_t owner;
    uint32_t lease_id;
    uint32_t total_leases;
    uint32_t wifi_leases;
    uint32_t sdr_leases;
    uint32_t ble_leases;
    uint32_t sdr_tx_leases;
    uint32_t overlap_rejects;
    uint32_t fault_count;
    uint32_t cleanup_count;
    int64_t acquired_ms;
    int64_t last_release_ms;
    int64_t uptime_ms;
    radio_guard_status_t guard;
} radio_hal_status_t;

typedef struct {
    uintptr_t iram_end;
    uintptr_t data_end;
    uintptr_t bss_end;
    int64_t iram_margin;
    int64_t data_margin;
    int64_t bss_margin;
    uint32_t heap_int_free;
    uint32_t heap_int_min;
    uint32_t heap_int_largest;
    uint32_t heap_free;
    uint32_t heap_min;
    uint32_t psram_free;
    uint32_t stack_hwm_bytes;
    radio_guard_status_t guard;
} radio_hal_mem_t;

esp_err_t radio_hal_init(void);
const char *radio_hal_owner_name(radio_owner_t owner);

/* Acquire exclusive RF ownership. Returns ESP_ERR_INVALID_STATE if busy. */
esp_err_t radio_hal_acquire(radio_owner_t owner, uint32_t *lease_id_out, const char *reason);

/* Release exclusive RF ownership. Only the active owner may release. */
esp_err_t radio_hal_release(radio_owner_t owner, bool ok, const char *reason);

/* Seed/verify sentinels in the reserved 192 KiB S3 dump bank region. */
void radio_hal_seed_guard_canaries(bool include_bank0);
radio_guard_status_t radio_hal_check_guard(bool check_bank0);

void radio_hal_get_status(radio_hal_status_t *out);
void radio_hal_get_mem(radio_hal_mem_t *out);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_RADIO_HAL_H_ */
