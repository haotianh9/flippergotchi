/*
 * FlipperGotchi Radio OS — R2 exclusive RF lease state machine & SRAM guard.
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "radio_hal.h"

#include <string.h>
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_psram.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

static const char *TAG = "radio_hal";

/* Linker symbols defined by ESP-IDF's ESP32-S3 memory layout. */
extern char _iram_end[];
extern char _data_end[];
extern char _bss_end[];

#define CANARY_WORDS 16U
#define CANARY_TAIL_OFFSET (RADIO_HAL_DUMP_BANK_SIZE - (CANARY_WORDS * sizeof(uint32_t)))

static SemaphoreHandle_t s_lock;
static StaticSemaphore_t s_lock_buf;
static radio_owner_t s_owner = RADIO_OWNER_IDLE;
static uint32_t s_lease_id;
static uint32_t s_total_leases;
static uint32_t s_wifi_leases;
static uint32_t s_sdr_leases;
static uint32_t s_ble_leases;
static uint32_t s_sdr_tx_leases;
static uint32_t s_overlap_rejects;
static uint32_t s_fault_count;
static uint32_t s_cleanup_count;
static int64_t s_acquired_ms;
static int64_t s_last_release_ms;
static bool s_bank0_seeded;
static bool s_banks12_seeded;

static uint32_t canary_word(uint32_t bank_addr, uint32_t idx)
{
    return 0x5A3C0000U ^ ((bank_addr >> 16) << 8) ^ (idx * 0x11U) ^ 0xA5U;
}

static void write_bank_canary(uint32_t bank_addr)
{
    volatile uint32_t *head = (volatile uint32_t *)bank_addr;
    volatile uint32_t *tail = (volatile uint32_t *)(bank_addr + CANARY_TAIL_OFFSET);
    for (uint32_t i = 0; i < CANARY_WORDS; i++) {
        head[i] = canary_word(bank_addr, i);
        tail[i] = canary_word(bank_addr, i + 0x40U);
    }
}

static bool check_bank_canary(uint32_t bank_addr)
{
    volatile uint32_t *head = (volatile uint32_t *)bank_addr;
    volatile uint32_t *tail = (volatile uint32_t *)(bank_addr + CANARY_TAIL_OFFSET);
    for (uint32_t i = 0; i < CANARY_WORDS; i++) {
        if (head[i] != canary_word(bank_addr, i)) {
            return false;
        }
        if (tail[i] != canary_word(bank_addr, i + 0x40U)) {
            return false;
        }
    }
    return true;
}

static bool static_bounds_valid(void)
{
    uintptr_t iram = (uintptr_t)_iram_end;
    uintptr_t data = (uintptr_t)_data_end;
    uintptr_t bss = (uintptr_t)_bss_end;
    return (iram <= RADIO_HAL_IRAM_GUARD_ADDR) &&
           (data <= RADIO_HAL_DRAM_GUARD_ADDR) &&
           (bss <= RADIO_HAL_DRAM_GUARD_ADDR);
}

esp_err_t radio_hal_init(void)
{
    if (s_lock == NULL) {
        s_lock = xSemaphoreCreateMutexStatic(&s_lock_buf);
    }
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_owner = RADIO_OWNER_IDLE;
    s_lease_id = 0;
    s_total_leases = 0;
    s_wifi_leases = 0;
    s_sdr_leases = 0;
    s_ble_leases = 0;
    s_sdr_tx_leases = 0;
    s_overlap_rejects = 0;
    s_fault_count = 0;
    s_cleanup_count = 0;
    s_acquired_ms = 0;
    s_last_release_ms = 0;
    s_bank0_seeded = false;
    s_banks12_seeded = false;
    xSemaphoreGive(s_lock);

    if (!static_bounds_valid()) {
        ESP_LOGE(TAG, "static bounds violated: iram=%p data=%p bss=%p",
                 (void *)_iram_end, (void *)_data_end, (void *)_bss_end);
        return ESP_ERR_INVALID_STATE;
    }

    radio_hal_seed_guard_canaries(true);
    return ESP_OK;
}

const char *radio_hal_owner_name(radio_owner_t owner)
{
    switch (owner) {
    case RADIO_OWNER_IDLE:
        return "IDLE";
    case RADIO_OWNER_WIFI_RX:
        return "WIFI_RX";
    case RADIO_OWNER_SDR_RX:
        return "SDR_RX";
    case RADIO_OWNER_BLE_RX:
        return "BLE_RX";
    case RADIO_OWNER_SDR_TX:
        return "SDR_TX";
    default:
        return "UNKNOWN";
    }
}

void radio_hal_seed_guard_canaries(bool include_bank0)
{
    if (!static_bounds_valid()) {
        return;
    }
    write_bank_canary(RADIO_HAL_DUMP_BANK2_ADDR);
    write_bank_canary(RADIO_HAL_DUMP_BANK1_ADDR);
    s_banks12_seeded = true;
    if (include_bank0) {
        write_bank_canary(RADIO_HAL_DUMP_BANK0_ADDR);
        s_bank0_seeded = true;
    }
}

radio_guard_status_t radio_hal_check_guard(bool check_bank0)
{
    radio_guard_status_t st = {0};
    st.static_bounds_ok = static_bounds_valid();
    if (!st.static_bounds_ok || !s_banks12_seeded) {
        st.all_ok = false;
        return st;
    }
    st.bank2_ok = check_bank_canary(RADIO_HAL_DUMP_BANK2_ADDR);
    st.bank1_ok = check_bank_canary(RADIO_HAL_DUMP_BANK1_ADDR);
    st.bank0_ok = (!check_bank0 || !s_bank0_seeded) ? true : check_bank_canary(RADIO_HAL_DUMP_BANK0_ADDR);
    st.all_ok = st.static_bounds_ok && st.bank2_ok && st.bank1_ok && st.bank0_ok;
    return st;
}

esp_err_t radio_hal_acquire(radio_owner_t owner, uint32_t *lease_id_out, const char *reason)
{
    if (owner != RADIO_OWNER_WIFI_RX && owner != RADIO_OWNER_SDR_RX &&
        owner != RADIO_OWNER_BLE_RX && owner != RADIO_OWNER_SDR_TX) {
        return ESP_ERR_INVALID_ARG;
    }
    if (s_lock == NULL) {
        return ESP_ERR_INVALID_STATE;
    }

    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (s_owner != RADIO_OWNER_IDLE) {
        s_overlap_rejects++;
        radio_owner_t cur = s_owner;
        xSemaphoreGive(s_lock);
        ESP_LOGW(TAG, "reject acquire %s (%s): held by %s",
                 radio_hal_owner_name(owner), reason ? reason : "-", radio_hal_owner_name(cur));
        return ESP_ERR_INVALID_STATE;
    }

    s_owner = owner;
    s_lease_id++;
    s_total_leases++;
    if (owner == RADIO_OWNER_WIFI_RX) {
        s_wifi_leases++;
    } else if (owner == RADIO_OWNER_SDR_RX) {
        s_sdr_leases++;
    } else if (owner == RADIO_OWNER_BLE_RX) {
        s_ble_leases++;
    } else {
        s_sdr_tx_leases++;
    }
    s_acquired_ms = esp_timer_get_time() / 1000;
    if (lease_id_out != NULL) {
        *lease_id_out = s_lease_id;
    }
    xSemaphoreGive(s_lock);
    return ESP_OK;
}

esp_err_t radio_hal_release(radio_owner_t owner, bool ok, const char *reason)
{
    if (s_lock == NULL) {
        return ESP_ERR_INVALID_STATE;
    }

    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (s_owner != owner) {
        s_fault_count++;
        radio_owner_t cur = s_owner;
        xSemaphoreGive(s_lock);
        ESP_LOGE(TAG, "reject release %s (%s): held by %s",
                 radio_hal_owner_name(owner), reason ? reason : "-", radio_hal_owner_name(cur));
        return ESP_ERR_INVALID_STATE;
    }

    if (!ok) {
        s_fault_count++;
        ESP_LOGW(TAG, "fault release %s lease=%lu (%s)",
                 radio_hal_owner_name(owner), (unsigned long)s_lease_id, reason ? reason : "-");
    }
    s_cleanup_count++;
    s_owner = RADIO_OWNER_IDLE;
    s_last_release_ms = esp_timer_get_time() / 1000;
    xSemaphoreGive(s_lock);
    return ESP_OK;
}

void radio_hal_get_status(radio_hal_status_t *out)
{
    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    if (s_lock != NULL) {
        xSemaphoreTake(s_lock, portMAX_DELAY);
        out->owner = s_owner;
        out->lease_id = s_lease_id;
        out->total_leases = s_total_leases;
        out->wifi_leases = s_wifi_leases;
        out->sdr_leases = s_sdr_leases;
        out->ble_leases = s_ble_leases;
        out->sdr_tx_leases = s_sdr_tx_leases;
        out->overlap_rejects = s_overlap_rejects;
        out->fault_count = s_fault_count;
        out->cleanup_count = s_cleanup_count;
        out->acquired_ms = s_acquired_ms;
        out->last_release_ms = s_last_release_ms;
        xSemaphoreGive(s_lock);
    }
    out->uptime_ms = esp_timer_get_time() / 1000;
    out->guard = radio_hal_check_guard(true);
}

void radio_hal_get_mem(radio_hal_mem_t *out)
{
    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    out->iram_end = (uintptr_t)_iram_end;
    out->data_end = (uintptr_t)_data_end;
    out->bss_end = (uintptr_t)_bss_end;
    out->iram_margin = (int64_t)RADIO_HAL_IRAM_GUARD_ADDR - (int64_t)out->iram_end;
    out->data_margin = (int64_t)RADIO_HAL_DRAM_GUARD_ADDR - (int64_t)out->data_end;
    out->bss_margin = (int64_t)RADIO_HAL_DRAM_GUARD_ADDR - (int64_t)out->bss_end;
    out->heap_int_free = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    out->heap_int_min = (uint32_t)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    out->heap_int_largest = (uint32_t)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    out->heap_free = (uint32_t)esp_get_free_heap_size();
    out->heap_min = (uint32_t)esp_get_minimum_free_heap_size();
#if CONFIG_SPIRAM
    out->psram_free = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_SPIRAM);
#else
    out->psram_free = 0U;
#endif
    /* FreeRTOS stack high-water mark is returned in bytes on ESP-IDF. */
    out->stack_hwm_bytes = (uint32_t)uxTaskGetStackHighWaterMark(NULL);
    out->guard = radio_hal_check_guard(true);
}
