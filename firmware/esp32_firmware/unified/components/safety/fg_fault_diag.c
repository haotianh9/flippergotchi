/*
 * FlipperGotchi Radio OS — RC1-2 bounded TWDT supervision, RTC_NOINIT_ATTR
 * fault-stage diagnostics, fail-closed rf_uncertain lockout, and zero-RF
 * fault-injection selftest.
 *
 * Keeps crash diagnostics in CRC32-guarded RTC_NOINIT_ATTR (0 B DRAM .bss) so
 * internal DRAM margin stays >= 57,000 B while post-TWDT/panic boot diagnostics
 * survive reboot cleanly.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "fg_fault_diag.h"

#include <stddef.h>
#include <string.h>
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_private/panic_internal.h"
#include "esp_rom_crc.h"
#include "esp_rom_sys.h"
#include "esp_task_wdt.h"
#include "esp_timer.h"
#include "fg_tx_gate.h"
#include "freertos/FreeRTOS.h"
#include "freertos/portmacro.h"
#include "freertos/task.h"
#ifdef __XTENSA__
#include "xtensa_context.h"
#endif

#define FG_RTC_DIAG_MAGIC     0x46474432U /* "FGD2" */
#define FG_RTC_DIAG_VERSION   1U
#define FG_RTC_PANIC_MAGIC    0x46475032U /* "FGP2" */
#define FG_RTC_PANIC_VERSION  2U
#define FG_WAIT_SLICE_MS      20U

typedef struct {
    uint32_t magic;
    uint16_t version;
    uint8_t  service_id;
    uint8_t  stage_id;
    uint8_t  rf_owner;
    uint8_t  tx_armed;
    uint8_t  rf_uncertain;
    uint8_t  reserved;
    uint32_t lease_id;
    uint32_t stage_ts_ms;
    uint32_t boot_id;
    uint32_t crc32;
} fg_rtc_stage_rec_t;

typedef struct {
    uint32_t magic;
    uint16_t version;
    uint8_t  core;
    uint8_t  exception;
    uint8_t  pseudo_excause;
    uint8_t  is_abort;
    uint16_t reserved;
    uint32_t panic_seen;
    uint32_t exccause;
    uint32_t pc;
    uint32_t excvaddr;
    uint32_t a0;
    uint32_t a1;
    uint32_t epc1;
    uint32_t other_pc;
    uint32_t tcb;
    uint32_t tcb_top;
    uint32_t tcb_stack;
    uint32_t tcb_end;
    uint32_t tcb_prio;
    uint32_t tcb_core;
    uint32_t tcb_w4c;
    uint32_t tcb_prev;
    uint32_t task_pc;
    uint32_t task_a0;
    uint32_t task_a1;
    uint32_t p2_pc;
    uint32_t p2_exc;
    uint32_t p2_vaddr;
    char     tcb_name[16];
    uint32_t boot_id;
    uint32_t crc32;
} fg_rtc_panic_rec_t;

/* Kept in RTC SLOW NOINIT memory (zero internal DRAM .bss footprint). */
static RTC_NOINIT_ATTR fg_rtc_stage_rec_t s_rtc_live;
static RTC_NOINIT_ATTR fg_rtc_stage_rec_t s_rtc_prev_fault;
static RTC_NOINIT_ATTR fg_rtc_panic_rec_t s_rtc_panic_live;
static RTC_NOINIT_ATTR fg_rtc_panic_rec_t s_rtc_prev_panic;

static portMUX_TYPE s_diag_mux = portMUX_INITIALIZER_UNLOCKED;
static TaskHandle_t s_wdt_task = NULL;
static uint32_t s_boot_id = 0U;
static uint32_t s_teardown_faults = 0U;
static uint32_t s_extra_fault_count = 0U;
static uint8_t s_svc_id = (uint8_t)FG_SVC_IDLE;
static uint8_t s_stage_id = (uint8_t)FG_STAGE_IDLE;
static uint8_t s_rom_rst0 = 0U;
static uint8_t s_rom_rst1 = 0U;
static bool s_rf_uncertain = false;
static bool s_prev_fault_valid = false;
static bool s_prev_panic_valid = false;
static bool s_wdt_subscribed = false;

static const char * const k_svc_names[FG_SVC_COUNT] = {
    "idle",
    "wifi_rx",
    "wifi_csi",
    "wifi_active",
    "wifi_join",
    "wifi_ap",
    "espnow",
    "ble_rx",
    "ble_adv",
    "gatt_srv",
    "gatt_cli",
    "sdr_rx",
    "sdr_tx",
    "lte_rx",
    "nr_rx",
    "sched",
    "selftest",
};

static const char * const k_stage_names[FG_STAGE_COUNT] = {
    "idle",
    "wifi_init",
    "wifi_start",
    "wifi_run",
    "wifi_stop",
    "wifi_deinit",
    "csi_open",
    "csi_start",
    "csi_dwell",
    "csi_stop",
    "csi_close",
    "sta_dhcp",
    "sta_tcp",
    "sta_exch",
    "ble_init",
    "ble_sync",
    "ble_run",
    "ble_disc_cancel",
    "ble_adv_stop",
    "ble_conn_cancel",
    "ble_term",
    "ble_stop",
    "ble_deinit",
    "gatt_srv",
    "gatt_cli",
    "gatt_cli_scan",
    "sdr_run",
    "sdr_tx",
    "cell_scan",
    "sched_step",
    "selftest",
};

static uint32_t rtc_rec_crc(const fg_rtc_stage_rec_t *rec)
{
    return esp_rom_crc32_le(0U, (const uint8_t *)rec, offsetof(fg_rtc_stage_rec_t, crc32));
}

static bool rtc_rec_valid(const fg_rtc_stage_rec_t *rec)
{
    if (rec == NULL) {
        return false;
    }
    if (rec->magic != FG_RTC_DIAG_MAGIC || rec->version != FG_RTC_DIAG_VERSION) {
        return false;
    }
    if (rec->service_id >= (uint8_t)FG_SVC_COUNT || rec->stage_id >= (uint8_t)FG_STAGE_COUNT) {
        return false;
    }
    return (rtc_rec_crc(rec) == rec->crc32);
}

static void rtc_rec_stamp(fg_rtc_stage_rec_t *rec)
{
    rec->magic = FG_RTC_DIAG_MAGIC;
    rec->version = FG_RTC_DIAG_VERSION;
    rec->crc32 = rtc_rec_crc(rec);
}

static bool IRAM_ATTR panic_ptr_sane(const void *p)
{
    uintptr_t a = (uintptr_t)p;
    return (a >= 0x3fc80000U && a < 0x3fcf0000U && ((a & 3U) == 0U));
}

static uint32_t IRAM_ATTR rtc_panic_crc(const fg_rtc_panic_rec_t *rec)
{
    return esp_rom_crc32_le(0U, (const uint8_t *)rec, offsetof(fg_rtc_panic_rec_t, crc32));
}

static bool IRAM_ATTR rtc_panic_valid(const fg_rtc_panic_rec_t *rec)
{
    if (rec == NULL) {
        return false;
    }
    if (rec->magic != FG_RTC_PANIC_MAGIC || rec->version != FG_RTC_PANIC_VERSION) {
        return false;
    }
    return (rtc_panic_crc(rec) == rec->crc32);
}

static void IRAM_ATTR rtc_panic_stamp(fg_rtc_panic_rec_t *rec)
{
    rec->magic = FG_RTC_PANIC_MAGIC;
    rec->version = FG_RTC_PANIC_VERSION;
    rec->crc32 = rtc_panic_crc(rec);
}

extern void __real_esp_panic_handler(panic_info_t *info);
extern void * volatile pxCurrentTCBs[];

/* IRAM panic hook: snapshots exact exception PC/EXCCAUSE/EXCVADDR/A0 and TCB
 * metadata into CRC32-guarded RTC_NOINIT storage (0 B DRAM .bss) before
 * chaining to ESP-IDF. */
void IRAM_ATTR __wrap_esp_panic_handler(panic_info_t *info)
{
    if (rtc_panic_valid(&s_rtc_panic_live) && s_rtc_panic_live.panic_seen > 0U) {
        /* Preserve original faulting context if panic handler re-enters; record 2nd fault too. */
        if (s_rtc_panic_live.panic_seen == 1U && info != NULL) {
            s_rtc_panic_live.p2_pc = (uint32_t)(uintptr_t)info->addr;
#ifdef __XTENSA__
            if (panic_ptr_sane(info->frame)) {
                const XtExcFrame *f2 = (const XtExcFrame *)info->frame;
                s_rtc_panic_live.p2_pc = (uint32_t)f2->pc;
                s_rtc_panic_live.p2_exc = (uint32_t)f2->exccause;
                s_rtc_panic_live.p2_vaddr = (uint32_t)f2->excvaddr;
            }
#endif
        }
        s_rtc_panic_live.panic_seen++;
        rtc_panic_stamp(&s_rtc_panic_live);
    } else {
        uint8_t *z = (uint8_t *)&s_rtc_panic_live;
        for (size_t i = 0U; i < sizeof(s_rtc_panic_live); i++) {
            z[i] = 0U;
        }
        s_rtc_panic_live.is_abort = g_panic_abort ? 1U : 0U;
        s_rtc_panic_live.panic_seen = 1U;
        s_rtc_panic_live.boot_id = s_boot_id;
        if (info != NULL) {
            int core = (info->core == 1) ? 1 : 0;
            s_rtc_panic_live.core = (uint8_t)(info->core & 0xFF);
            s_rtc_panic_live.exception = (uint8_t)info->exception;
            s_rtc_panic_live.pseudo_excause = info->pseudo_excause ? 1U : 0U;
            s_rtc_panic_live.pc = (uint32_t)(uintptr_t)info->addr;
#ifdef __XTENSA__
            if (panic_ptr_sane(info->frame)) {
                const XtExcFrame *f = (const XtExcFrame *)info->frame;
                s_rtc_panic_live.exccause = (uint32_t)f->exccause;
                s_rtc_panic_live.pc = (uint32_t)f->pc;
                s_rtc_panic_live.excvaddr = (uint32_t)f->excvaddr;
                s_rtc_panic_live.a0 = (uint32_t)f->a0;
                s_rtc_panic_live.a1 = (uint32_t)f->a1;
            }
            uint32_t epc1 = 0U;
            __asm__ volatile("rsr.epc1 %0" : "=a"(epc1));
            s_rtc_panic_live.epc1 = epc1;
#if !CONFIG_ESP_SYSTEM_SINGLE_CORE_MODE
            int other = (core == 0) ? 1 : 0;
            if (panic_ptr_sane(g_exc_frames[other])) {
                const XtExcFrame *of = (const XtExcFrame *)g_exc_frames[other];
                s_rtc_panic_live.other_pc = (uint32_t)of->pc;
            }
#endif
            void *tcb = pxCurrentTCBs[core];
            s_rtc_panic_live.tcb = (uint32_t)(uintptr_t)tcb;
            if (panic_ptr_sane(tcb)) {
                const uint8_t *tb = (const uint8_t *)tcb;
                uint32_t tcb_top = *(const uint32_t *)(tb + 0x00U);
                s_rtc_panic_live.tcb_top = tcb_top;
                s_rtc_panic_live.tcb_prio = *(const uint32_t *)(tb + 0x2cU);
                s_rtc_panic_live.tcb_stack = *(const uint32_t *)(tb + 0x30U);
                s_rtc_panic_live.tcb_core = *(const uint32_t *)(tb + 0x44U);
                s_rtc_panic_live.tcb_end = *(const uint32_t *)(tb + 0x48U);
                s_rtc_panic_live.tcb_w4c = *(const uint32_t *)(tb + 0x4cU);
                if (panic_ptr_sane(tb - 4U)) {
                    s_rtc_panic_live.tcb_prev = *(const uint32_t *)(tb - 4U);
                }
                for (size_t i = 0U; i < 15U; i++) {
                    uint8_t c = tb[0x34U + i];
                    if (c == 0U) {
                        break;
                    }
                    s_rtc_panic_live.tcb_name[i] = (c >= 32U && c <= 126U) ? (char)c : '?';
                }
                if (panic_ptr_sane((const void *)(uintptr_t)tcb_top)) {
                    const XtExcFrame *tf = (const XtExcFrame *)(uintptr_t)tcb_top;
                    s_rtc_panic_live.task_pc = (uint32_t)tf->pc;
                    s_rtc_panic_live.task_a0 = (uint32_t)tf->a0;
                    s_rtc_panic_live.task_a1 = (uint32_t)tf->a1;
                }
            }
#endif
        }
        rtc_panic_stamp(&s_rtc_panic_live);
    }
    __real_esp_panic_handler(info);
}

static bool is_crash_reset_reason(esp_reset_reason_t r)
{
    return (r == ESP_RST_PANIC || r == ESP_RST_INT_WDT ||
            r == ESP_RST_TASK_WDT || r == ESP_RST_WDT ||
            r == ESP_RST_BROWNOUT);
}

const char *fg_fault_svc_name(fg_svc_id_t svc)
{
    if ((uint32_t)svc < (uint32_t)FG_SVC_COUNT) {
        return k_svc_names[svc];
    }
    return "unknown";
}

const char *fg_fault_stage_name(fg_stage_id_t stage)
{
    if ((uint32_t)stage < (uint32_t)FG_STAGE_COUNT) {
        return k_stage_names[stage];
    }
    return "unknown";
}

void fg_fault_diag_init(uint32_t boot_id, esp_reset_reason_t reset_reason)
{
    uint8_t rst0 = (uint8_t)esp_rom_get_reset_reason(0);
    uint8_t rst1 = (uint8_t)esp_rom_get_reset_reason(1);
    portENTER_CRITICAL(&s_diag_mux);
    s_boot_id = boot_id;
    s_rom_rst0 = rst0;
    s_rom_rst1 = rst1;
    s_teardown_faults = 0U;
    s_extra_fault_count = 0U;
    s_svc_id = (uint8_t)FG_SVC_IDLE;
    s_stage_id = (uint8_t)FG_STAGE_IDLE;
    s_rf_uncertain = false;

    if (reset_reason == ESP_RST_POWERON) {
        memset(&s_rtc_prev_fault, 0, sizeof(s_rtc_prev_fault));
        s_prev_fault_valid = false;
        memset(&s_rtc_prev_panic, 0, sizeof(s_rtc_prev_panic));
        s_prev_panic_valid = false;
    } else {
        if (is_crash_reset_reason(reset_reason) && rtc_rec_valid(&s_rtc_live)) {
            s_rtc_prev_fault = s_rtc_live;
            rtc_rec_stamp(&s_rtc_prev_fault);
            s_prev_fault_valid = true;
        } else if (rtc_rec_valid(&s_rtc_prev_fault)) {
            s_prev_fault_valid = true;
        } else {
            memset(&s_rtc_prev_fault, 0, sizeof(s_rtc_prev_fault));
            s_prev_fault_valid = false;
        }

        if (rtc_panic_valid(&s_rtc_panic_live) && s_rtc_panic_live.panic_seen != 0U) {
            s_rtc_prev_panic = s_rtc_panic_live;
            rtc_panic_stamp(&s_rtc_prev_panic);
            s_prev_panic_valid = true;
        } else if (is_crash_reset_reason(reset_reason)) {
            /* New crash reset without entering esp_panic_handler: clear stale panic record. */
            memset(&s_rtc_prev_panic, 0, sizeof(s_rtc_prev_panic));
            s_prev_panic_valid = false;
        } else if (rtc_panic_valid(&s_rtc_prev_panic) && s_rtc_prev_panic.panic_seen != 0U) {
            s_prev_panic_valid = true;
        } else {
            memset(&s_rtc_prev_panic, 0, sizeof(s_rtc_prev_panic));
            s_prev_panic_valid = false;
        }
    }

    memset(&s_rtc_panic_live, 0, sizeof(s_rtc_panic_live));
    memset(&s_rtc_live, 0, sizeof(s_rtc_live));
    s_rtc_live.service_id = (uint8_t)FG_SVC_IDLE;
    s_rtc_live.stage_id = (uint8_t)FG_STAGE_IDLE;
    s_rtc_live.rf_owner = (uint8_t)RADIO_OWNER_IDLE;
    s_rtc_live.tx_armed = 0U;
    s_rtc_live.rf_uncertain = 0U;
    s_rtc_live.lease_id = 0U;
    s_rtc_live.stage_ts_ms = (uint32_t)(esp_timer_get_time() / 1000LL);
    s_rtc_live.boot_id = boot_id;
    rtc_rec_stamp(&s_rtc_live);
    portEXIT_CRITICAL(&s_diag_mux);
}

esp_err_t fg_wdt_subscribe_self(void)
{
    esp_err_t err = esp_task_wdt_add(NULL);
    if (err == ESP_OK || err == ESP_ERR_INVALID_STATE) {
        portENTER_CRITICAL(&s_diag_mux);
        s_wdt_task = xTaskGetCurrentTaskHandle();
        s_wdt_subscribed = true;
        portEXIT_CRITICAL(&s_diag_mux);
        (void)esp_task_wdt_reset();
        return ESP_OK;
    }
    return err;
}

bool fg_wdt_is_subscribed(void)
{
    bool sub = false;
    TaskHandle_t task = NULL;
    portENTER_CRITICAL(&s_diag_mux);
    sub = s_wdt_subscribed;
    task = s_wdt_task;
    portEXIT_CRITICAL(&s_diag_mux);
    if (!sub || task == NULL) {
        return false;
    }
    return (esp_task_wdt_status(task) == ESP_OK);
}

void fg_wdt_feed(void)
{
    bool do_feed = false;
    portENTER_CRITICAL(&s_diag_mux);
    if (s_wdt_subscribed && s_wdt_task != NULL && xTaskGetCurrentTaskHandle() == s_wdt_task) {
        do_feed = true;
    }
    portEXIT_CRITICAL(&s_diag_mux);
    if (do_feed) {
        (void)esp_task_wdt_reset();
    }
}

void fg_fault_set_stage(fg_svc_id_t svc, fg_stage_id_t stage, uint32_t lease_id,
                        uint8_t rf_owner, bool tx_armed)
{
    if ((uint32_t)svc >= (uint32_t)FG_SVC_COUNT) {
        svc = FG_SVC_IDLE;
    }
    if ((uint32_t)stage >= (uint32_t)FG_STAGE_COUNT) {
        stage = FG_STAGE_IDLE;
    }
    uint32_t now_ms = (uint32_t)(esp_timer_get_time() / 1000LL);
    portENTER_CRITICAL(&s_diag_mux);
    s_svc_id = (uint8_t)svc;
    s_stage_id = (uint8_t)stage;
    s_rtc_live.service_id = (uint8_t)svc;
    s_rtc_live.stage_id = (uint8_t)stage;
    s_rtc_live.rf_owner = rf_owner;
    s_rtc_live.tx_armed = tx_armed ? 1U : 0U;
    s_rtc_live.rf_uncertain = s_rf_uncertain ? 1U : 0U;
    s_rtc_live.lease_id = lease_id;
    s_rtc_live.stage_ts_ms = now_ms;
    s_rtc_live.boot_id = s_boot_id;
    rtc_rec_stamp(&s_rtc_live);
    portEXIT_CRITICAL(&s_diag_mux);
}

void fg_fault_set_idle(void)
{
    if (fg_fault_is_rf_uncertain()) {
        /* Preserve the faulting service/stage in RTC diagnostics while locked out. */
        return;
    }
    fg_fault_set_stage(FG_SVC_IDLE, FG_STAGE_IDLE, 0U, (uint8_t)RADIO_OWNER_IDLE,
                       fg_tx_gate_is_armed());
}

void fg_fault_mark_rf_uncertain(fg_svc_id_t svc, fg_stage_id_t stage,
                                uint32_t lease_id, const char *detail,
                                bool increment_extra_fault)
{
    uint32_t now_ms = (uint32_t)(esp_timer_get_time() / 1000LL);
    if ((uint32_t)svc >= (uint32_t)FG_SVC_COUNT) {
        svc = FG_SVC_IDLE;
    }
    if ((uint32_t)stage >= (uint32_t)FG_STAGE_COUNT) {
        stage = FG_STAGE_IDLE;
    }
    portENTER_CRITICAL(&s_diag_mux);
    s_rf_uncertain = true;
    s_teardown_faults++;
    if (increment_extra_fault) {
        s_extra_fault_count++;
    }
    s_svc_id = (uint8_t)svc;
    s_stage_id = (uint8_t)stage;
    s_rtc_live.service_id = (uint8_t)svc;
    s_rtc_live.stage_id = (uint8_t)stage;
    s_rtc_live.rf_uncertain = 1U;
    s_rtc_live.tx_armed = 0U;
    s_rtc_live.lease_id = lease_id;
    s_rtc_live.stage_ts_ms = now_ms;
    s_rtc_live.boot_id = s_boot_id;
    rtc_rec_stamp(&s_rtc_live);
    portEXIT_CRITICAL(&s_diag_mux);

    /* Immediately disarm TX fail-closed (even on private_lab auto_arm). */
    fg_tx_gate_disarm("teardown_fault");
    ESP_LOGE("fg_fault", "rf_uncertain=1 svc=%s stage=%s lease=%" PRIu32 " detail=%s",
             fg_fault_svc_name(svc), fg_fault_stage_name(stage),
             lease_id, detail ? detail : "-");
}

bool fg_fault_is_rf_uncertain(void)
{
    bool unc = false;
    portENTER_CRITICAL(&s_diag_mux);
    unc = s_rf_uncertain;
    portEXIT_CRITICAL(&s_diag_mux);
    return unc;
}

esp_err_t fg_fault_check_rf_admission(const char **step_out)
{
    if (fg_fault_is_rf_uncertain()) {
        if (step_out != NULL) {
            *step_out = "rf_uncertain";
        }
        return ESP_ERR_INVALID_STATE;
    }
    return ESP_OK;
}

esp_err_t fg_fault_wait_sem_bounded(SemaphoreHandle_t sem, uint32_t timeout_ms,
                                    const char **step_out)
{
    if (sem == NULL) {
        if (step_out != NULL) {
            *step_out = "invalid_arg";
        }
        return ESP_ERR_INVALID_ARG;
    }
    int64_t deadline = esp_timer_get_time() + (int64_t)timeout_ms * 1000LL;
    for (;;) {
        fg_wdt_feed();
        int64_t now = esp_timer_get_time();
        int64_t rem_ms = (deadline - now) / 1000LL;
        if (rem_ms <= 0) {
            if (xSemaphoreTake(sem, 0) == pdTRUE) {
                if (step_out != NULL) {
                    *step_out = "ok";
                }
                return ESP_OK;
            }
            if (step_out != NULL) {
                *step_out = "timeout";
            }
            return ESP_ERR_TIMEOUT;
        }
        uint32_t slice = (rem_ms > (int64_t)FG_WAIT_SLICE_MS) ? FG_WAIT_SLICE_MS : (uint32_t)rem_ms;
        if (xSemaphoreTake(sem, pdMS_TO_TICKS(slice)) == pdTRUE) {
            if (step_out != NULL) {
                *step_out = "ok";
            }
            return ESP_OK;
        }
    }
}

void fg_fault_get_status(fg_fault_diag_status_t *out)
{
    if (out == NULL) {
        return;
    }
    memset(out, 0, sizeof(*out));
    portENTER_CRITICAL(&s_diag_mux);
    out->service = fg_fault_svc_name((fg_svc_id_t)s_svc_id);
    out->stage = fg_fault_stage_name((fg_stage_id_t)s_stage_id);
    out->rf_uncertain = s_rf_uncertain;
    out->teardown_faults = s_teardown_faults;
    out->extra_fault_count = s_extra_fault_count;
    out->stage_ts_ms = s_rtc_live.stage_ts_ms;
    out->rom_rst0 = s_rom_rst0;
    out->rom_rst1 = s_rom_rst1;
    out->prev_fault_valid = s_prev_fault_valid;
    if (s_prev_fault_valid && rtc_rec_valid(&s_rtc_prev_fault)) {
        out->prev_fault_svc = fg_fault_svc_name((fg_svc_id_t)s_rtc_prev_fault.service_id);
        out->prev_fault_stage = fg_fault_stage_name((fg_stage_id_t)s_rtc_prev_fault.stage_id);
        out->prev_fault_uptime_ms = s_rtc_prev_fault.stage_ts_ms;
        out->prev_fault_lease = s_rtc_prev_fault.lease_id;
    } else {
        out->prev_fault_svc = "none";
        out->prev_fault_stage = "none";
        out->prev_fault_uptime_ms = 0U;
        out->prev_fault_lease = 0U;
    }
    if (s_prev_panic_valid && rtc_panic_valid(&s_rtc_prev_panic) &&
        s_rtc_prev_panic.panic_seen != 0U) {
        out->prev_panic_seen = s_rtc_prev_panic.panic_seen;
        out->prev_panic_core = s_rtc_prev_panic.core;
        out->prev_panic_exception = s_rtc_prev_panic.exception;
        out->prev_panic_pseudo = s_rtc_prev_panic.pseudo_excause;
        out->prev_panic_abort = s_rtc_prev_panic.is_abort;
        out->prev_panic_exccause = s_rtc_prev_panic.exccause;
        out->prev_panic_pc = s_rtc_prev_panic.pc;
        out->prev_panic_excvaddr = s_rtc_prev_panic.excvaddr;
        out->prev_panic_a0 = s_rtc_prev_panic.a0;
        out->prev_panic_a1 = s_rtc_prev_panic.a1;
        out->prev_panic_epc1 = s_rtc_prev_panic.epc1;
        out->prev_panic_other_pc = s_rtc_prev_panic.other_pc;
        out->prev_panic_tcb = s_rtc_prev_panic.tcb;
        out->prev_panic_tcb_top = s_rtc_prev_panic.tcb_top;
        out->prev_panic_tcb_stack = s_rtc_prev_panic.tcb_stack;
        out->prev_panic_tcb_end = s_rtc_prev_panic.tcb_end;
        out->prev_panic_tcb_prio = s_rtc_prev_panic.tcb_prio;
        out->prev_panic_tcb_core = s_rtc_prev_panic.tcb_core;
        out->prev_panic_tcb_w4c = s_rtc_prev_panic.tcb_w4c;
        out->prev_panic_tcb_prev = s_rtc_prev_panic.tcb_prev;
        out->prev_panic_task_pc = s_rtc_prev_panic.task_pc;
        out->prev_panic_task_a0 = s_rtc_prev_panic.task_a0;
        out->prev_panic_task_a1 = s_rtc_prev_panic.task_a1;
        out->prev_panic_p2_pc = s_rtc_prev_panic.p2_pc;
        out->prev_panic_p2_exc = s_rtc_prev_panic.p2_exc;
        out->prev_panic_p2_vaddr = s_rtc_prev_panic.p2_vaddr;
        memcpy(out->prev_panic_tcb_name, s_rtc_prev_panic.tcb_name,
               sizeof(out->prev_panic_tcb_name));
        out->prev_panic_tcb_name[sizeof(out->prev_panic_tcb_name) - 1U] = '\0';
    }
    portEXIT_CRITICAL(&s_diag_mux);
}

bool fg_fault_selftest(fg_fault_selftest_t *out)
{
    if (out == NULL) {
        return false;
    }
    memset(out, 0, sizeof(*out));

    /* Save all live fault-diag and TX gate state so selftest leaves zero residue. */
    fg_tx_gate_snapshot_t saved_gate;
    fg_tx_gate_save(&saved_gate);

    fg_rtc_stage_rec_t saved_rtc_live;
    fg_rtc_stage_rec_t saved_rtc_prev;
    uint32_t saved_td_faults = 0U;
    uint32_t saved_extra_faults = 0U;
    uint8_t saved_svc = 0U;
    uint8_t saved_stage = 0U;
    bool saved_uncertain = false;
    bool saved_prev_valid = false;

    portENTER_CRITICAL(&s_diag_mux);
    saved_rtc_live = s_rtc_live;
    saved_rtc_prev = s_rtc_prev_fault;
    saved_td_faults = s_teardown_faults;
    saved_extra_faults = s_extra_fault_count;
    saved_svc = s_svc_id;
    saved_stage = s_stage_id;
    saved_uncertain = s_rf_uncertain;
    saved_prev_valid = s_prev_fault_valid;
    /* Start selftest from clean idle state. */
    s_rf_uncertain = false;
    s_teardown_faults = 0U;
    s_extra_fault_count = 0U;
    s_svc_id = (uint8_t)FG_SVC_SELFTEST;
    s_stage_id = (uint8_t)FG_STAGE_SELFTEST;
    portEXIT_CRITICAL(&s_diag_mux);

    out->wdt_ok = fg_wdt_is_subscribed();

    /* (a) Simulated cancel/teardown failure -> rf_uncertain=1, TX disarmed, admission blocked. */
    fg_tx_gate_disarm("selftest_init");
    bool pre_arm_ok = (fg_tx_gate_selftest_arm(FG_TX_SCOPE_BLE_ADV, 5000U) == ESP_OK) &&
                      fg_tx_gate_is_armed();

    fg_fault_mark_rf_uncertain(FG_SVC_BLE_RX, FG_STAGE_BLE_DISC_CANCEL, 777U,
                               "selftest_cancel_fail", true);

    fg_fault_diag_status_t st_fault;
    fg_fault_get_status(&st_fault);
    fg_tx_gate_status_t tx_after_fault;
    fg_tx_gate_get_status(&tx_after_fault);

    out->teardown_lockout_ok = pre_arm_ok && st_fault.rf_uncertain &&
                               (st_fault.teardown_faults == 1U) &&
                               (st_fault.extra_fault_count == 1U);
    out->tx_disarmed_ok = !tx_after_fault.armed &&
                          (strcmp(tx_after_fault.last_reason, "teardown_fault") == 0);

    const char *adm_step = NULL;
    esp_err_t adm_err = fg_fault_check_rf_admission(&adm_step);
    esp_err_t rearm_err = fg_tx_gate_arm(FG_TX_SCOPE_BLE_ADV, 5000U, 1U);
    esp_err_t st_rearm_err = fg_tx_gate_selftest_arm(FG_TX_SCOPE_BLE_ADV, 5000U);
    bool chk_denied = !fg_tx_gate_check(FG_TX_SCOPE_BLE_ADV);
    const char *poll_reason = NULL;
    bool poll_denied = !fg_tx_gate_poll_active(FG_TX_SCOPE_BLE_ADV, &poll_reason);

    out->admission_blocked_ok = (adm_err == ESP_ERR_INVALID_STATE) &&
                                (adm_step != NULL && strcmp(adm_step, "rf_uncertain") == 0) &&
                                (rearm_err == ESP_ERR_INVALID_STATE) &&
                                (st_rearm_err == ESP_ERR_INVALID_STATE) &&
                                chk_denied && poll_denied &&
                                (poll_reason != NULL && strcmp(poll_reason, "rf_uncertain") == 0);

    /* (b) Simulated missing completion callback hits bounded timeout (step=timeout). */
    StaticSemaphore_t missing_sem_buf;
    SemaphoreHandle_t missing_sem = xSemaphoreCreateBinaryStatic(&missing_sem_buf);
    const char *wait_step = NULL;
    int64_t t0 = esp_timer_get_time();
    esp_err_t wait_err = fg_fault_wait_sem_bounded(missing_sem, 60U, &wait_step);
    int64_t wait_ms = (esp_timer_get_time() - t0) / 1000LL;
    out->bounded_timeout_ok = (wait_err == ESP_ERR_TIMEOUT) &&
                              (wait_step != NULL && strcmp(wait_step, "timeout") == 0) &&
                              (wait_ms >= 45LL && wait_ms < 500LL);

    /* (c) RTC_NOINIT_ATTR stage diagnostic round-trip + CRC32 tamper detection. */
    fg_fault_set_stage(FG_SVC_BLE_RX, FG_STAGE_BLE_DISC_CANCEL, 42U,
                       (uint8_t)RADIO_OWNER_BLE_RX, false);
    fg_rtc_stage_rec_t rec_copy;
    portENTER_CRITICAL(&s_diag_mux);
    rec_copy = s_rtc_live;
    portEXIT_CRITICAL(&s_diag_mux);

    bool valid_roundtrip = rtc_rec_valid(&rec_copy) &&
                           (rec_copy.service_id == (uint8_t)FG_SVC_BLE_RX) &&
                           (rec_copy.stage_id == (uint8_t)FG_STAGE_BLE_DISC_CANCEL) &&
                           (rec_copy.lease_id == 42U) &&
                           (strcmp(fg_fault_svc_name((fg_svc_id_t)rec_copy.service_id), "ble_rx") == 0) &&
                           (strcmp(fg_fault_stage_name((fg_stage_id_t)rec_copy.stage_id), "ble_disc_cancel") == 0);

    fg_rtc_stage_rec_t tampered = rec_copy;
    tampered.stage_id ^= 1U;
    bool tamper_rejected = !rtc_rec_valid(&tampered);
    out->rtc_diag_ok = valid_roundtrip && tamper_rejected;

    /* Clean restore check: verify transition back to rf_uncertain=0, idle, tx_armed=0. */
    portENTER_CRITICAL(&s_diag_mux);
    s_rf_uncertain = false;
    s_teardown_faults = 0U;
    s_extra_fault_count = 0U;
    s_svc_id = (uint8_t)FG_SVC_IDLE;
    s_stage_id = (uint8_t)FG_STAGE_IDLE;
    portEXIT_CRITICAL(&s_diag_mux);
    fg_tx_gate_disarm("selftest_restore");
    fg_fault_set_idle();

    radio_hal_status_t hs;
    radio_hal_get_status(&hs);
    bool clean_restored = !fg_fault_is_rf_uncertain() &&
                          !fg_tx_gate_is_armed() &&
                          (hs.owner == RADIO_OWNER_IDLE) &&
                          (fg_fault_check_rf_admission(NULL) == ESP_OK);

    /* Restore exact pre-selftest state (never clears a real rf_uncertain lockout). */
    portENTER_CRITICAL(&s_diag_mux);
    s_rtc_live = saved_rtc_live;
    s_rtc_prev_fault = saved_rtc_prev;
    s_teardown_faults = saved_td_faults;
    s_extra_fault_count = saved_extra_faults;
    s_svc_id = saved_svc;
    s_stage_id = saved_stage;
    s_rf_uncertain = saved_uncertain;
    s_prev_fault_valid = saved_prev_valid;
    portEXIT_CRITICAL(&s_diag_mux);
    fg_tx_gate_restore(&saved_gate);

    radio_hal_get_status(&hs);
    out->restore_ok = clean_restored;
    out->rf_uncertain = fg_fault_is_rf_uncertain();
    out->tx_armed = fg_tx_gate_is_armed();
    out->rf_owner = hs.owner;
    out->guard = radio_hal_check_guard(true);
    out->ok = out->wdt_ok && out->teardown_lockout_ok && out->tx_disarmed_ok &&
              out->admission_blocked_ok && out->bounded_timeout_ok &&
              out->rtc_diag_ok && out->restore_ok && out->guard.all_ok;
    return out->ok;
}
