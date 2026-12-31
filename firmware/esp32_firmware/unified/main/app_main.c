/*
 * FlipperGotchi Radio OS — R2 minimal unified coexistence proof (ESP32-S3).
 *
 * UART0 line-protocol server (115200 8N1 default, runtime UBAUD 1000000):
 *   UINFO
 *   USTATUS
 *   UMEM
 *   UBAUD [115200|1000000 [revert_s]]
 *   USTRESS [rate=<100-100000>] [len=<16-4096>] [ms=<100-120000>]
 *   UWIFI channel=<1-14> ms=<100-30000>
 *   USDR freq=<1842-2700> samples=<256-16380> [rate=<80|40|16>] [gain=<auto|0-82>]
 *   USDR_CAP freq=<1842-2700> samples=<256-16380> [rate=<16|40|80>] [gain=<auto|0-82>]
 *            [bursts=<1-100>] [tx=<uart0|usb_jtag>]
 *   UCYCLE count=<1-50> [channel=6] [ms=1000] [freq=2437] [samples=4096]
 *          [rate=80] [gain=auto] [order=wifi_first|sdr_first]
 *   ULEASE_TEST
 *   URESET
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include <inttypes.h>
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "driver/uart.h"
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
#include "driver/usb_serial_jtag.h"
#endif
#include "esp_attr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_rom_crc.h"
#include "esp_rom_sys.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "soc/rtc_cntl_reg.h"
#include "soc/sensitive_reg.h"
#include "soc/soc.h"

#include "ble_rx.h"
#include "fg_dsp.h"
#include "fg_lte_pss.h"
#include "fg_nr_sync.h"
#include "fg_phy_abi.h"
#include "fg_fault_diag.h"
#include "fg_tx_gate.h"
#include "fg_tx_power.h"

#define FW_VERSION "unified-rc1-2"
#include "flipper_compat.h"
#include "iq_transport.h"
#include "obs.h"
#include "radio_hal.h"
#include "radio_kernel.h"
#include "sdr_rx.h"
#include "sdr_tx.h"
#include "wifi_rx.h"

#define CONSOLE_UART           UART_NUM_0
#define CONSOLE_BAUD           115200U
#define CONSOLE_BAUD_FAST      1000000U
#define USB_JTAG_RX_BUF_BYTES  512U
#define USB_JTAG_TX_BUF_BYTES  2048U
#define USB_JTAG_IO_SLICE_MS   80U
#define USB_JTAG_IO_TIMEOUT_MS 400U
#define USB_JTAG_FLUSH_MS      400U
#define UBAUD_REVERT_DEFAULT_S 30U
#define UBAUD_REVERT_MIN_S     5U
#define UBAUD_REVERT_MAX_S     300U
#define USDR_CAP_CHUNK_SAMPLES 256U /* 512 B stack chunk; zero large malloc */
#define USDR_CAP_MAX_BURSTS    100U
#define USTRESS_CHUNK_BYTES    256U /* 256 B stack chunk; zero heap alloc */
#define LINE_MAX_LEN           256U
#define POLL_LINE_LEN          32U

typedef struct {
    char line[POLL_LINE_LEN];
    size_t pos;
    bool discard;
} poll_line_state_t;

typedef struct {
    char buf[LINE_MAX_LEN];
    size_t pos;
    bool discard;
} console_line_buf_t;

static uint32_t s_boot_id;
static uint32_t s_uart_overflows;
static poll_line_state_t s_uart_poll;
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
static poll_line_state_t s_usb_poll;
#endif
static iq_transport_id_t g_active_console_id = IQ_TRANSPORT_UART0;
static uint32_t s_console_baud = CONSOLE_BAUD;
static uint32_t s_baud_revert_s;
static int64_t s_baud_deadline_us;
static uint32_t s_usdr_cap_seq;

static void console_baud_touch_activity(void)
{
    if (s_console_baud != CONSOLE_BAUD && s_baud_revert_s > 0U) {
        s_baud_deadline_us = esp_timer_get_time() + (int64_t)s_baud_revert_s * 1000000LL;
    }
}

static void console_poll_reset(void)
{
    s_uart_poll.pos = 0U;
    s_uart_poll.discard = false;
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
    s_usb_poll.pos = 0U;
    s_usb_poll.discard = false;
#endif
}

static bool console_write_bytes(iq_transport_id_t console_id, const void *data,
                                size_t len, uint32_t wait_ms)
{
    if (len == 0U || data == NULL) {
        return true;
    }
    fg_wdt_feed();
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
    if (console_id == IQ_TRANSPORT_USB_SERIAL_JTAG) {
        if (!usb_serial_jtag_is_driver_installed() || !usb_serial_jtag_is_connected()) {
            return false;
        }
        const uint8_t *p = (const uint8_t *)data;
        size_t rem = len;
        while (rem > 0U) {
            size_t chunk = (rem > 512U) ? 512U : rem;
            uint32_t waited_ms = 0U;
            int w = 0;
            while (waited_ms < USB_JTAG_IO_TIMEOUT_MS) {
                fg_wdt_feed();
                if (!usb_serial_jtag_is_connected()) {
                    return false;
                }
                uint32_t slice_ms = USB_JTAG_IO_TIMEOUT_MS - waited_ms;
                if (slice_ms > USB_JTAG_IO_SLICE_MS) {
                    slice_ms = USB_JTAG_IO_SLICE_MS;
                }
                w = usb_serial_jtag_write_bytes(p, chunk, pdMS_TO_TICKS(slice_ms));
                if (w > 0) {
                    break;
                }
                waited_ms += slice_ms;
            }
            if (w <= 0) {
                return false;
            }
            p += (size_t)w;
            rem -= (size_t)w;
        }
        if (wait_ms > 0U) {
            uint32_t eff_wait = (wait_ms > USB_JTAG_FLUSH_MS) ? USB_JTAG_FLUSH_MS : wait_ms;
            (void)iq_transport_flush_id(IQ_TRANSPORT_USB_SERIAL_JTAG, eff_wait);
        }
        return true;
    }
#else
    (void)console_id;
#endif
    console_baud_touch_activity();
    int w = uart_write_bytes(CONSOLE_UART, data, len);
    if (wait_ms > 0U) {
        (void)uart_wait_tx_done(CONSOLE_UART, pdMS_TO_TICKS(wait_ms));
    }
    return (w > 0);
}

static void uart_write_all(const void *data, size_t len, void *ctx)
{
    (void)ctx;
    if (len == 0U) {
        return;
    }
    uint32_t wait_ms = (g_active_console_id == IQ_TRANSPORT_USB_SERIAL_JTAG)
                           ? USB_JTAG_FLUSH_MS
                           : 500U;
    (void)console_write_bytes(g_active_console_id, data, len, wait_ms);
}

static void uart_write_str(const char *s, void *ctx)
{
    if (s != NULL) {
        uart_write_all(s, strlen(s), ctx);
    }
}

static bool poll_feed_stop_byte(poll_line_state_t *ps, uint8_t ch)
{
    if (ch == 0x03U) {
        ps->pos = 0U;
        ps->discard = false;
        return true;
    }
    if (ch == '\r') {
        return false;
    }
    if (ch == '\n') {
        bool disc = ps->discard;
        ps->line[ps->pos] = '\0';
        ps->pos = 0U;
        ps->discard = false;
        if (disc) {
            return false;
        }
        char *p = ps->line;
        while (*p == ' ' || *p == '\t') p++;
        size_t n = strlen(p);
        while (n > 0U && (p[n - 1U] == ' ' || p[n - 1U] == '\t')) p[--n] = '\0';
        if (strcmp(p, "stopscan") == 0 ||
            strcmp(p, "csi -stop") == 0 ||
            strcmp(p, "fgradio stop") == 0 ||
            strcmp(p, "STOP") == 0 ||
            strcmp(p, "stop") == 0) {
            return true;
        }
        return false;
    }
    if (ps->discard) {
        return false;
    }
    if (ps->pos + 1U < sizeof(ps->line)) {
        ps->line[ps->pos++] = (char)ch;
    } else {
        ps->pos = 0U;
        ps->discard = true;
        s_uart_overflows++;
    }
    return false;
}

static bool poll_feed_tx_cancel_byte(poll_line_state_t *ps, uint8_t ch, const char **reason_out)
{
    if (ch == '\r') {
        return false;
    }
    if (ch == '\n') {
        bool disc = ps->discard;
        ps->line[ps->pos] = '\0';
        ps->pos = 0U;
        ps->discard = false;
        if (disc) {
            return false;
        }
        char *p = ps->line;
        while (*p == ' ' || *p == '\t') p++;
        size_t n = strlen(p);
        while (n > 0U && (p[n - 1U] == ' ' || p[n - 1U] == '\t')) p[--n] = '\0';
        if (strcmp(p, "UTX_DISARM") == 0 || strcmp(p, "fglab disarm") == 0) {
            if (reason_out != NULL) *reason_out = "disarmed";
            return true;
        }
        if (strcmp(p, "STOP") == 0 || strcmp(p, "stop") == 0 ||
            strcmp(p, "stopscan") == 0 || strcmp(p, "csi -stop") == 0 ||
            strcmp(p, "fgradio stop") == 0) {
            if (reason_out != NULL) *reason_out = "cancelled";
            return true;
        }
        return false;
    }
    if (ps->discard) {
        return false;
    }
    if (ps->pos + 1U < sizeof(ps->line)) {
        ps->line[ps->pos++] = (char)ch;
    } else {
        ps->pos = 0U;
        ps->discard = true;
        s_uart_overflows++;
    }
    return false;
}

static bool uart_poll_stop(void *ctx)
{
    (void)ctx;
    fg_wdt_feed();
    uint8_t ch = 0;
    while (uart_read_bytes(CONSOLE_UART, &ch, 1, 0) > 0) {
        if (poll_feed_stop_byte(&s_uart_poll, ch)) {
            return true;
        }
    }
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
    if (usb_serial_jtag_is_driver_installed() && usb_serial_jtag_is_connected()) {
        while (usb_serial_jtag_read_bytes(&ch, 1, 0) > 0) {
            if (poll_feed_stop_byte(&s_usb_poll, ch)) {
                return true;
            }
        }
    }
#endif
    return false;
}

static bool uart_poll_tx_cancel(void *ctx, const char **reason_out)
{
    (void)ctx;
    fg_wdt_feed();
    uint8_t ch = 0;
    while (uart_read_bytes(CONSOLE_UART, &ch, 1, 0) > 0) {
        if (poll_feed_tx_cancel_byte(&s_uart_poll, ch, reason_out)) {
            return true;
        }
    }
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
    if (usb_serial_jtag_is_driver_installed() && usb_serial_jtag_is_connected()) {
        while (usb_serial_jtag_read_bytes(&ch, 1, 0) > 0) {
            if (poll_feed_tx_cancel_byte(&s_usb_poll, ch, reason_out)) {
                return true;
            }
        }
    }
#endif
    return false;
}

static const char *current_rf_owner_name(void)
{
    radio_hal_status_t st;
    radio_hal_get_status(&st);
    return radio_hal_owner_name(st.owner);
}

static void replyf(const char *fmt, ...)
{
    char buf[896];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (n <= 0) {
        return;
    }
    size_t len = (size_t)n < sizeof(buf) ? (size_t)n : (sizeof(buf) - 1U);
    uint32_t wait_ms = (g_active_console_id == IQ_TRANSPORT_USB_SERIAL_JTAG)
                           ? USB_JTAG_IO_TIMEOUT_MS
                           : 200U;
    (void)console_write_bytes(g_active_console_id, buf, len, wait_ms);
}

static const char *reset_reason_str(esp_reset_reason_t r)
{
    switch (r) {
    case ESP_RST_POWERON:   return "POWERON";
    case ESP_RST_SW:        return "SW";
    case ESP_RST_PANIC:     return "PANIC";
    case ESP_RST_INT_WDT:   return "INT_WDT";
    case ESP_RST_TASK_WDT:  return "TASK_WDT";
    case ESP_RST_WDT:       return "WDT";
    case ESP_RST_BROWNOUT:  return "BROWNOUT";
    case ESP_RST_USB:       return "USB";
    case ESP_RST_EXT:       return "EXT";
    default:                return "OTHER";
    }
}

static bool parse_u32_kv(const char *tok, const char *key, uint32_t *out)
{
    size_t klen = strlen(key);
    if (strncmp(tok, key, klen) != 0 || tok[klen] != '=') {
        return false;
    }
    const char *val = tok + klen + 1;
    if (*val == '\0') {
        return false;
    }
    char *end = NULL;
    unsigned long v = strtoul(val, &end, 10);
    if (end == val || *end != '\0') {
        return false;
    }
    *out = (uint32_t)v;
    return true;
}

static bool parse_gain_kv(const char *tok, int32_t *out)
{
    if (strncmp(tok, "gain=", 5) != 0) {
        return false;
    }
    const char *val = tok + 5;
    if (strcmp(val, "auto") == 0) {
        *out = SDR_RX_GAIN_AUTO;
        return true;
    }
    char *end = NULL;
    long v = strtol(val, &end, 10);
    if (end == val || *end != '\0' || v < SDR_RX_GAIN_AUTO || v > SDR_RX_GAIN_MAX) {
        return false;
    }
    *out = (int32_t)v;
    return true;
}

static bool parse_str_kv(const char *tok, const char *key, const char **out)
{
    size_t klen = strlen(key);
    if (strncmp(tok, key, klen) != 0 || tok[klen] != '=') {
        return false;
    }
    *out = tok + klen + 1;
    return (**out != '\0');
}

static void print_wifi_result(const wifi_rx_result_t *r)
{
    replyf("UWIFI ok=%d lease_id=%" PRIu32 " channel=%u ms=%" PRIu32
           " frames=%" PRIu32 " mgmt=%" PRIu32 " data=%" PRIu32 " ctrl=%" PRIu32
           " rx_err=%" PRIu32 " rssi_min=%" PRId32 " rssi_max=%" PRId32
           " rssi_sum=%" PRId64 " rssi_count=%" PRIu32
           " acquire_us=%" PRId64 " capture_us=%" PRId64 " release_us=%" PRId64
           " guard_ok=%d step=%s err=%d\n",
           r->ok ? 1 : 0, r->lease_id, (unsigned)r->channel, r->duration_ms,
           r->frames, r->mgmt_frames, r->data_frames, r->ctrl_frames,
           r->rx_err_frames, r->rssi_min, r->rssi_max,
           r->rssi_sum, r->rssi_count,
           r->acquire_us, r->capture_us, r->release_us,
           r->guard.all_ok ? 1 : 0, r->step ? r->step : "?", (int)r->err);
}

static void print_sdr_result(const sdr_rx_result_t *r)
{
    replyf("USDR ok=%d lease_id=%" PRIu32 " freq=%" PRIu32 " samples=%" PRIu32
           " rate=%" PRIu32 " gain_mode=%s gain_code=%" PRId32
           " pll_in_window=%d crc32=%08" PRIx32
           " power_mean=%.2f i_mean=%.2f q_mean=%.2f i_var=%.2f q_var=%.2f"
           " i_min=%d i_max=%d q_min=%d q_max=%d"
           " clipped=%" PRIu32 " sentinel_hits=%" PRIu32
           " acquire_us=%" PRId64 " capture_us=%" PRId64 " release_us=%" PRId64
           " guard_ok=%d step=%s err=%d\n",
           r->ok ? 1 : 0, r->lease_id, r->freq_mhz, r->samples,
           r->rate_msps, r->gain_manual ? "manual" : "auto", r->gain_code,
           r->pll_in_window ? 1 : 0, r->crc32,
           r->power_mean, r->i_mean, r->q_mean, r->i_var, r->q_var,
           (int)r->i_min, (int)r->i_max, (int)r->q_min, (int)r->q_max,
           r->clipped, r->sentinel_hits,
           r->acquire_us, r->capture_us, r->release_us,
           r->guard.all_ok ? 1 : 0, r->step ? r->step : "?", (int)r->err);
}

static const char *profile_name(void)
{
    bool lab_tx = fg_tx_gate_is_build_enabled();
    bool sdr_tx = fg_tx_gate_is_sdr_tx_enabled();
    if (lab_tx && sdr_tx) return "private_lab";
    if (lab_tx)           return "public_unified";
    return "rx_only";
}

static esp_err_t run_sdr_rx_guarded(uint32_t freq_mhz, uint32_t samples, uint32_t rate_msps,
                                    int32_t gain_code, sdr_rx_result_t *out)
{
    fg_wdt_feed();
    if (fg_fault_is_rf_uncertain()) {
        if (out != NULL) {
            memset(out, 0, sizeof(*out));
            out->freq_mhz = freq_mhz;
            out->samples = samples;
            out->rate_msps = rate_msps;
            out->gain_manual = (gain_code >= 0);
            out->gain_code = gain_code;
            out->guard = radio_hal_check_guard(true);
            out->step = "rf_uncertain";
            out->err = ESP_ERR_INVALID_STATE;
            out->ok = false;
        }
        return ESP_ERR_INVALID_STATE;
    }
    fg_fault_set_stage(FG_SVC_SDR_RX, FG_STAGE_SDR_RUN, 0U,
                       (uint8_t)RADIO_OWNER_SDR_RX, fg_tx_gate_is_armed());
    esp_err_t err = sdr_rx_run(freq_mhz, samples, rate_msps, gain_code, out);
    fg_fault_set_idle();
    fg_wdt_feed();
    return err;
}

static void cmd_uinfo(void)
{
    bool lab_tx = fg_tx_gate_is_build_enabled();
    bool sdr_tx = fg_tx_gate_is_sdr_tx_enabled();
    bool auto_tx = fg_tx_gate_is_auto_arm_enabled();
    bool ble_en = ble_rx_is_enabled();
    bool gatt_en = ble_gatt_is_enabled();
    fg_fault_diag_status_t diag;
    fg_fault_get_status(&diag);
    wifi_rx_desc_guard_stats_t rxg;
    wifi_rx_get_desc_guard_stats(&rxg);
    if (diag.prev_panic_seen != 0U) {
        replyf("UINFO fw=" FW_VERSION " profile=%s target=esp32s3 idf=%s rx_only=%d lab_tx=%d sdr_tx=%d auto_tx=%d"
               " ble=%d gatt=%d wifi_ap=%d espnow=%d"
               " sdr_bank=0x3fcb0000-0x3fce0000 sdr_max_samples=%u rates=80,40,16"
               " gain_max=%d baud=%" PRIu32 " iq_tx=%s console=%s usb_jtag=%d"
               " boot_reason=%s rom_rst0=0x%02x rom_rst1=0x%02x boot_id=%08" PRIx32 " uptime_ms=%" PRId64
               " stage=%s rf_uncertain=%d teardown_faults=%" PRIu32 " rx_desc_drops=%" PRIu32
               " prev_fault_svc=%s prev_fault_stage=%s prev_fault_uptime_ms=%" PRIu32
               " prev_fault_lease=%" PRIu32
               " prev_panic_seen=%" PRIu32 " prev_panic_core=%u prev_panic_pseudo=%u"
               " prev_panic_exccause=0x%02" PRIx32
               " prev_panic_pc=0x%08" PRIx32 " prev_panic_excvaddr=0x%08" PRIx32
               " prev_panic_a0=0x%08" PRIx32 "\n",
               profile_name(),
               esp_get_idf_version(), lab_tx ? 0 : 1, lab_tx ? 1 : 0,
               sdr_tx ? 1 : 0, auto_tx ? 1 : 0,
               ble_en ? 1 : 0, gatt_en ? 1 : 0, lab_tx ? 1 : 0, lab_tx ? 1 : 0,
               (unsigned)SDR_RX_SAMPLES_MAX, SDR_RX_GAIN_MAX,
               s_console_baud, iq_transport_name(g_active_console_id),
               iq_transport_name(g_active_console_id),
               iq_transport_is_available(IQ_TRANSPORT_USB_SERIAL_JTAG) ? 1 : 0,
               reset_reason_str(esp_reset_reason()),
               (unsigned)diag.rom_rst0, (unsigned)diag.rom_rst1,
               s_boot_id, esp_timer_get_time() / 1000,
               diag.stage, diag.rf_uncertain ? 1 : 0, diag.teardown_faults,
               rxg.rx_desc_drops,
               diag.prev_fault_svc, diag.prev_fault_stage,
               diag.prev_fault_uptime_ms, diag.prev_fault_lease,
               diag.prev_panic_seen, (unsigned)diag.prev_panic_core,
               (unsigned)diag.prev_panic_pseudo, diag.prev_panic_exccause,
               diag.prev_panic_pc, diag.prev_panic_excvaddr,
               diag.prev_panic_a0);
    } else {
        replyf("UINFO fw=" FW_VERSION " profile=%s target=esp32s3 idf=%s rx_only=%d lab_tx=%d sdr_tx=%d auto_tx=%d"
               " ble=%d gatt=%d wifi_ap=%d espnow=%d"
               " sdr_bank=0x3fcb0000-0x3fce0000 sdr_max_samples=%u rates=80,40,16"
               " gain_max=%d baud=%" PRIu32 " iq_tx=%s console=%s usb_jtag=%d"
               " boot_reason=%s rom_rst0=0x%02x rom_rst1=0x%02x boot_id=%08" PRIx32 " uptime_ms=%" PRId64
               " stage=%s rf_uncertain=%d teardown_faults=%" PRIu32 " rx_desc_drops=%" PRIu32
               " prev_fault_svc=%s prev_fault_stage=%s prev_fault_uptime_ms=%" PRIu32
               " prev_fault_lease=%" PRIu32 "\n",
               profile_name(),
               esp_get_idf_version(), lab_tx ? 0 : 1, lab_tx ? 1 : 0,
               sdr_tx ? 1 : 0, auto_tx ? 1 : 0,
               ble_en ? 1 : 0, gatt_en ? 1 : 0, lab_tx ? 1 : 0, lab_tx ? 1 : 0,
               (unsigned)SDR_RX_SAMPLES_MAX, SDR_RX_GAIN_MAX,
               s_console_baud, iq_transport_name(g_active_console_id),
               iq_transport_name(g_active_console_id),
               iq_transport_is_available(IQ_TRANSPORT_USB_SERIAL_JTAG) ? 1 : 0,
               reset_reason_str(esp_reset_reason()),
               (unsigned)diag.rom_rst0, (unsigned)diag.rom_rst1,
               s_boot_id, esp_timer_get_time() / 1000,
               diag.stage, diag.rf_uncertain ? 1 : 0, diag.teardown_faults,
               rxg.rx_desc_drops,
               diag.prev_fault_svc, diag.prev_fault_stage,
               diag.prev_fault_uptime_ms, diag.prev_fault_lease);
    }
}

static void cmd_fgcap(void)
{
    bool ble_en = ble_rx_is_enabled();
    bool lab_tx = fg_tx_gate_is_build_enabled();
    bool sdr_tx = fg_tx_gate_is_sdr_tx_enabled();
    bool gatt_en = ble_gatt_is_enabled();
    bool armed = fg_tx_gate_is_armed();

    char flags[128];
    int n = snprintf(flags, sizeof(flags), "CSI,SDR");
    if (ble_en && n > 0 && (size_t)n < sizeof(flags)) {
        n += snprintf(flags + n, sizeof(flags) - (size_t)n, ",BLE");
    }
    if (lab_tx && n > 0 && (size_t)n < sizeof(flags)) {
        n += snprintf(flags + n, sizeof(flags) - (size_t)n, ",WIFI_TX,BLE_ADV");
    }
    if (gatt_en && n > 0 && (size_t)n < sizeof(flags)) {
        n += snprintf(flags + n, sizeof(flags) - (size_t)n, ",BLE_GATT");
    }
    if (lab_tx && n > 0 && (size_t)n < sizeof(flags)) {
        n += snprintf(flags + n, sizeof(flags) - (size_t)n, ",WIFI_AP,ESPNOW");
    }
    if (sdr_tx && n > 0 && (size_t)n < sizeof(flags)) {
        (void)snprintf(flags + n, sizeof(flags) - (size_t)n, ",SDR_TX");
    }

    replyf("FGCAP API:2 CHIP:ESP32S3 PROFILE:%s SDR:1 BLE:%d LTE_RX:0"
           " LAB_TX:%d TX_ARMED:%d GATT:%d WIFI_AP:%d ESPNOW:%d SDR_TX:%d"
           " FLAGS:%s\n",
           profile_name(), ble_en ? 1 : 0,
           lab_tx ? 1 : 0, armed ? 1 : 0,
           gatt_en ? 1 : 0, lab_tx ? 1 : 0, lab_tx ? 1 : 0, sdr_tx ? 1 : 0,
           flags);
}

static void cmd_ustatus(void)
{
    radio_hal_status_t st;
    radio_hal_get_status(&st);
    fg_tx_gate_status_t tx;
    fg_tx_gate_get_status(&tx);
    fg_fault_diag_status_t diag;
    fg_fault_get_status(&diag);
    uint32_t total_faults = st.fault_count + diag.extra_fault_count;
    replyf("USTATUS owner=%s lease_id=%" PRIu32 " total_leases=%" PRIu32
           " wifi_leases=%" PRIu32 " sdr_leases=%" PRIu32 " ble_leases=%" PRIu32
           " overlap_rejects=%" PRIu32 " fault_count=%" PRIu32 " cleanup_count=%" PRIu32
           " last_release_ms=%" PRId64
           " guard_ok=%d guard_b0=%d guard_b1=%d guard_b2=%d uptime_ms=%" PRId64
           " tx_armed=%d tx_scope=%s uart_overflows=%" PRIu32
           " stage=%s rf_uncertain=%d teardown_faults=%" PRIu32
           " prev_fault_svc=%s prev_fault_stage=%s prev_fault_uptime_ms=%" PRIu32
           " prev_fault_lease=%" PRIu32 " console=%s iq_tx=%s usb_jtag=%d\n",
           radio_hal_owner_name(st.owner), st.lease_id, st.total_leases,
           st.wifi_leases, st.sdr_leases, st.ble_leases,
           st.overlap_rejects, total_faults, st.cleanup_count,
           st.last_release_ms,
           st.guard.all_ok ? 1 : 0, st.guard.bank0_ok ? 1 : 0,
           st.guard.bank1_ok ? 1 : 0, st.guard.bank2_ok ? 1 : 0,
           st.uptime_ms,
           tx.armed ? 1 : 0, fg_tx_gate_scope_name(tx.scope_mask), s_uart_overflows,
           diag.stage, diag.rf_uncertain ? 1 : 0, diag.teardown_faults,
           diag.prev_fault_svc, diag.prev_fault_stage,
           diag.prev_fault_uptime_ms, diag.prev_fault_lease,
           iq_transport_name(g_active_console_id),
           iq_transport_name(g_active_console_id),
           iq_transport_is_available(IQ_TRANSPORT_USB_SERIAL_JTAG) ? 1 : 0);
}

static void cmd_umem(void)
{
    radio_hal_mem_t m;
    radio_hal_get_mem(&m);
    replyf("UMEM iram_end=0x%08" PRIxPTR " iram_limit=0x%08x iram_margin=%" PRId64
           " data_end=0x%08" PRIxPTR " data_limit=0x%08x data_margin=%" PRId64
           " bss_end=0x%08" PRIxPTR " bss_limit=0x%08x bss_margin=%" PRId64
           " heap_int_free=%" PRIu32 " heap_int_min=%" PRIu32 " heap_int_largest=%" PRIu32
           " heap_free=%" PRIu32 " heap_min=%" PRIu32 " psram_free=%" PRIu32
           " stack_hwm=%" PRIu32 " guard_ok=%d guard_b0=%d guard_b1=%d guard_b2=%d\n",
           m.iram_end, RADIO_HAL_IRAM_GUARD_ADDR, m.iram_margin,
           m.data_end, RADIO_HAL_DRAM_GUARD_ADDR, m.data_margin,
           m.bss_end, RADIO_HAL_DRAM_GUARD_ADDR, m.bss_margin,
           m.heap_int_free, m.heap_int_min, m.heap_int_largest,
           m.heap_free, m.heap_min, m.psram_free,
           m.stack_hwm_bytes,
           m.guard.all_ok ? 1 : 0, m.guard.bank0_ok ? 1 : 0,
           m.guard.bank1_ok ? 1 : 0, m.guard.bank2_ok ? 1 : 0);
}

static void cmd_uwifi(char *args)
{
    uint32_t channel = 0;
    uint32_t ms = 0;
    char *tok = NULL;
    char *save = NULL;
    for (tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (!parse_u32_kv(tok, "channel", &channel) && !parse_u32_kv(tok, "ms", &ms)) {
            replyf("UERR code=EINVAL msg=bad_uwifi_arg:%s\n", tok);
            return;
        }
    }
    if (channel < 1U || channel > 14U || ms < 100U || ms > 30000U) {
        replyf("UERR code=EINVAL msg=uwifi_range\n");
        return;
    }
    wifi_rx_result_t res;
    (void)wifi_rx_run((uint8_t)channel, ms, &res);
    print_wifi_result(&res);
}

static bool console_baud_check_revert(void)
{
    if (s_console_baud == CONSOLE_BAUD || s_baud_deadline_us <= 0) {
        return false;
    }
    if (esp_timer_get_time() < s_baud_deadline_us) {
        return false;
    }
    (void)uart_wait_tx_done(CONSOLE_UART, pdMS_TO_TICKS(200));
    (void)uart_set_baudrate(CONSOLE_UART, CONSOLE_BAUD);
    (void)uart_flush_input(CONSOLE_UART);
    s_console_baud = CONSOLE_BAUD;
    s_baud_revert_s = 0U;
    s_baud_deadline_us = 0;
    iq_transport_id_t prev_console = g_active_console_id;
    g_active_console_id = IQ_TRANSPORT_UART0;
    replyf("UBAUD_REVERT baud=%" PRIu32 " reason=idle_timeout\n", s_console_baud);
    g_active_console_id = prev_console;
    return true;
}

static void cmd_ubaud(char *args)
{
    char *save = NULL;
    char *tok1 = strtok_r(args, " \t", &save);
    if (tok1 == NULL) {
        uint32_t rem_s = 0U;
        if (s_console_baud != CONSOLE_BAUD && s_baud_deadline_us > 0) {
            int64_t diff = s_baud_deadline_us - esp_timer_get_time();
            rem_s = (diff > 0) ? (uint32_t)((diff + 999999LL) / 1000000LL) : 0U;
        }
        replyf("UBAUD ok=1 baud=%" PRIu32 " default=%" PRIu32 " revert_s=%" PRIu32
               " remaining_s=%" PRIu32 " console=%s iq_tx=%s usb_jtag=%d\n",
               s_console_baud, CONSOLE_BAUD, s_baud_revert_s, rem_s,
               iq_transport_name(g_active_console_id),
               iq_transport_name(g_active_console_id),
               iq_transport_is_available(IQ_TRANSPORT_USB_SERIAL_JTAG) ? 1 : 0);
        return;
    }

    uint32_t target_baud = 0U;
    uint32_t revert_s = UBAUD_REVERT_DEFAULT_S;
    bool have_baud = false;
    bool have_revert = false;

    if (strchr(tok1, '=') != NULL) {
        for (char *tok = tok1; tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
            if (parse_u32_kv(tok, "baud", &target_baud)) { have_baud = true; continue; }
            if (parse_u32_kv(tok, "revert_s", &revert_s)) { have_revert = true; continue; }
            replyf("UERR code=EINVAL msg=bad_ubaud_arg:%s\n", tok);
            return;
        }
    } else {
        char *end = NULL;
        unsigned long b = strtoul(tok1, &end, 10);
        if (end == tok1 || *end != '\0') {
            replyf("UERR code=EINVAL msg=bad_ubaud_arg:%s\n", tok1);
            return;
        }
        target_baud = (uint32_t)b;
        have_baud = true;
        char *tok2 = strtok_r(NULL, " \t", &save);
        if (tok2 != NULL) {
            unsigned long r = strtoul(tok2, &end, 10);
            if (end == tok2 || *end != '\0') {
                replyf("UERR code=EINVAL msg=bad_ubaud_arg:%s\n", tok2);
                return;
            }
            revert_s = (uint32_t)r;
            have_revert = true;
        }
        if (strtok_r(NULL, " \t", &save) != NULL) {
            replyf("UERR code=EINVAL msg=bad_ubaud_arg\n");
            return;
        }
    }

    if (!have_baud || (target_baud != CONSOLE_BAUD && target_baud != CONSOLE_BAUD_FAST)) {
        replyf("UERR code=EINVAL msg=ubaud_unsupported\n");
        return;
    }

    uint32_t eff_revert_s = 0U;
    if (target_baud == CONSOLE_BAUD_FAST) {
        eff_revert_s = have_revert ? revert_s : UBAUD_REVERT_DEFAULT_S;
        if (eff_revert_s < UBAUD_REVERT_MIN_S || eff_revert_s > UBAUD_REVERT_MAX_S) {
            replyf("UERR code=EINVAL msg=ubaud_revert_range\n");
            return;
        }
    } else if (have_revert && revert_s != 0U) {
        replyf("UERR code=EINVAL msg=ubaud_revert_range\n");
        return;
    }

    if (g_active_console_id == IQ_TRANSPORT_USB_SERIAL_JTAG) {
        /* USB-Serial/JTAG runs at full USB FS speed regardless of virtual line coding;
         * report cleanly without altering UART0 baud state (preserves Flipper link). */
        replyf("UBAUD ok=1 baud=%" PRIu32 " uart0_baud=%" PRIu32 " prev_baud=%" PRIu32
               " revert_s=0 console=usb_jtag iq_tx=usb_jtag note=usb_jtag_noop\n",
               s_console_baud, s_console_baud, s_console_baud);
        return;
    }

    uint32_t prev_baud = s_console_baud;
    /* Emit confirmation at current baud before reconfiguring UART divider. */
    replyf("UBAUD ok=1 baud=%" PRIu32 " prev_baud=%" PRIu32 " revert_s=%" PRIu32
           " console=uart0 iq_tx=uart0\n",
           target_baud, prev_baud, eff_revert_s);
    (void)uart_wait_tx_done(CONSOLE_UART, pdMS_TO_TICKS(500));
    vTaskDelay(pdMS_TO_TICKS(10));

    if (target_baud != prev_baud) {
        esp_err_t err = uart_set_baudrate(CONSOLE_UART, target_baud);
        if (err != ESP_OK) {
            replyf("UERR code=EIO msg=ubaud_set_fail:%d\n", (int)err);
            return;
        }
        (void)uart_flush_input(CONSOLE_UART);
    }
    s_console_baud = target_baud;
    s_baud_revert_s = eff_revert_s;
    if (target_baud != CONSOLE_BAUD) {
        s_baud_deadline_us = esp_timer_get_time() + (int64_t)eff_revert_s * 1000000LL;
    } else {
        s_baud_deadline_us = 0;
    }
}

/* Strictly non-RF UART stress emitter matching uart_stress.ino / verify_uart_stress.py.
 * Zero dynamic heap allocation and zero RF hardware touch (rf_owner stays IDLE). */
static bool run_uart_stress(uint32_t rate_bps, uint32_t payload_len, uint32_t duration_ms,
                            uint32_t *sent_out, int64_t *elapsed_us_out)
{
    if (rate_bps < FC_STRESS_RATE_MIN || rate_bps > FC_STRESS_RATE_MAX ||
        payload_len < FC_STRESS_LEN_MIN || payload_len > FC_STRESS_LEN_MAX ||
        duration_ms < FC_STRESS_MS_MIN || duration_ms > FC_STRESS_MS_MAX) {
        return false;
    }

    int64_t start_us = esp_timer_get_time();
    int64_t end_us = start_us + (int64_t)duration_ms * 1000LL;
    uint64_t frame_bytes = (uint64_t)payload_len + 48ULL;
    uint64_t interval_us = (frame_bytes * 1000000ULL) / (uint64_t)rate_bps;
    if (interval_us == 0ULL) {
        interval_us = 1ULL;
    }

    replyf("FGSTRESS_START,%" PRIu32 ",%" PRIu32 ",%" PRIu32 "\n",
           rate_bps, payload_len, duration_ms);

    uint32_t seq = 1U;
    uint32_t sent = 0U;
    int64_t next_at_us = start_us;
    char hdr[64];
    char chunk[USTRESS_CHUNK_BYTES];

    for (;;) {
        fg_wdt_feed();
        console_baud_touch_activity();
        if (uart_poll_stop(NULL)) {
            break;
        }
        int64_t now_us = esp_timer_get_time();
        if (now_us >= end_us) {
            break;
        }
        if (now_us < next_at_us) {
            int64_t wait_us = next_at_us - now_us;
            int64_t rem_us = end_us - now_us;
            if (rem_us < wait_us) {
                wait_us = rem_us;
            }
            if (wait_us >= 2000LL) {
                uint32_t wait_ms = (uint32_t)(wait_us / 1000LL);
                if (wait_ms > 20U) {
                    wait_ms = 20U;
                }
                vTaskDelay(pdMS_TO_TICKS(wait_ms));
            } else if (wait_us > 0LL) {
                esp_rom_delay_us((uint32_t)wait_us);
            }
            continue;
        }

        next_at_us = now_us + (int64_t)interval_us;

        uint32_t csum = 0U;
        for (uint32_t i = 0U; i < payload_len; i++) {
            csum += (uint32_t)(uint8_t)('a' + ((i + seq) % 26U));
        }
        csum %= 65521U;

        int hlen = snprintf(hdr, sizeof(hdr), "FGSTRESS,%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",",
                            seq, payload_len, csum);
        if (hlen > 0) {
            size_t n = ((size_t)hlen < sizeof(hdr)) ? (size_t)hlen : (sizeof(hdr) - 1U);
            if (!console_write_bytes(g_active_console_id, hdr, n, 0U)) {
                break;
            }
        }
        bool write_ok = true;
        for (uint32_t off = 0U; off < payload_len; off += USTRESS_CHUNK_BYTES) {
            uint32_t n = (payload_len - off > USTRESS_CHUNK_BYTES)
                             ? USTRESS_CHUNK_BYTES
                             : (payload_len - off);
            for (uint32_t j = 0U; j < n; j++) {
                chunk[j] = (char)('a' + ((off + j + seq) % 26U));
            }
            if (!console_write_bytes(g_active_console_id, chunk, n, 0U)) {
                write_ok = false;
                break;
            }
            fg_wdt_feed();
        }
        if (!write_ok) {
            break;
        }
        const char nl = '\n';
        if (!console_write_bytes(g_active_console_id, &nl, 1U, 0U)) {
            break;
        }

        seq++;
        sent++;
    }

    int64_t elapsed_us = esp_timer_get_time() - start_us;
    replyf("FGSTRESS_END,%" PRIu32 ",%" PRId64 "\n", sent, elapsed_us);
    if (g_active_console_id == IQ_TRANSPORT_UART0) {
        (void)uart_wait_tx_done(CONSOLE_UART, pdMS_TO_TICKS(500));
    } else {
        (void)iq_transport_flush_id(IQ_TRANSPORT_USB_SERIAL_JTAG, USB_JTAG_FLUSH_MS);
    }
    fg_wdt_feed();

    if (sent_out != NULL) {
        *sent_out = sent;
    }
    if (elapsed_us_out != NULL) {
        *elapsed_us_out = elapsed_us;
    }
    return true;
}

static void cmd_ustress(char *args)
{
    uint32_t rate = FC_STRESS_RATE_DEFAULT;
    uint32_t plen = FC_STRESS_LEN_DEFAULT;
    uint32_t dur_ms = FC_STRESS_MS_DEFAULT;

    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "rate", &rate)) continue;
        if (parse_u32_kv(tok, "len", &plen)) continue;
        if (parse_u32_kv(tok, "ms", &dur_ms)) continue;
        replyf("UERR code=EINVAL msg=bad_ustress_arg:%s\n", tok);
        return;
    }
    if (rate < FC_STRESS_RATE_MIN || rate > FC_STRESS_RATE_MAX ||
        plen < FC_STRESS_LEN_MIN || plen > FC_STRESS_LEN_MAX ||
        dur_ms < FC_STRESS_MS_MIN || dur_ms > FC_STRESS_MS_MAX) {
        replyf("UERR code=EINVAL msg=ustress_range\n");
        return;
    }

    uint32_t sent = 0U;
    int64_t elapsed_us = 0;
    bool ok = run_uart_stress(rate, plen, dur_ms, &sent, &elapsed_us);
    replyf("USTRESS ok=%d rate=%" PRIu32 " len=%" PRIu32 " ms=%" PRIu32
           " sent=%" PRIu32 " elapsed_us=%" PRId64 " rf_owner=%s\n",
           ok ? 1 : 0, rate, plen, dur_ms, sent, elapsed_us, current_rf_owner_name());
}

static bool fc_stress_run_bridge(uint32_t rate_bps, uint32_t payload_len,
                                 uint32_t duration_ms, void *ctx)
{
    (void)ctx;
    return run_uart_stress(rate_bps, payload_len, duration_ms, NULL, NULL);
}

typedef struct {
    uint32_t burst_idx;
    uint32_t burst_total;
    uint32_t seq;
    uint32_t freq_mhz;
    uint32_t rate_msps;
    bool gain_manual;
    int32_t gain_code;
    bool pll_in_window;
    int64_t *last_cap_end_us;
    int64_t ts_us;
    int64_t capture_us;
    int64_t gap_us;
    uint32_t samples;
    uint32_t crc32;
    uint32_t clipped;
    uint32_t heap_int_min;
    uint32_t bytes_sent;
    float clipping_pct;
    double power_mean;
    bool emitted;
    bool guard_ok;
    bool aborted;
    const char *abort_reason;
    esp_err_t tx_err;
    iq_transport_id_t transport;
} usdr_cap_ctx_t;

/* Two-pass zero-large-malloc IQ8 stream callback directly from Bank 0.
 * Pass 1: fg_dsp_iq_stats + running IEEE CRC32 in 256-sample (512 B) chunks.
 * Pass 2: USDR_CAP_HDR + chunked IQ8 (I, -Q) binary payload + USDR_CAP_END
 *         emitted BEFORE sdr_rx_session_close() re-seeds Bank 0 canary.
 * Polls uart_poll_stop() during BOTH passes and every TX chunk so mid-burst
 * operator cancel or write error cleanly aborts without wedging the radio. */
static void usdr_cap_burst_cb(const uint32_t *words, uint32_t count, int64_t cap_us, void *ctx)
{
    usdr_cap_ctx_t *uc = (usdr_cap_ctx_t *)ctx;
    int8_t chunk[USDR_CAP_CHUNK_SAMPLES * 2U];
    char line_buf[384];

    int64_t now_us = esp_timer_get_time();
    int64_t cap_start_us = now_us - cap_us;
    int64_t gap_us = 0;
    if (uc->last_cap_end_us != NULL) {
        if (uc->burst_idx > 0U && *(uc->last_cap_end_us) > 0 &&
            cap_start_us > *(uc->last_cap_end_us)) {
            gap_us = cap_start_us - *(uc->last_cap_end_us);
        }
        *(uc->last_cap_end_us) = now_us;
    }

    uc->ts_us = now_us;
    uc->capture_us = cap_us;
    uc->gap_us = gap_us;
    uc->samples = count;
    uc->bytes_sent = 0U;
    uc->aborted = false;
    uc->abort_reason = NULL;
    uc->tx_err = ESP_OK;
    uc->heap_int_min = (uint32_t)heap_caps_get_minimum_free_size(
        MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);

    /* Pass 1: stats + running IQ8 CRC32 directly from Bank 0 (0 B heap alloc). */
    fg_dsp_iq_stats_t st;
    fg_dsp_iq_stats(words, count, &st);
    uint32_t iq8_crc = 0U;
    for (uint32_t off = 0U; off < count; off += USDR_CAP_CHUNK_SAMPLES) {
        if (uart_poll_stop(NULL)) {
            uc->aborted = true;
            uc->abort_reason = "operator_stop";
            return;
        }
        uint32_t n = (count - off > USDR_CAP_CHUNK_SAMPLES)
                         ? USDR_CAP_CHUNK_SAMPLES
                         : (count - off);
        iq8_crc = fg_dsp_pack_iq8_chunk(words + off, n, chunk, iq8_crc);
        fg_wdt_feed();
    }

    uc->crc32 = iq8_crc;
    uc->clipped = st.clipped;
    uc->clipping_pct = st.clipping_pct;
    uc->power_mean = st.power_mean;
    uc->heap_int_min = (uint32_t)heap_caps_get_minimum_free_size(
        MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    fg_wdt_feed();

    /* Pass 2: emit USDR_CAP_HDR, chunked IQ8 (I, -Q) bytes, and USDR_CAP_END. */
    uint32_t total_bytes = count * 2U;
    int hlen = snprintf(
        line_buf, sizeof(line_buf),
        "USDR_CAP_HDR burst_idx=%" PRIu32 " burst_total=%" PRIu32
        " seq=%" PRIu32 " ts_us=%" PRId64 " freq_mhz=%" PRIu32
        " rate_msps=%" PRIu32 " samples=%" PRIu32 " bytes=%" PRIu32
        " gain_mode=%s gain_code=%" PRId32 " iq_fmt=iq8_qneg"
        " clipped=%" PRIu32 " pll_in_window=%d crc32=%08" PRIx32
        " capture_us=%" PRId64 " gap_us=%" PRId64
        " heap_int_min=%" PRIu32 "\n",
        uc->burst_idx, uc->burst_total,
        uc->seq, uc->ts_us, uc->freq_mhz, uc->rate_msps, count, total_bytes,
        uc->gain_manual ? "manual" : "auto", uc->gain_code,
        st.clipped, uc->pll_in_window ? 1 : 0, iq8_crc, cap_us, gap_us,
        uc->heap_int_min);
    if (hlen > 0) {
        size_t n = ((size_t)hlen < sizeof(line_buf)) ? (size_t)hlen : (sizeof(line_buf) - 1U);
        bool hdr_aborted = false;
        esp_err_t herr = iq_transport_write_abortable(
            uc->transport, line_buf, n, uart_poll_stop, NULL, &hdr_aborted);
        if (hdr_aborted) {
            uc->aborted = true;
            uc->abort_reason = "operator_stop";
            return;
        }
        if (herr != ESP_OK) {
            uc->aborted = true;
            uc->abort_reason = (uc->transport == IQ_TRANSPORT_USB_SERIAL_JTAG &&
                                herr == ESP_ERR_INVALID_STATE)
                                   ? "usb_disconnect"
                                   : "tx_write_err";
            uc->tx_err = herr;
            return;
        }
    }

    for (uint32_t off = 0U; off < count; off += USDR_CAP_CHUNK_SAMPLES) {
        if (uart_poll_stop(NULL)) {
            uc->aborted = true;
            uc->abort_reason = "operator_stop";
            const char nl = '\n';
            (void)iq_transport_write_id(uc->transport, &nl, 1U);
            (void)iq_transport_flush_id(uc->transport,
                                        (uc->transport == IQ_TRANSPORT_USB_SERIAL_JTAG)
                                            ? USB_JTAG_FLUSH_MS
                                            : 200U);
            return;
        }
        uint32_t n = (count - off > USDR_CAP_CHUNK_SAMPLES)
                         ? USDR_CAP_CHUNK_SAMPLES
                         : (count - off);
        (void)fg_dsp_pack_iq8_chunk(words + off, n, chunk, 0U);
        bool chunk_aborted = false;
        esp_err_t werr = iq_transport_write_abortable(
            uc->transport, chunk, (size_t)n * 2U, uart_poll_stop, NULL, &chunk_aborted);
        if (chunk_aborted) {
            uc->aborted = true;
            uc->abort_reason = "operator_stop";
            const char nl = '\n';
            (void)iq_transport_write_id(uc->transport, &nl, 1U);
            (void)iq_transport_flush_id(uc->transport,
                                        (uc->transport == IQ_TRANSPORT_USB_SERIAL_JTAG)
                                            ? USB_JTAG_FLUSH_MS
                                            : 200U);
            return;
        }
        if (werr != ESP_OK) {
            uc->aborted = true;
            uc->abort_reason = (uc->transport == IQ_TRANSPORT_USB_SERIAL_JTAG &&
                                werr == ESP_ERR_INVALID_STATE)
                                   ? "usb_disconnect"
                                   : "tx_write_err";
            uc->tx_err = werr;
            return;
        }
        uc->bytes_sent += n * 2U;
        fg_wdt_feed();
        if (uc->transport == IQ_TRANSPORT_UART0) {
            console_baud_touch_activity();
        }
    }

    /* Flush binary IQ8 payload cleanly before emitting USDR_CAP_END (detects
     * USB host disconnect / stall before declaring burst complete). */
    if (uc->transport == IQ_TRANSPORT_USB_SERIAL_JTAG) {
        esp_err_t pre_ferr = iq_transport_flush_id(uc->transport, USB_JTAG_FLUSH_MS);
        if (pre_ferr != ESP_OK) {
            uc->aborted = true;
            uc->abort_reason = (pre_ferr == ESP_ERR_INVALID_STATE)
                                   ? "usb_disconnect"
                                   : "tx_write_err";
            uc->tx_err = pre_ferr;
            return;
        }
    }

    radio_guard_status_t g = radio_hal_check_guard(false);
    uc->guard_ok = g.all_ok;
    int elen = snprintf(
        line_buf, sizeof(line_buf),
        "USDR_CAP_END ok=%d burst_idx=%" PRIu32 " burst_total=%" PRIu32
        " seq=%" PRIu32 " samples=%" PRIu32 " bytes=%" PRIu32
        " crc32=%08" PRIx32 " guard_ok=%d transport=%s\n",
        uc->guard_ok ? 1 : 0, uc->burst_idx, uc->burst_total,
        uc->seq, count, total_bytes, iq8_crc,
        g.all_ok ? 1 : 0, iq_transport_name(uc->transport));
    if (elen > 0) {
        size_t n = ((size_t)elen < sizeof(line_buf)) ? (size_t)elen : (sizeof(line_buf) - 1U);
        bool end_aborted = false;
        esp_err_t eerr = iq_transport_write_abortable(
            uc->transport, line_buf, n, uart_poll_stop, NULL, &end_aborted);
        if (end_aborted) {
            uc->aborted = true;
            uc->abort_reason = "operator_stop";
            return;
        }
        if (eerr != ESP_OK) {
            uc->aborted = true;
            uc->abort_reason = (uc->transport == IQ_TRANSPORT_USB_SERIAL_JTAG &&
                                eerr == ESP_ERR_INVALID_STATE)
                                   ? "usb_disconnect"
                                   : "tx_write_err";
            uc->tx_err = eerr;
            return;
        }
    }
    uint32_t end_flush_ms = (uc->transport == IQ_TRANSPORT_USB_SERIAL_JTAG)
                                ? USB_JTAG_FLUSH_MS
                                : 1000U;
    esp_err_t end_ferr = iq_transport_flush_id(uc->transport, end_flush_ms);
    if (uc->transport == IQ_TRANSPORT_USB_SERIAL_JTAG && end_ferr != ESP_OK) {
        uc->aborted = true;
        uc->abort_reason = (end_ferr == ESP_ERR_INVALID_STATE)
                               ? "usb_disconnect"
                               : "tx_write_err";
        uc->tx_err = end_ferr;
        return;
    }
    uc->emitted = true;
}

static void cmd_usdr_cap(char *args)
{
    uint32_t freq = 0U;
    uint32_t samples = 0U;
    uint32_t rate = 16U;
    int32_t gain = SDR_RX_GAIN_AUTO;
    uint32_t bursts = 1U;
    const char *tx_str = NULL;

    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "freq", &freq)) continue;
        if (parse_u32_kv(tok, "samples", &samples)) continue;
        if (parse_u32_kv(tok, "rate", &rate)) continue;
        if (parse_gain_kv(tok, &gain)) continue;
        if (parse_u32_kv(tok, "bursts", &bursts)) continue;
        if (parse_str_kv(tok, "tx", &tx_str)) continue;
        replyf("UERR code=EINVAL msg=bad_usdr_cap_arg:%s\n", tok);
        return;
    }

    if (freq < SDR_RX_FREQ_MIN_MHZ || freq > SDR_RX_FREQ_MAX_MHZ ||
        samples < SDR_RX_SAMPLES_MIN || samples > SDR_RX_SAMPLES_MAX ||
        (rate != 80U && rate != 40U && rate != 16U) ||
        bursts < 1U || bursts > USDR_CAP_MAX_BURSTS) {
        replyf("UERR code=EINVAL msg=usdr_cap_range\n");
        return;
    }

    iq_transport_id_t transport = g_active_console_id;
    if (tx_str != NULL) {
        if (!iq_transport_parse(tx_str, &transport)) {
            replyf("UERR code=EINVAL msg=bad_iq_transport:%s\n", tx_str);
            return;
        }
        if (!iq_transport_is_available(transport)) {
            replyf("UERR code=ENOTSUP msg=iq_transport_unavailable:%s\n", tx_str);
            return;
        }
    } else if (!iq_transport_is_available(transport)) {
        replyf("UERR code=ENOTSUP msg=iq_transport_unavailable:%s\n",
               iq_transport_name(transport));
        return;
    }

    fg_wdt_feed();
    console_poll_reset();

    if (fg_fault_is_rf_uncertain()) {
        radio_hal_mem_t m;
        radio_hal_get_mem(&m);
        replyf("USDR_CAP_END ok=0 seq=%" PRIu32 " samples=0 bytes=0 crc32=00000000"
               " guard_ok=%d step=rf_uncertain err=%d\n",
               s_usdr_cap_seq, m.guard.all_ok ? 1 : 0, (int)ESP_ERR_INVALID_STATE);
        replyf("USDR_CAP_SUMMARY ok=0 aborted=0 reason=rf_uncertain"
               " bursts_completed=0 burst_total=%" PRIu32
               " total_samples=0 total_bytes=0 capture_us_sum=0 gap_us_sum=0 wall_us=0"
               " guard_ok=%d rf_owner=%s rf_uncertain=1 heap_int_min=%" PRIu32 "\n",
               bursts, m.guard.all_ok ? 1 : 0, current_rf_owner_name(), m.heap_int_min);
        return;
    }

    sdr_rx_session_t sess;
    esp_err_t err = sdr_rx_session_open(&sess, freq, rate, gain);
    if (err != ESP_OK) {
        radio_hal_mem_t m;
        radio_hal_get_mem(&m);
        replyf("USDR_CAP_END ok=0 seq=%" PRIu32 " samples=0 bytes=0 crc32=00000000"
               " guard_ok=%d step=hal_acquire err=%d\n",
               s_usdr_cap_seq, m.guard.all_ok ? 1 : 0, (int)err);
        replyf("USDR_CAP_SUMMARY ok=0 aborted=0 reason=hal_acquire"
               " bursts_completed=0 burst_total=%" PRIu32
               " total_samples=0 total_bytes=0 capture_us_sum=0 gap_us_sum=0 wall_us=0"
               " guard_ok=%d rf_owner=%s rf_uncertain=%d heap_int_min=%" PRIu32 "\n",
               bursts, m.guard.all_ok ? 1 : 0, current_rf_owner_name(),
               fg_fault_is_rf_uncertain() ? 1 : 0, m.heap_int_min);
        return;
    }

    fg_fault_set_stage(FG_SVC_SDR_RX, FG_STAGE_SDR_RUN, sess.lease_id,
                       (uint8_t)RADIO_OWNER_SDR_RX, fg_tx_gate_is_armed());

    bool all_ok = true;
    bool rf_fault = false;
    bool aborted = false;
    const char *step = "ok";
    const char *abort_reason = "operator_stop";
    esp_err_t abort_err = ESP_OK;
    uint32_t abort_burst_idx = 0U;
    uint32_t abort_seq = s_usdr_cap_seq;
    uint32_t abort_bytes_sent = 0U;
    uint32_t abort_bytes_expected = samples * 2U;

    uint32_t bursts_completed = 0U;
    uint32_t total_samples = 0U;
    uint32_t total_bytes = 0U;
    int64_t capture_us_sum = 0;
    int64_t gap_us_sum = 0;
    int64_t first_cap_start_us = 0;
    int64_t last_cap_end_us = 0;

    usdr_cap_ctx_t last_uc;
    memset(&last_uc, 0, sizeof(last_uc));
    bool have_last = false;

    for (uint32_t b = 0U; b < bursts; b++) {
        fg_wdt_feed();
        console_baud_touch_activity();
        if (uart_poll_stop(NULL)) {
            aborted = true;
            abort_reason = "operator_stop";
            abort_err = ESP_OK;
            abort_burst_idx = b;
            abort_seq = s_usdr_cap_seq;
            abort_bytes_sent = 0U;
            abort_bytes_expected = samples * 2U;
            step = "cancelled";
            break;
        }
        usdr_cap_ctx_t uc;
        memset(&uc, 0, sizeof(uc));
        uc.burst_idx = b;
        uc.burst_total = bursts;
        uc.seq = s_usdr_cap_seq++;
        uc.freq_mhz = sess.freq_mhz;
        uc.rate_msps = sess.rate_msps;
        uc.gain_manual = sess.gain_manual;
        uc.gain_code = sess.gain_code;
        uc.pll_in_window = sess.pll_in_window;
        uc.last_cap_end_us = &last_cap_end_us;
        uc.transport = transport;

        int64_t cap_us = 0;
        uint32_t sentinel_hits = 0U;
        err = sdr_rx_session_capture(&sess, samples, usdr_cap_burst_cb, &uc,
                                     &cap_us, &sentinel_hits);
        if (uc.aborted) {
            aborted = true;
            abort_reason = (uc.abort_reason != NULL) ? uc.abort_reason : "operator_stop";
            abort_err = uc.tx_err;
            abort_burst_idx = b;
            abort_seq = uc.seq;
            abort_bytes_sent = uc.bytes_sent;
            abort_bytes_expected = samples * 2U;
            step = abort_reason;
            break;
        }
        if (err != ESP_OK || !uc.emitted) {
            all_ok = false;
            rf_fault = true;
            if (err == ESP_ERR_TIMEOUT) {
                step = "dump_timeout";
            } else if (err == ESP_ERR_INVALID_RESPONSE) {
                step = "sentinel_left";
            } else {
                step = "capture_err";
            }
            radio_guard_status_t g = radio_hal_check_guard(false);
            replyf("USDR_CAP_END ok=0 burst_idx=%" PRIu32 " burst_total=%" PRIu32
                   " seq=%" PRIu32 " samples=0 bytes=0 crc32=00000000"
                   " guard_ok=%d step=%s err=%d\n",
                   b, bursts, uc.seq, g.all_ok ? 1 : 0, step, (int)err);
            break;
        }
        if (!uc.guard_ok) {
            all_ok = false;
            rf_fault = true;
            step = "guard_fail";
        }
        if (bursts_completed == 0U) {
            first_cap_start_us = uc.ts_us - uc.capture_us;
        }
        bursts_completed++;
        total_samples += uc.samples;
        total_bytes += uc.samples * 2U;
        capture_us_sum += uc.capture_us;
        gap_us_sum += uc.gap_us;
        last_uc = uc;
        have_last = true;
    }

    /* Always release SDR session and restore rf_owner=IDLE; operator cancel NEVER
     * marks rf_uncertain=1 or increments RF hardware faults. */
    radio_guard_status_t close_guard = {0};
    bool lease_ok = !rf_fault && all_ok;
    esp_err_t close_err = sdr_rx_session_close(
        &sess, lease_ok, aborted ? abort_reason : (all_ok ? "usdr_cap" : step), &close_guard);
    radio_hal_status_t hal_st;
    radio_hal_get_status(&hal_st);
    if (close_err != ESP_OK || hal_st.owner == RADIO_OWNER_SDR_RX) {
        (void)radio_hal_release(RADIO_OWNER_SDR_RX, false, "usdr_cap_fallback");
        radio_hal_get_status(&hal_st);
    }
    fg_fault_set_idle();
    fg_wdt_feed();

    radio_hal_mem_t mem_end;
    radio_hal_get_mem(&mem_end);
    int64_t wall_us = (bursts_completed > 0U && last_cap_end_us >= first_cap_start_us)
                          ? (last_cap_end_us - first_cap_start_us)
                          : 0;
    const char *owner_name = radio_hal_owner_name(hal_st.owner);
    bool rf_unc = fg_fault_is_rf_uncertain();
    bool guard_ok = close_guard.all_ok && mem_end.guard.all_ok;
    bool summary_ok = all_ok && !aborted && guard_ok && (hal_st.owner == RADIO_OWNER_IDLE);

    if (aborted) {
        replyf("USDR_CAP_ABORT burst_idx=%" PRIu32 " burst_total=%" PRIu32
               " seq=%" PRIu32 " bursts_completed=%" PRIu32
               " bytes_sent=%" PRIu32 " bytes_expected=%" PRIu32
               " reason=%s err=%d rf_owner=%s rf_uncertain=%d"
               " heap_int_min=%" PRIu32 "\n",
               abort_burst_idx, bursts, abort_seq, bursts_completed,
               abort_bytes_sent, abort_bytes_expected,
               abort_reason, (int)abort_err, owner_name, rf_unc ? 1 : 0,
               mem_end.heap_int_min);
        replyf("USDR_CAP_DONE ok=0 aborted=1 reason=%s"
               " bursts_completed=%" PRIu32 " burst_total=%" PRIu32
               " total_samples=%" PRIu32 " total_bytes=%" PRIu32
               " capture_us_sum=%" PRId64 " gap_us_sum=%" PRId64
               " wall_us=%" PRId64 " guard_ok=%d rf_owner=%s"
               " rf_uncertain=%d heap_int_min=%" PRIu32 "\n",
               abort_reason, bursts_completed, bursts,
               total_samples, total_bytes, capture_us_sum, gap_us_sum, wall_us,
               guard_ok ? 1 : 0, owner_name, rf_unc ? 1 : 0, mem_end.heap_int_min);
    }

    replyf("USDR_CAP_SUMMARY ok=%d aborted=%d reason=%s"
           " bursts_completed=%" PRIu32 " burst_total=%" PRIu32
           " total_samples=%" PRIu32 " total_bytes=%" PRIu32
           " capture_us_sum=%" PRId64 " gap_us_sum=%" PRId64
           " wall_us=%" PRId64 " guard_ok=%d rf_owner=%s"
           " rf_uncertain=%d heap_int_min=%" PRIu32 " transport=%s\n",
           summary_ok ? 1 : 0, aborted ? 1 : 0,
           aborted ? abort_reason : step,
           bursts_completed, bursts, total_samples, total_bytes,
           capture_us_sum, gap_us_sum, wall_us,
           guard_ok ? 1 : 0, owner_name, rf_unc ? 1 : 0, mem_end.heap_int_min,
           iq_transport_name(transport));

    if (have_last) {
        obs_v1_t obs;
        memset(&obs, 0, sizeof(obs));
        obs.source_kind = OBS_SRC_SDR_RX;
        obs.ts_us = last_uc.ts_us;
        obs.freq_mhz = last_uc.freq_mhz;
        obs.bw_khz = last_uc.rate_msps * 1000U;
        obs.sample_rate_hz = last_uc.rate_msps * 1000000U;
        snprintf(obs.gain_mode, sizeof(obs.gain_mode), "%s",
                 last_uc.gain_manual ? "manual" : "auto");
        obs.gain_code = last_uc.gain_code;
        obs.power_val = (float)last_uc.power_mean;
        snprintf(obs.power_unit, sizeof(obs.power_unit), "%s", "code2");
        obs.clipping_pct = last_uc.clipping_pct;
        obs.capture_us = last_uc.capture_us;
        obs.requested_us = (last_uc.rate_msps > 0U)
                               ? ((int64_t)last_uc.samples / (int64_t)last_uc.rate_msps)
                               : 0;
        snprintf(obs.calibration, sizeof(obs.calibration), "%s", "uncalibrated");
        obs.valid = summary_ok;
        obs.crc32 = last_uc.crc32;
        (void)obs_record(&obs, NULL);
    }
}

static void cmd_usdr(char *args)
{
    uint32_t freq = 0;
    uint32_t samples = 0;
    uint32_t rate = 80U;
    int32_t gain = SDR_RX_GAIN_AUTO;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "freq", &freq)) continue;
        if (parse_u32_kv(tok, "samples", &samples)) continue;
        if (parse_u32_kv(tok, "rate", &rate)) continue;
        if (parse_gain_kv(tok, &gain)) continue;
        replyf("UERR code=EINVAL msg=bad_usdr_arg:%s\n", tok);
        return;
    }
    if (freq < SDR_RX_FREQ_MIN_MHZ || freq > SDR_RX_FREQ_MAX_MHZ ||
        samples < SDR_RX_SAMPLES_MIN || samples > SDR_RX_SAMPLES_MAX ||
        (rate != 80U && rate != 40U && rate != 16U)) {
        replyf("UERR code=EINVAL msg=usdr_range\n");
        return;
    }
    sdr_rx_result_t res;
    (void)run_sdr_rx_guarded(freq, samples, rate, gain, &res);
    print_sdr_result(&res);
}

static void cmd_ucycle(char *args)
{
    uint32_t count = 0;
    uint32_t channel = 6U;
    uint32_t ms = 1000U;
    uint32_t freq = 2437U;
    uint32_t samples = 4096U;
    uint32_t rate = 80U;
    int32_t gain = SDR_RX_GAIN_AUTO;
    const char *order = "wifi_first";

    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "count", &count)) continue;
        if (parse_u32_kv(tok, "channel", &channel)) continue;
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        if (parse_u32_kv(tok, "freq", &freq)) continue;
        if (parse_u32_kv(tok, "samples", &samples)) continue;
        if (parse_u32_kv(tok, "rate", &rate)) continue;
        if (parse_gain_kv(tok, &gain)) continue;
        if (parse_str_kv(tok, "order", &order)) continue;
        replyf("UERR code=EINVAL msg=bad_ucycle_arg:%s\n", tok);
        return;
    }

    bool sdr_first = false;
    if (strcmp(order, "wifi_first") == 0) {
        sdr_first = false;
    } else if (strcmp(order, "sdr_first") == 0) {
        sdr_first = true;
    } else {
        replyf("UERR code=EINVAL msg=bad_order\n");
        return;
    }

    if (count < 1U || count > 50U || channel < 1U || channel > 14U ||
        ms < 100U || ms > 5000U ||
        freq < SDR_RX_FREQ_MIN_MHZ || freq > SDR_RX_FREQ_MAX_MHZ ||
        samples < SDR_RX_SAMPLES_MIN || samples > SDR_RX_SAMPLES_MAX ||
        (rate != 80U && rate != 40U && rate != 16U)) {
        replyf("UERR code=EINVAL msg=ucycle_range\n");
        return;
    }

    radio_hal_mem_t mem_start;
    radio_hal_get_mem(&mem_start);
    uint32_t wifi_runs = 0, wifi_ok = 0, sdr_runs = 0, sdr_ok = 0;
    bool guard_all_ok = mem_start.guard.all_ok;

    for (uint32_t i = 1; i <= count; i++) {
        fg_wdt_feed();
        if (fg_fault_is_rf_uncertain()) {
            break;
        }
        if (!sdr_first) {
            wifi_rx_result_t wr;
            replyf("UEVT cycle=%" PRIu32 " phase=wifi_rx\n", i);
            (void)wifi_rx_run((uint8_t)channel, ms, &wr);
            print_wifi_result(&wr);
            wifi_runs++;
            if (wr.ok) wifi_ok++;
            if (!wr.guard.all_ok) guard_all_ok = false;

            sdr_rx_result_t sr;
            replyf("UEVT cycle=%" PRIu32 " phase=sdr_rx\n", i);
            (void)run_sdr_rx_guarded(freq, samples, rate, gain, &sr);
            print_sdr_result(&sr);
            sdr_runs++;
            if (sr.ok) sdr_ok++;
            if (!sr.guard.all_ok) guard_all_ok = false;
        } else {
            sdr_rx_result_t sr;
            replyf("UEVT cycle=%" PRIu32 " phase=sdr_rx\n", i);
            (void)run_sdr_rx_guarded(freq, samples, rate, gain, &sr);
            print_sdr_result(&sr);
            sdr_runs++;
            if (sr.ok) sdr_ok++;
            if (!sr.guard.all_ok) guard_all_ok = false;

            wifi_rx_result_t wr;
            replyf("UEVT cycle=%" PRIu32 " phase=wifi_rx\n", i);
            (void)wifi_rx_run((uint8_t)channel, ms, &wr);
            print_wifi_result(&wr);
            wifi_runs++;
            if (wr.ok) wifi_ok++;
            if (!wr.guard.all_ok) guard_all_ok = false;
        }
    }

    /* Trailing leg closes the A->B->A sandwich without reboot. */
    fg_wdt_feed();
    if (!sdr_first) {
        wifi_rx_result_t wr;
        replyf("UEVT cycle=tail phase=wifi_rx\n");
        (void)wifi_rx_run((uint8_t)channel, ms, &wr);
        print_wifi_result(&wr);
        wifi_runs++;
        if (wr.ok) wifi_ok++;
        if (!wr.guard.all_ok) guard_all_ok = false;
    } else {
        sdr_rx_result_t sr;
        replyf("UEVT cycle=tail phase=sdr_rx\n");
        (void)run_sdr_rx_guarded(freq, samples, rate, gain, &sr);
        print_sdr_result(&sr);
        sdr_runs++;
        if (sr.ok) sdr_ok++;
        if (!sr.guard.all_ok) guard_all_ok = false;
    }

    radio_hal_mem_t mem_end;
    radio_hal_get_mem(&mem_end);
    radio_hal_status_t st;
    radio_hal_get_status(&st);
    if (!mem_end.guard.all_ok) guard_all_ok = false;

    int64_t heap_delta = (int64_t)mem_end.heap_int_free - (int64_t)mem_start.heap_int_free;
    bool ok = (wifi_ok == wifi_runs) && (sdr_ok == sdr_runs) && guard_all_ok && (st.owner == RADIO_OWNER_IDLE);

    replyf("UCYCLE ok=%d count=%" PRIu32 " order=%s"
           " wifi_runs=%" PRIu32 " wifi_ok=%" PRIu32
           " sdr_runs=%" PRIu32 " sdr_ok=%" PRIu32
           " overlap_rejects=%" PRIu32 " fault_count=%" PRIu32 " cleanup_count=%" PRIu32
           " heap_int_start=%" PRIu32 " heap_int_end=%" PRIu32
           " heap_int_delta=%" PRId64 " heap_int_min=%" PRIu32
           " guard_ok=%d\n",
           ok ? 1 : 0, count, order,
           wifi_runs, wifi_ok, sdr_runs, sdr_ok,
           st.overlap_rejects, st.fault_count, st.cleanup_count,
           mem_start.heap_int_free, mem_end.heap_int_free,
           heap_delta, mem_end.heap_int_min,
           guard_all_ok ? 1 : 0);
}

static void cmd_ulease_test(void)
{
    uint32_t lid = 0;
    esp_err_t e1 = radio_hal_acquire(RADIO_OWNER_WIFI_RX, &lid, "test_hold");
    esp_err_t e2 = radio_hal_acquire(RADIO_OWNER_SDR_RX, NULL, "test_overlap");
    esp_err_t e3 = radio_hal_release(RADIO_OWNER_SDR_RX, true, "test_wrong_owner");
    esp_err_t e4 = radio_hal_release(RADIO_OWNER_WIFI_RX, true, "test_clean");

    radio_hal_status_t st;
    radio_hal_get_status(&st);

    bool sdr_blocked = (e2 == ESP_ERR_INVALID_STATE);
    bool wrong_rel_blocked = (e3 == ESP_ERR_INVALID_STATE);
    bool ok = (e1 == ESP_OK) && sdr_blocked && wrong_rel_blocked && (e4 == ESP_OK) &&
              (st.owner == RADIO_OWNER_IDLE);

    replyf("ULEASE_TEST ok=%d sdr_blocked=%d wrong_rel_blocked=%d overlap_rejects=%" PRIu32 " owner=%s\n",
           ok ? 1 : 0, sdr_blocked ? 1 : 0, wrong_rel_blocked ? 1 : 0,
           st.overlap_rejects, radio_hal_owner_name(st.owner));
}

static uint32_t channel_to_mhz(uint32_t ch)
{
    if (ch == 14U) return 2484U;
    if (ch >= 1U && ch <= 13U) return 2407U + ch * 5U;
    return 0U;
}

/* ---------- Real sdr_rx-backed fg_phy_host_ops_t (in-callback boxcar decimation) ---------- */

typedef struct {
    uint32_t freq_mhz;
    int32_t gain_code;
    uint32_t raw_samples;   /* 8542 for LTE (16->1.92 MS/s), 4271 for NR (16->3.84 MS/s) */
    uint32_t ratio_num;     /* 25 */
    uint32_t ratio_den;     /* 3 for LTE, 6 for NR */
    int64_t capture_us;
    uint32_t dec_got;
    uint32_t *out_words;
    size_t max_words;
} sdr_decim_ctx_t;

static uint32_t pack_s10_word(int32_t iv, int32_t qv)
{
    if (iv > 511) iv = 511;
    if (iv < -512) iv = -512;
    if (qv > 511) qv = 511;
    if (qv < -512) qv = -512;
    return (((uint32_t)(iv & 0x3ff)) << 10U) | ((uint32_t)(qv & 0x3ff));
}

static void sdr_decim_burst_cb(const uint32_t *raw, uint32_t count, int64_t cap_us, void *ctx)
{
    sdr_decim_ctx_t *dc = (sdr_decim_ctx_t *)ctx;
    dc->capture_us = cap_us;
    dc->dec_got = 0U;
    if (dc->out_words == NULL || dc->max_words == 0U || dc->ratio_den == 0U) {
        return;
    }
    const size_t n_out = (dc->max_words < 1024U) ? dc->max_words : 1024U;
    for (size_t j = 0U; j < n_out; j++) {
        uint32_t i0 = (uint32_t)(((uint64_t)j * dc->ratio_num) / dc->ratio_den);
        uint32_t i1 = (uint32_t)(((uint64_t)(j + 1U) * dc->ratio_num) / dc->ratio_den);
        if (i1 > count) i1 = count;
        if (i0 >= i1) break;
        int32_t si = 0, sq = 0;
        int32_t cnt = 0;
        for (uint32_t k = i0; k < i1; k++) {
            si += (int32_t)fg_dsp_unpack_i(raw[k]);
            sq += (int32_t)fg_dsp_unpack_q(raw[k]);
            cnt++;
        }
        dc->out_words[j] = pack_s10_word(si / cnt, sq / cnt);
        dc->dec_got++;
    }
}

static fg_phy_status_t phy_host_acquire(void *ctx, uint32_t freq_khz, uint32_t rate_hz, int32_t gain_code)
{
    (void)rate_hz;
    sdr_decim_ctx_t *dc = (sdr_decim_ctx_t *)ctx;
    dc->freq_mhz = freq_khz / 1000U;
    dc->gain_code = gain_code;
    return FG_PHY_OK;
}

static fg_phy_status_t phy_host_capture(void *ctx, uint32_t *out_words, size_t max_words, size_t *got_words)
{
    fg_wdt_feed();
    if (fg_fault_is_rf_uncertain()) {
        if (got_words != NULL) *got_words = 0U;
        return FG_PHY_ERR_BUSY;
    }
    sdr_decim_ctx_t *dc = (sdr_decim_ctx_t *)ctx;
    dc->out_words = out_words;
    dc->max_words = max_words;
    dc->dec_got = 0U;
    sdr_rx_result_t sr;
    /* Capture directly into bank 0 at 16 MS/s and decimate inside callback (zero 64 KiB heap copy). */
    fg_fault_set_stage(FG_SVC_SDR_RX, FG_STAGE_CELL_SCAN, 0U,
                       (uint8_t)RADIO_OWNER_SDR_RX, fg_tx_gate_is_armed());
    esp_err_t err = sdr_rx_capture_cb(dc->freq_mhz, dc->raw_samples, 16U,
                                      dc->gain_code, sdr_decim_burst_cb, dc, &sr);
    fg_fault_set_idle();
    fg_wdt_feed();
    if (got_words != NULL) {
        *got_words = dc->dec_got;
    }
    if (err == ESP_ERR_INVALID_STATE) return FG_PHY_ERR_BUSY;
    if (err == ESP_ERR_TIMEOUT) return FG_PHY_ERR_TIMEOUT;
    if (err != ESP_OK) return FG_PHY_ERR_ARG;
    return FG_PHY_OK;
}

static void phy_host_release(void *ctx)
{
    (void)ctx; /* sdr_rx_capture_cb already restores hardware and releases SDR_RX lease. */
}

static int64_t phy_host_now_us(void *ctx)
{
    (void)ctx;
    return esp_timer_get_time();
}

static fg_phy_status_t run_cell_scan(bool is_nr, uint32_t freq_mhz, int32_t gain_code,
                                     fg_cell_obs_t *obs_out, int64_t *cap_us_out,
                                     int64_t *elapsed_us_out)
{
    size_t scratch_len = is_nr ? fg_nr_rx_scratch_bytes() : fg_lte_rx_scratch_bytes();
    uint8_t *sbuf = (uint8_t *)malloc(scratch_len);
    if (sbuf == NULL) {
        return FG_PHY_ERR_NOMEM;
    }
    fg_phy_scratch_t scratch = {.ptr = sbuf, .len_bytes = scratch_len, .align_bytes = 4U};
    sdr_decim_ctx_t dctx = {
        .freq_mhz = freq_mhz,
        .gain_code = gain_code,
        .raw_samples = is_nr ? 4271U : 8542U,
        .ratio_num = 25U,
        .ratio_den = is_nr ? 6U : 3U,
    };
    fg_phy_host_ops_t host = {
        .ctx = &dctx,
        .acquire_rf = phy_host_acquire,
        .capture_iq = phy_host_capture,
        .release_rf = phy_host_release,
        .now_us = phy_host_now_us,
    };
    fg_cell_scan_cfg_t cfg = {
        .center_freq_khz = freq_mhz * 1000U,
        .sample_rate_hz = is_nr ? FG_NR_SAMPLE_RATE_HZ : FG_LTE_PSS_SAMPLE_RATE_HZ,
        .bw_khz = is_nr ? 5000U : 10000U,
        .dwell_ms = 10U,
        .gain_code = gain_code,
        .max_cells = 1U,
    };

    int64_t t0 = esp_timer_get_time();
    size_t got = 0U;
    fg_phy_status_t st = is_nr
                             ? fg_nr_rx_scan(&host, &cfg, &scratch, obs_out, &got)
                             : fg_lte_rx_scan(&host, &cfg, &scratch, obs_out, &got);
    if (elapsed_us_out != NULL) *elapsed_us_out = esp_timer_get_time() - t0;
    if (cap_us_out != NULL) *cap_us_out = dctx.capture_us;
    free(sbuf);
    return (st == FG_PHY_OK && got > 0U) ? FG_PHY_OK : st;
}

static esp_err_t rk_backend_exec(const rk_task_record_t *task, uint32_t *obs_id_out, void *ctx)
{
    (void)ctx;
    fg_wdt_feed();
    if (task->type != RK_TASK_FAKE_VEC && fg_fault_is_rf_uncertain()) {
        return ESP_ERR_INVALID_STATE;
    }
    obs_v1_t obs;
    memset(&obs, 0, sizeof(obs));
    obs.boot_id = task->boot_id;
    obs.task_id = task->task_id;
    snprintf(obs.calibration, sizeof(obs.calibration), "%s", "uncalibrated");

    if (task->type == RK_TASK_WIFI_RX) {
        wifi_rx_result_t wr;
        esp_err_t err = wifi_rx_run((uint8_t)task->spec.channel, task->spec.duration_ms, &wr);
        obs.source_kind = OBS_SRC_WIFI_RX;
        obs.freq_mhz = channel_to_mhz(task->spec.channel);
        obs.bw_khz = 20000U;
        snprintf(obs.gain_mode, sizeof(obs.gain_mode), "%s", "auto");
        snprintf(obs.power_unit, sizeof(obs.power_unit), "%s", "rssi_dbm");
        obs.power_val = (wr.rssi_count > 0U) ? ((float)wr.rssi_sum / (float)wr.rssi_count) : 0.0f;
        obs.capture_us = wr.capture_us;
        obs.requested_us = (int64_t)task->spec.duration_ms * 1000LL;
        obs.valid = wr.ok;
        (void)obs_record(&obs, obs_id_out);
        return err;
    }

    if (task->type == RK_TASK_SDR_RX || task->type == RK_TASK_SDR_SPEC || task->type == RK_TASK_SDR_POWER) {
        uint32_t samples = (task->spec.samples >= 256U) ? task->spec.samples : 1024U;
        sdr_rx_result_t sr;
        esp_err_t err = run_sdr_rx_guarded(task->spec.freq_mhz, samples, task->spec.rate_msps,
                                           task->spec.gain_code, &sr);
        obs.source_kind = OBS_SRC_SDR_RX;
        obs.freq_mhz = sr.freq_mhz;
        obs.bw_khz = sr.rate_msps * 1000U;
        obs.sample_rate_hz = sr.rate_msps * 1000000U;
        snprintf(obs.gain_mode, sizeof(obs.gain_mode), "%s", sr.gain_manual ? "manual" : "auto");
        obs.gain_code = sr.gain_code;
        obs.power_val = (float)sr.power_mean;
        snprintf(obs.power_unit, sizeof(obs.power_unit), "%s", "code2");
        obs.clipping_pct = (samples > 0U) ? (100.0f * (float)sr.clipped / (float)samples) : 0.0f;
        obs.capture_us = sr.capture_us;
        obs.requested_us = (sr.rate_msps > 0U) ? ((int64_t)samples / (int64_t)sr.rate_msps) : 0;
        obs.valid = sr.ok;
        obs.crc32 = sr.crc32;
        (void)obs_record(&obs, obs_id_out);
        return err;
    }

    if (task->type == RK_TASK_BLE_RX) {
        ble_rx_result_t br;
        esp_err_t err = ble_rx_run(task->spec.duration_ms, &br);
        obs.source_kind = OBS_SRC_BLE_RX;
        obs.freq_mhz = 2402U;
        obs.bw_khz = 2000U;
        snprintf(obs.gain_mode, sizeof(obs.gain_mode), "%s", "auto");
        snprintf(obs.power_unit, sizeof(obs.power_unit), "%s", "rssi_dbm");
        obs.power_val = (br.rssi_count > 0U) ? ((float)br.rssi_sum / (float)br.rssi_count) : 0.0f;
        obs.capture_us = br.capture_us;
        obs.requested_us = (int64_t)task->spec.duration_ms * 1000LL;
        obs.valid = br.ok;
        (void)obs_record(&obs, obs_id_out);
        return err;
    }

    if (task->type == RK_TASK_LTE_RX || task->type == RK_TASK_NR_RX) {
        bool is_nr = (task->type == RK_TASK_NR_RX);
        fg_cell_obs_t cell;
        memset(&cell, 0, sizeof(cell));
        int64_t cap_us = 0, el_us = 0;
        fg_phy_status_t st = run_cell_scan(is_nr, task->spec.freq_mhz, task->spec.gain_code,
                                           &cell, &cap_us, &el_us);
        obs.source_kind = is_nr ? OBS_SRC_NR_RX : OBS_SRC_LTE_RX;
        obs.freq_mhz = task->spec.freq_mhz;
        obs.bw_khz = is_nr ? 5000U : 10000U;
        obs.sample_rate_hz = is_nr ? FG_NR_SAMPLE_RATE_HZ : FG_LTE_PSS_SAMPLE_RATE_HZ;
        snprintf(obs.gain_mode, sizeof(obs.gain_mode), "%s",
                 (task->spec.gain_code >= 0) ? "manual" : "auto");
        obs.gain_code = task->spec.gain_code;
        obs.snr_val = (float)cell.snr_x10_db / 10.0f;
        snprintf(obs.power_unit, sizeof(obs.power_unit), "%s", "db_rel");
        obs.capture_us = cap_us;
        obs.requested_us = is_nr ? 267 : 533;
        obs.valid = (st == FG_PHY_OK && cell.valid != 0U);
        obs.crc32 = cell.crc32;
        (void)obs_record(&obs, obs_id_out);
        if (st == FG_PHY_OK || st == FG_PHY_ERR_NO_SYNC) return ESP_OK;
        if (st == FG_PHY_ERR_BUSY) return ESP_ERR_INVALID_STATE;
        if (st == FG_PHY_ERR_NOMEM) return ESP_ERR_NO_MEM;
        return ESP_FAIL;
    }

    if (task->type == RK_TASK_FAKE_VEC) {
        obs.source_kind = OBS_SRC_FAKE_VEC;
        obs.freq_mhz = 2437U;
        obs.bw_khz = 20000U;
        obs.sample_rate_hz = 16000000U;
        snprintf(obs.gain_mode, sizeof(obs.gain_mode), "%s", "na");
        snprintf(obs.power_unit, sizeof(obs.power_unit), "%s", "db_rel");
        obs.power_val = 42.0f;
        obs.capture_us = 256;
        obs.requested_us = 256;
        obs.valid = true;
        (void)obs_record(&obs, obs_id_out);
        return ESP_OK;
    }

    return ESP_ERR_NOT_SUPPORTED;
}

static void print_task_kv(const rk_task_record_t *t)
{
    replyf("UTASK task_id=%" PRIu32 " session_id=%" PRIu32 " boot_id=%08" PRIx32
           " seq=%" PRIu32 " type=%s state=%s obs_id=%" PRIu32 " err=%" PRId32
           " deadline_ms=%" PRIu32 " deadline_missed=%d\n",
           t->task_id, t->session_id, t->boot_id, t->seq,
           rk_type_name(t->type), rk_state_name(t->state),
           t->obs_id, t->err, t->deadline_ms, t->deadline_missed ? 1 : 0);
}

static void cmd_utask(char *args)
{
    char *save = NULL;
    char *sub = strtok_r(args, " \t", &save);
    if (sub == NULL) {
        replyf("UERR code=EINVAL msg=utask_subcmd\n");
        return;
    }
    if (strcmp(sub, "stats") == 0) {
        rk_stats_t st;
        rk_get_stats(&st);
        replyf("UTASK stats admitted=%" PRIu32 " rejected=%" PRIu32
               " completed=%" PRIu32 " failed=%" PRIu32 " canceled=%" PRIu32
               " deadline_misses=%" PRIu32 " restoration_failures=%" PRIu32
               " queue_depth=%" PRIu32 " queue_peak=%" PRIu32 "\n",
               st.admitted, st.rejected, st.completed, st.failed, st.canceled,
               st.deadline_misses, st.restoration_failures, st.queue_depth, st.queue_peak);
        return;
    }
    if (strcmp(sub, "list") == 0) {
        rk_task_record_t items[RK_MAX_TASKS];
        size_t n = rk_list_tasks(items, RK_MAX_TASKS);
        for (size_t i = 0U; i < n; i++) {
            print_task_kv(&items[i]);
        }
        replyf("UTASK list_done count=%u\n", (unsigned)n);
        return;
    }
    if (strcmp(sub, "status") == 0) {
        uint32_t id = 0U;
        char *tok = strtok_r(NULL, " \t", &save);
        if (tok == NULL || !parse_u32_kv(tok, "id", &id)) {
            replyf("UERR code=EINVAL msg=utask_id\n");
            return;
        }
        rk_task_record_t rec;
        if (!rk_get_task(id, &rec)) {
            replyf("UERR code=ENOENT msg=task_not_found\n");
            return;
        }
        print_task_kv(&rec);
        return;
    }
    if (strcmp(sub, "cancel") == 0) {
        uint32_t id = 0U;
        char *tok = strtok_r(NULL, " \t", &save);
        if (tok == NULL || !parse_u32_kv(tok, "id", &id)) {
            replyf("UERR code=EINVAL msg=utask_id\n");
            return;
        }
        esp_err_t err = rk_cancel(id);
        replyf("UTASK cancel id=%" PRIu32 " ok=%d err=%d\n", id, (err == ESP_OK) ? 1 : 0, (int)err);
        return;
    }
    if (strcmp(sub, "submit") == 0) {
        rk_task_spec_t spec;
        memset(&spec, 0, sizeof(spec));
        spec.channel = 6U;
        spec.duration_ms = 500U;
        spec.freq_mhz = 2437U;
        spec.samples = 1024U;
        spec.rate_msps = 80U;
        spec.gain_code = SDR_RX_GAIN_AUTO;
        uint32_t run_now = 1U;
        const char *type_str = NULL;

        for (char *tok = strtok_r(NULL, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
            if (parse_str_kv(tok, "type", &type_str)) continue;
            if (parse_u32_kv(tok, "channel", &spec.channel)) continue;
            if (parse_u32_kv(tok, "ms", &spec.duration_ms)) continue;
            if (parse_u32_kv(tok, "freq", &spec.freq_mhz)) continue;
            if (parse_u32_kv(tok, "samples", &spec.samples)) continue;
            if (parse_u32_kv(tok, "rate", &spec.rate_msps)) continue;
            if (parse_gain_kv(tok, &spec.gain_code)) continue;
            if (parse_u32_kv(tok, "deadline_ms", &spec.deadline_ms)) continue;
            if (parse_u32_kv(tok, "session", &spec.session_id)) continue;
            if (parse_u32_kv(tok, "seq", &spec.seq)) continue;
            if (parse_u32_kv(tok, "run", &run_now)) continue;
            replyf("UERR code=EINVAL msg=bad_utask_arg:%s\n", tok);
            return;
        }
        if (type_str == NULL || !rk_parse_type(type_str, &spec.type)) {
            replyf("UERR code=EINVAL msg=bad_task_type\n");
            return;
        }
        uint32_t tid = 0U;
        esp_err_t err = rk_submit(&spec, &tid);
        if (err != ESP_OK) {
            replyf("UTASK submit ok=0 err=%d\n", (int)err);
            return;
        }
        if (run_now != 0U) {
            rk_task_record_t rec;
            (void)rk_run_next(&rec);
            print_task_kv(&rec);
        } else {
            rk_task_record_t rec;
            if (rk_get_task(tid, &rec)) {
                print_task_kv(&rec);
            }
        }
        return;
    }
    replyf("UERR code=EINVAL msg=utask_subcmd\n");
}

static void cmd_uobs(char *args)
{
    char *save = NULL;
    char *sub = strtok_r(args, " \t", &save);
    if (sub == NULL || strcmp(sub, "list") == 0) {
        obs_v1_t items[OBS_RING_CAP];
        size_t n = obs_list(items, OBS_RING_CAP);
        char line[384];
        for (size_t i = 0U; i < n; i++) {
            (void)obs_format_kv(&items[i], line, sizeof(line));
            replyf("%s\n", line);
        }
        replyf("UOBS list_done count=%u\n", (unsigned)n);
        return;
    }
    if (strcmp(sub, "get") == 0) {
        uint32_t id = 0U;
        char *tok = strtok_r(NULL, " \t", &save);
        if (tok == NULL || !parse_u32_kv(tok, "id", &id)) {
            replyf("UERR code=EINVAL msg=uobs_id\n");
            return;
        }
        obs_v1_t rec;
        if (!obs_get(id, &rec)) {
            replyf("UERR code=ENOENT msg=obs_not_found\n");
            return;
        }
        char line[384];
        (void)obs_format_kv(&rec, line, sizeof(line));
        replyf("%s\n", line);
        return;
    }
    replyf("UERR code=EINVAL msg=uobs_subcmd\n");
}

static void cmd_utask_selftest(void)
{
    rk_selftest_t st;
    (void)rk_selftest(&st);
    replyf("UTASK_SELFTEST ok=%d complete_ok=%d dup_rejected=%d invalid_rejected=%d"
           " cancel_ok=%d deadline_miss_ok=%d busy_rejected=%d\n",
           st.ok ? 1 : 0, st.complete_ok ? 1 : 0, st.dup_rejected ? 1 : 0,
           st.invalid_rejected ? 1 : 0, st.cancel_ok ? 1 : 0,
           st.deadline_miss_ok ? 1 : 0, st.busy_rejected ? 1 : 0);
}

static void cmd_udsp_selftest(void)
{
    fg_dsp_selftest_t st;
    (void)fg_dsp_selftest(&st);
    replyf("UDSP_SELFTEST ok=%d peak_bin=%" PRIu32 " expected_bin=%" PRIu32
           " freq_err_hz=%" PRId32 " snr_contrast_db=%.2f"
           " hann_sym_ok=%d iq8_roundtrip_ok=%d clip_detect_ok=%d\n",
           st.ok ? 1 : 0, st.peak_bin, st.expected_bin, st.freq_err_hz,
           st.snr_contrast_db, st.hann_sym_ok ? 1 : 0,
           st.iq8_roundtrip_ok ? 1 : 0, st.clip_detect_ok ? 1 : 0);
}

static void cmd_uble(char *args)
{
    uint32_t ms = 1000U;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (!parse_u32_kv(tok, "ms", &ms)) {
            replyf("UERR code=EINVAL msg=bad_uble_arg:%s\n", tok);
            return;
        }
    }
    if (ms < 100U || ms > 15000U) {
        replyf("UERR code=EINVAL msg=uble_range\n");
        return;
    }
    if (!ble_rx_is_enabled()) {
        replyf("UERR code=ENOTSUP msg=ble_disabled_mem_guard\n");
        return;
    }
    ble_rx_result_t br;
    (void)ble_rx_run(ms, &br);
    replyf("UBLE ok=%d lease_id=%" PRIu32 " ms=%" PRIu32 " adv=%" PRIu32
           " unique_addr=%" PRIu32 " rssi_min=%" PRId32 " rssi_max=%" PRId32
           " rssi_sum=%" PRId64 " rssi_count=%" PRIu32 " capture_us=%" PRId64
           " guard_ok=%d step=%s err=%d\n",
           br.ok ? 1 : 0, br.lease_id, br.duration_ms, br.adv_count,
           br.unique_addr_count, br.rssi_min, br.rssi_max,
           br.rssi_sum, br.rssi_count, br.capture_us,
           br.guard.all_ok ? 1 : 0, br.step ? br.step : "?", (int)br.err);
}

static void cmd_ulte_pss_selftest(void)
{
    fg_lte_pss_selftest_t st;
    (void)fg_lte_pss_selftest(&st);
    replyf("ULTE_PSS_SELFTEST ok=%d nid0=%d nid1=%d nid2=%d neg_rejected=%d"
           " scratch_bytes=%u elapsed_us=%" PRId64 "\n",
           st.ok ? 1 : 0, st.nid0 ? 1 : 0, st.nid1 ? 1 : 0, st.nid2 ? 1 : 0,
           st.neg_rejected ? 1 : 0, (unsigned)st.scratch_bytes, st.elapsed_us);
}

static void cmd_ulte_cell_selftest(void)
{
    fg_lte_cell_selftest_t st;
    (void)fg_lte_cell_selftest(&st);
    replyf("ULTE_CELL_SELFTEST ok=%d pci0_ok=%d pci0=%u sf0=%u"
           " pci1_ok=%d pci1=%u sf1=%u pci2_ok=%d pci2=%u sf2=%u"
           " neg_rejected=%d scratch_bytes=%u elapsed_us=%" PRId64 "\n",
           st.ok ? 1 : 0, st.pci0_ok ? 1 : 0, (unsigned)st.pci0_got, (unsigned)st.sf0_got,
           st.pci1_ok ? 1 : 0, (unsigned)st.pci1_got, (unsigned)st.sf1_got,
           st.pci2_ok ? 1 : 0, (unsigned)st.pci2_got, (unsigned)st.sf2_got,
           st.neg_rejected ? 1 : 0, (unsigned)st.scratch_bytes, st.elapsed_us);
}

static void cmd_ulte_mib_selftest(void)
{
    fg_lte_mib_selftest_t st;
    (void)fg_lte_mib_selftest(&st);
    replyf("ULTE_MIB_SELFTEST ok=%d mib0_ok=%d mib1_ok=%d mib2_ok=%d"
           " neg_pci_ok=%d neg_crc_ok=%d scratch_bytes=%u elapsed_us=%" PRId64 "\n",
           st.ok ? 1 : 0, st.mib0_ok ? 1 : 0, st.mib1_ok ? 1 : 0, st.mib2_ok ? 1 : 0,
           st.neg_pci_ok ? 1 : 0, st.neg_crc_ok ? 1 : 0,
           (unsigned)st.scratch_bytes, st.elapsed_us);
}

static void cmd_unr_sync_selftest(void)
{
    fg_nr_sync_selftest_t st;
    (void)fg_nr_sync_selftest(&st);
    replyf("UNR_SYNC_SELFTEST ok=%d pci0_ok=%d pci0=%u pci1_ok=%d pci1=%u"
           " pci2_ok=%d pci2=%u neg_rejected=%d scratch_bytes=%u elapsed_us=%" PRId64 "\n",
           st.ok ? 1 : 0, st.pci0_ok ? 1 : 0, (unsigned)st.pci0_got,
           st.pci1_ok ? 1 : 0, (unsigned)st.pci1_got,
           st.pci2_ok ? 1 : 0, (unsigned)st.pci2_got,
           st.neg_rejected ? 1 : 0, (unsigned)st.scratch_bytes, st.elapsed_us);
}

static void cmd_unr_mib_selftest(void)
{
    fg_nr_mib_selftest_t st;
    (void)fg_nr_mib_selftest(&st);
    replyf("UNR_MIB_SELFTEST ok=%d mib0_ok=%d mib1_ok=%d mib2_ok=%d"
           " neg_pci_ok=%d neg_crc_ok=%d scratch_bytes=%u elapsed_us=%" PRId64 "\n",
           st.ok ? 1 : 0, st.mib0_ok ? 1 : 0, st.mib1_ok ? 1 : 0, st.mib2_ok ? 1 : 0,
           st.neg_pci_ok ? 1 : 0, st.neg_crc_ok ? 1 : 0,
           (unsigned)st.scratch_bytes, st.elapsed_us);
}

typedef struct {
    bool ok;
    bool detected;
    bool mib_ok;
    uint16_t pci;
    uint16_t sfn;
    uint16_t bw_or_scs;
    uint8_t sf;
    uint8_t best_nid2;
    uint32_t bursts_tried;
    float best_papr_db;
    float best_corr;
    int status;
    uint32_t crc32;
    int64_t capture_us;
    int64_t elapsed_us;
} cell_multi_result_t;

typedef struct {
    float *re;
    float *im;
    uint32_t max_out;
    uint32_t ratio_num;
    uint32_t ratio_den;
    uint32_t dec_got;
    uint32_t crc32;
    int64_t cap_us;
} cell_multi_decim_ctx_t;

static void cell_multi_decim_cb(const uint32_t *raw, uint32_t count, int64_t cap_us, void *ctx)
{
    cell_multi_decim_ctx_t *mc = (cell_multi_decim_ctx_t *)ctx;
    mc->cap_us = cap_us;
    mc->dec_got = 0U;
    uint32_t crc = 0U;
    for (uint32_t j = 0U; j < mc->max_out; j++) {
        uint32_t i0 = (uint32_t)(((uint64_t)j * mc->ratio_num) / mc->ratio_den);
        uint32_t i1 = (uint32_t)(((uint64_t)(j + 1U) * mc->ratio_num) / mc->ratio_den);
        if (i1 > count) i1 = count;
        if (i0 >= i1) break;
        int32_t si = 0, sq = 0, cnt = 0;
        for (uint32_t k = i0; k < i1; k++) {
            si += (int32_t)fg_dsp_unpack_i(raw[k]);
            sq += (int32_t)fg_dsp_unpack_q(raw[k]);
            cnt++;
        }
        int32_t iv = si / cnt;
        int32_t qv = sq / cnt;
        mc->re[j] = (float)iv;
        mc->im[j] = (float)qv;
        uint32_t w = pack_s10_word(iv, qv);
        crc = esp_rom_crc32_le(crc, (const uint8_t *)&w, sizeof(w));
        mc->dec_got++;
    }
    mc->crc32 = crc;
}

static void run_cell_scan_multi(bool is_nr, uint32_t freq_mhz, int32_t gain_code,
                                uint32_t bursts, cell_multi_result_t *out)
{
    memset(out, 0, sizeof(*out));
    out->status = (int)FG_PHY_ERR_NO_SYNC;
    out->best_papr_db = -999.0f;

    if (fg_fault_is_rf_uncertain()) {
        out->status = (int)FG_PHY_ERR_BUSY;
        out->best_papr_db = 0.0f;
        return;
    }

    const size_t n_dec = is_nr ? 1536U : 1280U;
    const size_t scratch_len = is_nr ? fg_nr_rx_scratch_bytes() : fg_lte_rx_scratch_bytes();
    uint8_t *sbuf = (uint8_t *)malloc(scratch_len);
    float *cap_re = (float *)malloc(n_dec * sizeof(float));
    float *cap_im = (float *)malloc(n_dec * sizeof(float));
    if (sbuf == NULL || cap_re == NULL || cap_im == NULL) {
        free(sbuf);
        free(cap_re);
        free(cap_im);
        out->status = (int)FG_PHY_ERR_NOMEM;
        return;
    }

    fg_phy_scratch_t scratch = {.ptr = sbuf, .len_bytes = scratch_len, .align_bytes = 4U};
    cell_multi_decim_ctx_t dctx = {
        .re = cap_re,
        .im = cap_im,
        .max_out = (uint32_t)n_dec,
        .ratio_num = 25U,
        .ratio_den = is_nr ? 6U : 3U,
    };
    const uint32_t raw_samples = is_nr ? 6400U : 10667U;
    int64_t t0 = esp_timer_get_time();

    /* Hold a single SDR_RX lease across all bursts so LO and AGC stay locked. */
    sdr_rx_session_t sess;
    esp_err_t err = sdr_rx_session_open(&sess, freq_mhz, 16U, gain_code);
    if (err != ESP_OK) {
        out->status = (err == ESP_ERR_INVALID_STATE) ? (int)FG_PHY_ERR_BUSY : (int)FG_PHY_ERR_ARG;
        free(sbuf);
        free(cap_re);
        free(cap_im);
        return;
    }

    bool sess_ok = true;
    fg_fault_set_stage(is_nr ? FG_SVC_CELL_NR : FG_SVC_CELL_LTE, FG_STAGE_CELL_SCAN,
                       sess.lease_id, (uint8_t)RADIO_OWNER_SDR_RX, fg_tx_gate_is_armed());
    for (uint32_t b = 0U; b < bursts; b++) {
        fg_wdt_feed();
        int64_t cap_us = 0;
        err = sdr_rx_session_capture(&sess, raw_samples, cell_multi_decim_cb, &dctx, &cap_us, NULL);
        if (err != ESP_OK) {
            out->status = (err == ESP_ERR_TIMEOUT) ? (int)FG_PHY_ERR_TIMEOUT : (int)FG_PHY_ERR_ARG;
            sess_ok = false;
            break;
        }
        out->bursts_tried++;
        out->capture_us += cap_us;
        if (dctx.dec_got < (is_nr ? FG_NR_FFT_LEN : FG_LTE_PSS_FFT_LEN)) {
            continue;
        }

        if (!is_nr) {
            fg_lte_pss_result_t pr;
            fg_phy_status_t st = fg_lte_pss_detect(cap_re, cap_im, dctx.dec_got, &scratch, &pr);
            if (pr.papr_db > out->best_papr_db) {
                out->best_papr_db = pr.papr_db;
                out->best_corr = pr.corr_mag;
                out->best_nid2 = pr.nid2;
                out->crc32 = dctx.crc32;
            }
            if (st == FG_PHY_OK && pr.detected) {
                uint16_t pci = pr.nid2;
                uint8_t sf = 0U;
                if (pr.peak_index >= FG_LTE_SSS_SYM_STRIDE) {
                    uint32_t sss_idx = pr.peak_index - FG_LTE_SSS_SYM_STRIDE;
                    fg_lte_sss_result_t sr;
                    if (fg_lte_sss_detect(&cap_re[pr.peak_index], &cap_im[pr.peak_index],
                                          &cap_re[sss_idx], &cap_im[sss_idx],
                                          pr.nid2, &scratch, &sr) == FG_PHY_OK && sr.detected) {
                        pci = sr.pci;
                        sf = sr.subframe;
                    }
                }
                out->detected = true;
                out->pci = pci;
                out->sf = sf;
                out->best_nid2 = pr.nid2;
                out->best_papr_db = pr.papr_db;
                out->best_corr = pr.corr_mag;
                out->crc32 = dctx.crc32;
                out->status = (int)FG_PHY_OK;
                /* Extract PBCH OFDM symbols, free rx_scratch/cap buffers BEFORE mib_buf. */
                float *eq_re = (float *)malloc(FG_LTE_PBCH_FRAME_SYMS * sizeof(float));
                float *eq_im = (float *)malloc(FG_LTE_PBCH_FRAME_SYMS * sizeof(float));
                float nvar = 0.1f;
                bool extracted = (eq_re && eq_im) &&
                                 fg_lte_pbch_extract_ofdm(cap_re, cap_im, dctx.dec_got,
                                                          pr.peak_index, pci,
                                                          eq_re, eq_im, &nvar, &scratch);
                free(sbuf); sbuf = NULL;
                free(cap_re); cap_re = NULL;
                free(cap_im); cap_im = NULL;
                if (extracted) {
                    size_t mib_len = fg_lte_mib_scratch_bytes();
                    uint8_t *mib_buf = (uint8_t *)malloc(mib_len);
                    if (mib_buf != NULL) {
                        fg_phy_scratch_t msc = {.ptr = mib_buf, .len_bytes = mib_len, .align_bytes = 4U};
                        fg_lte_mib_result_t mr;
                        if (fg_lte_pbch_decode(eq_re, eq_im, FG_LTE_PBCH_FRAME_SYMS,
                                               pci, nvar, -1, &msc, &mr) && mr.decoded) {
                            out->mib_ok = true;
                            out->sfn = mr.sfn;
                            out->bw_or_scs = mr.dl_bw_x10_mhz;
                        }
                        free(mib_buf);
                    }
                }
                free(eq_re);
                free(eq_im);
                break;
            }
        } else {
            fg_nr_sync_result_t nr;
            fg_phy_status_t st = fg_nr_sync_detect(cap_re, cap_im, dctx.dec_got, &scratch, &nr);
            if (nr.pss_papr_db > out->best_papr_db) {
                out->best_papr_db = nr.pss_papr_db;
                out->best_corr = nr.pss_corr;
                out->best_nid2 = nr.nid2;
                out->crc32 = dctx.crc32;
            }
            if (st == FG_PHY_OK && nr.detected) {
                out->detected = true;
                out->pci = nr.pci;
                out->best_nid2 = nr.nid2;
                out->best_papr_db = nr.pss_papr_db;
                out->best_corr = nr.pss_corr;
                out->crc32 = dctx.crc32;
                out->status = (int)FG_PHY_OK;
                /* Extract NR PBCH OFDM symbols, free rx_scratch/cap buffers BEFORE mib_buf. */
                float *eq_re = (float *)malloc(FG_NR_PBCH_QPSK_SYMS * sizeof(float));
                float *eq_im = (float *)malloc(FG_NR_PBCH_QPSK_SYMS * sizeof(float));
                float nvar = 0.1f;
                bool extracted = (eq_re && eq_im) &&
                                 fg_nr_pbch_extract_ofdm(cap_re, cap_im, dctx.dec_got,
                                                         nr.peak_index, nr.pci,
                                                         eq_re, eq_im, &nvar, &scratch);
                free(sbuf); sbuf = NULL;
                free(cap_re); cap_re = NULL;
                free(cap_im); cap_im = NULL;
                if (extracted) {
                    size_t mib_len = fg_nr_mib_scratch_bytes();
                    uint8_t *mib_buf = (uint8_t *)malloc(mib_len);
                    if (mib_buf != NULL) {
                        fg_phy_scratch_t msc = {.ptr = mib_buf, .len_bytes = mib_len, .align_bytes = 4U};
                        fg_nr_mib_result_t mr;
                        if (fg_nr_pbch_decode(eq_re, eq_im, nr.pci, nvar, &msc, &mr) && mr.decoded) {
                            out->mib_ok = true;
                            out->sfn = mr.sfn;
                            out->bw_or_scs = mr.scs_common_khz;
                        }
                        free(mib_buf);
                    }
                }
                free(eq_re);
                free(eq_im);
                break;
            }
        }

        if (b + 1U < bursts) {
            vTaskDelay(pdMS_TO_TICKS(1));
        }
    }

    (void)sdr_rx_session_close(&sess, sess_ok, is_nr ? "nr_scan_multi" : "lte_scan_multi", NULL);
    fg_fault_set_idle();
    fg_wdt_feed();
    out->elapsed_us = esp_timer_get_time() - t0;
    if (out->best_papr_db < -900.0f) {
        out->best_papr_db = 0.0f;
    }
    out->ok = sess_ok && (out->status == (int)FG_PHY_OK || out->status == (int)FG_PHY_ERR_NO_SYNC);
    free(sbuf);
    free(cap_re);
    free(cap_im);
}

static void cmd_cell_scan(bool is_nr, char *args)
{
    uint32_t freq = 0U;
    uint32_t bursts = is_nr ? 8U : 12U;
    int32_t gain = SDR_RX_GAIN_AUTO;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "freq", &freq)) continue;
        if (parse_u32_kv(tok, "bursts", &bursts)) continue;
        if (parse_gain_kv(tok, &gain)) continue;
        replyf("UERR code=EINVAL msg=bad_scan_arg:%s\n", tok);
        return;
    }
    if (freq < SDR_RX_FREQ_MIN_MHZ || freq > SDR_RX_FREQ_MAX_MHZ ||
        bursts < 1U || bursts > 20U) {
        replyf("UERR code=EINVAL msg=scan_arg_range\n");
        return;
    }
    cell_multi_result_t r;
    run_cell_scan_multi(is_nr, freq, gain, bursts, &r);
    if (!is_nr) {
        replyf("ULTE_SCAN ok=%d detected=%d freq=%" PRIu32 " pci=%u sf=%u"
               " bursts_tried=%" PRIu32 " best_papr_db=%.2f best_corr=%.3f best_nid2=%u"
               " snr_db=%.1f status=%d crc32=%08" PRIx32
               " capture_us=%" PRId64 " elapsed_us=%" PRId64
               " mib_ok=%d sfn=%u\n",
               r.ok ? 1 : 0, r.detected ? 1 : 0, freq, (unsigned)r.pci, (unsigned)r.sf,
               r.bursts_tried, r.best_papr_db, r.best_corr, (unsigned)r.best_nid2,
               r.best_papr_db, r.status, r.crc32, r.capture_us, r.elapsed_us,
               r.mib_ok ? 1 : 0, (unsigned)r.sfn);
    } else {
        replyf("UNR_SCAN ok=%d detected=%d freq=%" PRIu32 " pci=%u"
               " bursts_tried=%" PRIu32 " best_papr_db=%.2f best_corr=%.3f best_nid2=%u"
               " snr_db=%.1f status=%d crc32=%08" PRIx32
               " capture_us=%" PRId64 " elapsed_us=%" PRId64
               " mib_ok=%d sfn=%u\n",
               r.ok ? 1 : 0, r.detected ? 1 : 0, freq, (unsigned)r.pci,
               r.bursts_tried, r.best_papr_db, r.best_corr, (unsigned)r.best_nid2,
               r.best_papr_db, r.status, r.crc32, r.capture_us, r.elapsed_us,
               r.mib_ok ? 1 : 0, (unsigned)r.sfn);
    }
}

static void cmd_ulte_e2e_selftest(void)
{
    fg_lte_e2e_selftest_t st;
    (void)fg_lte_e2e_selftest(&st);
    replyf("ULTE_E2E_SELFTEST ok=%d pss_ok=%d sss_ok=%d mib_ok=%d pci=%u sfn=%u"
           " bw_x10=%u neg_ok=%d elapsed_us=%" PRId64 "\n",
           st.ok ? 1 : 0, st.pss_ok ? 1 : 0, st.sss_ok ? 1 : 0, st.mib_ok ? 1 : 0,
           (unsigned)st.pci, (unsigned)st.sfn, (unsigned)st.dl_bw_x10_mhz,
           st.neg_ok ? 1 : 0, st.elapsed_us);
}

static void cmd_unr_e2e_selftest(void)
{
    fg_nr_e2e_selftest_t st;
    (void)fg_nr_e2e_selftest(&st);
    replyf("UNR_E2E_SELFTEST ok=%d sync_ok=%d mib_ok=%d pci=%u sfn=%u"
           " scs=%u neg_ok=%d elapsed_us=%" PRId64 "\n",
           st.ok ? 1 : 0, st.sync_ok ? 1 : 0, st.mib_ok ? 1 : 0,
           (unsigned)st.pci, (unsigned)st.sfn, (unsigned)st.scs_common_khz,
           st.neg_ok ? 1 : 0, st.elapsed_us);
}

static void cmd_ucell_sweep(char *args)
{
    const char *rat_str = NULL;
    uint32_t bursts = 4U;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_str_kv(tok, "rat", &rat_str)) continue;
        if (parse_u32_kv(tok, "bursts", &bursts)) continue;
        replyf("UERR code=EINVAL msg=bad_ucell_sweep_arg:%s\n", tok);
        return;
    }
    bool is_nr = false;
    if (rat_str != NULL && strcmp(rat_str, "lte") == 0) {
        is_nr = false;
    } else if (rat_str != NULL && strcmp(rat_str, "nr") == 0) {
        is_nr = true;
    } else {
        replyf("UERR code=EINVAL msg=ucell_sweep_rat\n");
        return;
    }
    if (bursts < 1U || bursts > 8U) {
        replyf("UERR code=EINVAL msg=ucell_sweep_bursts\n");
        return;
    }
    static const uint32_t k_freqs[] = {
        1815U, 1845U, 1870U, 2120U, 2140U, 2160U, 2320U, 2350U, 2630U, 2660U
    };
    int64_t t0 = esp_timer_get_time();
    uint32_t channels = 0U, detected = 0U, best_freq = 0U;
    float best_papr = -999.0f;
    bool all_ok = true;
    for (size_t i = 0U; i < sizeof(k_freqs) / sizeof(k_freqs[0]); i++) {
        fg_wdt_feed();
        if (fg_fault_is_rf_uncertain()) {
            all_ok = false;
            break;
        }
        uint32_t f = k_freqs[i];
        if (f < SDR_RX_FREQ_MIN_MHZ || f > SDR_RX_FREQ_MAX_MHZ) {
            continue;
        }
        cell_multi_result_t r;
        run_cell_scan_multi(is_nr, f, SDR_RX_GAIN_AUTO, bursts, &r);
        channels++;
        if (!r.ok) all_ok = false;
        if (r.detected) detected++;
        if (r.best_papr_db > best_papr) {
            best_papr = r.best_papr_db;
            best_freq = f;
        }
        replyf("CELL_SWEEP_CH rat=%s freq=%" PRIu32 " det=%d pci=%u mib_ok=%d sfn=%u"
               " papr_db=%.2f corr=%.3f bursts=%" PRIu32 "\n",
               is_nr ? "nr" : "lte", f, r.detected ? 1 : 0, (unsigned)r.pci,
               r.mib_ok ? 1 : 0, (unsigned)r.sfn, r.best_papr_db, r.best_corr,
               r.bursts_tried);
    }
    if (best_papr < -900.0f) best_papr = 0.0f;
    radio_guard_status_t g = radio_hal_check_guard(true);
    replyf("UCELL_SWEEP ok=%d rat=%s channels=%" PRIu32 " detected=%" PRIu32
           " best_freq=%" PRIu32 " best_papr_db=%.2f elapsed_us=%" PRId64 " guard_ok=%d\n",
           (all_ok && g.all_ok) ? 1 : 0, is_nr ? "nr" : "lte",
           channels, detected, best_freq, best_papr,
           esp_timer_get_time() - t0, g.all_ok ? 1 : 0);
}

static void cmd_uobs_selftest(void)
{
    obs_selftest_t st;
    (void)obs_selftest(&st);
    replyf("UOBS_SELFTEST ok=%d recorded=%" PRIu32 " wrapped=%" PRIu32
           " lookup_ok=%d immutable_crc_ok=%d coverage_ok=%d\n",
           st.ok ? 1 : 0, st.recorded, st.wrapped_count,
           st.lookup_ok ? 1 : 0, st.immutable_crc_ok ? 1 : 0, st.coverage_ok ? 1 : 0);
}

#define UCSI_MAX_DISTINCT_MEANS 32U
#define UCSI_MAX_PAIRS          256U

typedef struct {
    uint32_t frames;
    uint16_t last_len;
    bool first_word_invalid;
    bool ramp_detected;
    int8_t b[16];
    int8_t b_end[8];
    uint32_t last_pairs;
    uint32_t last_sum_amp_x256;
    uint32_t last_sum_mag2;
    int32_t amp_mean_x100;
    int32_t amp_std_x100;
    uint16_t seen_means[UCSI_MAX_DISTINCT_MEANS];
    uint32_t distinct_means;
} ucsi_diag_state_t;

static portMUX_TYPE s_ucsi_mux = portMUX_INITIALIZER_UNLOCKED;
static ucsi_diag_state_t s_ucsi_state;

/* Pure 32-bit integer rounded square root in IRAM (zero FPU, zero lib calls). */
static uint32_t IRAM_ATTR ucsi_isqrt_u32(uint32_t n)
{
    uint32_t res = 0U;
    uint32_t bit = 1U << 30;
    while (bit > n) {
        bit >>= 2;
    }
    while (bit != 0U) {
        if (n >= res + bit) {
            n -= res + bit;
            res = (res >> 1) + bit;
        } else {
            res >>= 1;
        }
        bit >>= 2;
    }
    if (n > res) {
        res++;
    }
    return res;
}

static void IRAM_ATTR ucsi_diag_cb(const void *info_ptr, void *ctx)
{
    if (info_ptr == NULL || ctx != (void *)&s_ucsi_state) {
        return;
    }
    const wifi_csi_info_t *info = (const wifi_csi_info_t *)info_ptr;
    if (info->buf == NULL || info->len < 2U) {
        return;
    }

    int8_t raw16[16];
    for (uint32_t i = 0U; i < 16U; i++) {
        raw16[i] = (i < info->len) ? info->buf[i] : 0;
    }
    int8_t tail8[8];
    if (info->len >= 8U) {
        uint32_t base = (uint32_t)info->len - 8U;
        for (uint32_t i = 0U; i < 8U; i++) {
            tail8[i] = info->buf[base + i];
        }
    } else {
        for (uint32_t i = 0U; i < 8U; i++) {
            tail8[i] = (i < info->len) ? info->buf[i] : 0;
        }
    }

    bool pair_ramp = false;
    if (info->len >= 32U) {
        pair_ramp = true;
        for (uint32_t k = 4U; k <= 15U; k++) {
            if (info->buf[2U * k] != (int8_t)k || info->buf[2U * k + 1U] != (int8_t)(k + 1U)) {
                pair_ramp = false;
                break;
            }
        }
    }
    bool byte_ramp = false;
    if (info->len >= 16U) {
        byte_ramp = true;
        for (uint32_t i = 0U; i < 16U; i++) {
            if (info->buf[i] != (int8_t)i) {
                byte_ramp = false;
                break;
            }
        }
    }

    uint32_t start = (info->first_word_invalid && info->len > 4U) ? 4U : 0U;
    uint32_t pairs = ((uint32_t)info->len - start) / 2U;
    if (pairs > UCSI_MAX_PAIRS) {
        pairs = UCSI_MAX_PAIRS;
    }
    uint32_t sum_amp_x256 = 0U;
    uint32_t sum_mag2 = 0U;
    uint32_t mean_x100 = 0U;
    bool sig_ramp = false;
    if (pairs > 0U) {
        for (uint32_t k = 0U; k < pairs; k++) {
            int32_t im = (int32_t)info->buf[start + 2U * k];
            int32_t re = (int32_t)info->buf[start + 2U * k + 1U];
            uint32_t mag2 = (uint32_t)(re * re + im * im);
            sum_mag2 += mag2;
            sum_amp_x256 += ucsi_isqrt_u32(mag2 << 16U);
        }
        uint32_t mean_x256 = (sum_amp_x256 + (pairs >> 1U)) / pairs;
        mean_x100 = (mean_x256 * 100U + 128U) >> 8U;
        if (mean_x100 == 4527U) {
            uint32_t q = sum_mag2 / pairs;
            uint32_t r = sum_mag2 - q * pairs;
            uint32_t mean_mag2_x65536 = (q << 16U) + ((r << 16U) / pairs);
            uint32_t mean_sq_x65536 = mean_x256 * mean_x256;
            uint32_t var_x65536 = (mean_mag2_x65536 > mean_sq_x65536)
                                      ? (mean_mag2_x65536 - mean_sq_x65536)
                                      : 0U;
            uint32_t std_x256 = ucsi_isqrt_u32(var_x65536);
            uint32_t std_x100 = (std_x256 * 100U + 128U) >> 8U;
            sig_ramp = (std_x100 == 2611U);
        }
    }
    bool is_ramp = pair_ramp || byte_ramp || sig_ramp;
    uint16_t mean_key = (mean_x100 <= 65535U) ? (uint16_t)mean_x100 : 65535U;

    portENTER_CRITICAL_ISR(&s_ucsi_mux);
    s_ucsi_state.frames++;
    s_ucsi_state.last_len = info->len;
    s_ucsi_state.first_word_invalid = info->first_word_invalid;
    for (uint32_t i = 0U; i < 16U; i++) {
        s_ucsi_state.b[i] = raw16[i];
    }
    for (uint32_t i = 0U; i < 8U; i++) {
        s_ucsi_state.b_end[i] = tail8[i];
    }
    s_ucsi_state.last_pairs = pairs;
    s_ucsi_state.last_sum_amp_x256 = sum_amp_x256;
    s_ucsi_state.last_sum_mag2 = sum_mag2;
    if (is_ramp) {
        s_ucsi_state.ramp_detected = true;
    }
    bool found = false;
    for (uint32_t i = 0U; i < s_ucsi_state.distinct_means; i++) {
        if (s_ucsi_state.seen_means[i] == mean_key) {
            found = true;
            break;
        }
    }
    if (!found && s_ucsi_state.distinct_means < UCSI_MAX_DISTINCT_MEANS) {
        s_ucsi_state.seen_means[s_ucsi_state.distinct_means++] = mean_key;
    }
    portEXIT_CRITICAL_ISR(&s_ucsi_mux);
}

static esp_err_t run_ucsi_window(uint32_t channel, uint32_t ms, ucsi_diag_state_t *snap_out,
                                 uint32_t *cd0c_out, uint32_t *dump_ctrl_out,
                                 uint32_t *dump_cfg_out, uint32_t *sram_u3_out,
                                 radio_guard_status_t *guard_out)
{
    if (fg_fault_is_rf_uncertain()) {
        if (snap_out != NULL) memset(snap_out, 0, sizeof(*snap_out));
        if (cd0c_out != NULL) *cd0c_out = 0U;
        if (dump_ctrl_out != NULL) *dump_ctrl_out = 0U;
        if (dump_cfg_out != NULL) *dump_cfg_out = 0U;
        if (sram_u3_out != NULL) *sram_u3_out = 0U;
        if (guard_out != NULL) *guard_out = radio_hal_check_guard(true);
        return ESP_ERR_INVALID_STATE;
    }

    portENTER_CRITICAL(&s_ucsi_mux);
    memset(&s_ucsi_state, 0, sizeof(s_ucsi_state));
    portEXIT_CRITICAL(&s_ucsi_mux);

    uint32_t csi_lease = 0U;
    esp_err_t err = wifi_rx_csi_start((uint8_t)channel, ucsi_diag_cb, &s_ucsi_state, &csi_lease);
    if (err != ESP_OK) {
        if (snap_out != NULL) memset(snap_out, 0, sizeof(*snap_out));
        if (cd0c_out != NULL) *cd0c_out = 0U;
        if (dump_ctrl_out != NULL) *dump_ctrl_out = 0U;
        if (dump_cfg_out != NULL) *dump_cfg_out = 0U;
        if (sram_u3_out != NULL) *sram_u3_out = 0U;
        if (guard_out != NULL) memset(guard_out, 0, sizeof(*guard_out));
        return err;
    }

    fg_fault_set_stage(FG_SVC_WIFI_CSI, FG_STAGE_CSI_DWELL, csi_lease,
                       (uint8_t)RADIO_OWNER_WIFI_RX, fg_tx_gate_is_armed());
    uint32_t remaining = ms;
    while (remaining > 0U) {
        fg_wdt_feed();
        uint32_t step = (remaining > 20U) ? 20U : remaining;
        vTaskDelay(pdMS_TO_TICKS(step));
        remaining -= step;
    }

    uint32_t dump_ctrl = REG_READ(0x60033d5cU);
    uint32_t dump_cfg = REG_READ(0x60033d90U);
    uint32_t sram_u3 = REG_READ(SENSITIVE_INTERNAL_SRAM_USAGE_3_REG);
    uint32_t cd0c = REG_READ(0x6001cd0cU);

    radio_guard_status_t guard = {0};
    esp_err_t stop_err = wifi_rx_csi_stop(true, "ucsi_stop", &guard);

    ucsi_diag_state_t snap;
    portENTER_CRITICAL(&s_ucsi_mux);
    snap = s_ucsi_state;
    portEXIT_CRITICAL(&s_ucsi_mux);

    /* Final floating-point mean/std runs strictly in app_main task context
     * AFTER wifi_rx_csi_stop() has disarmed and drained the CSI callback. */
    if (snap.last_pairs > 0U) {
        double mean = (double)snap.last_sum_amp_x256 / ((double)snap.last_pairs * 256.0);
        double var = ((double)snap.last_sum_mag2 / (double)snap.last_pairs) - (mean * mean);
        if (var < 0.0) {
            var = 0.0;
        }
        snap.amp_mean_x100 = (int32_t)lround(mean * 100.0);
        snap.amp_std_x100 = (int32_t)lround(sqrt(var) * 100.0);
    } else {
        snap.amp_mean_x100 = 0;
        snap.amp_std_x100 = 0;
    }

    if (snap_out != NULL) *snap_out = snap;
    if (cd0c_out != NULL) *cd0c_out = cd0c;
    if (dump_ctrl_out != NULL) *dump_ctrl_out = dump_ctrl;
    if (dump_cfg_out != NULL) *dump_cfg_out = dump_cfg;
    if (sram_u3_out != NULL) *sram_u3_out = sram_u3;
    if (guard_out != NULL) *guard_out = guard;
    return stop_err;
}

static void cmd_ucsi(char *args)
{
    uint32_t channel = 6U;
    uint32_t ms = 3000U;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "channel", &channel)) continue;
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        replyf("UERR code=EINVAL msg=bad_ucsi_arg:%s\n", tok);
        return;
    }
    if (channel < 1U || channel > 14U || ms < 100U || ms > 30000U) {
        replyf("UERR code=EINVAL msg=ucsi_range\n");
        return;
    }

    if (fg_fault_is_rf_uncertain()) {
        radio_guard_status_t g = radio_hal_check_guard(true);
        replyf("UCSI ok=0 frames=0 len=0 first_word_invalid=0"
               " b0..b15=0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0 b_end=0,0,0,0,0,0,0,0"
               " amp_mean_x100=0 amp_std_x100=0 ramp_detected=0 distinct_means=0"
               " guard_ok=%d step=rf_uncertain err=%d\n",
               g.all_ok ? 1 : 0, (int)ESP_ERR_INVALID_STATE);
        return;
    }

    ucsi_diag_state_t snap;
    uint32_t cd0c = 0U, dump_ctrl = 0U, dump_cfg = 0U, sram_u3 = 0U;
    radio_guard_status_t guard = {0};
    esp_err_t err = run_ucsi_window(channel, ms, &snap, &cd0c, &dump_ctrl,
                                    &dump_cfg, &sram_u3, &guard);
    if (err != ESP_OK && snap.frames == 0U && !guard.all_ok) {
        replyf("UCSI ok=0 frames=0 len=0 first_word_invalid=0"
               " b0..b15=0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0 b_end=0,0,0,0,0,0,0,0"
               " amp_mean_x100=0 amp_std_x100=0 ramp_detected=0 distinct_means=0"
               " guard_ok=0 err=%d\n",
               (int)err);
        return;
    }

    bool ok = (err == ESP_OK) && guard.all_ok;
    replyf("UCSI ok=%d frames=%" PRIu32 " len=%u first_word_invalid=%d"
           " b0..b15=%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d,%d"
           " b_end=%d,%d,%d,%d,%d,%d,%d,%d"
           " amp_mean_x100=%" PRId32 " amp_std_x100=%" PRId32
           " ramp_detected=%d distinct_means=%" PRIu32 " guard_ok=%d"
           " cd0c=0x%08" PRIx32 " dump_ctrl=0x%08" PRIx32
           " dump_cfg=0x%08" PRIx32 " sram_u3=0x%08" PRIx32 "\n",
           ok ? 1 : 0, snap.frames, (unsigned)snap.last_len,
           snap.first_word_invalid ? 1 : 0,
           (int)snap.b[0], (int)snap.b[1], (int)snap.b[2], (int)snap.b[3],
           (int)snap.b[4], (int)snap.b[5], (int)snap.b[6], (int)snap.b[7],
           (int)snap.b[8], (int)snap.b[9], (int)snap.b[10], (int)snap.b[11],
           (int)snap.b[12], (int)snap.b[13], (int)snap.b[14], (int)snap.b[15],
           (int)snap.b_end[0], (int)snap.b_end[1], (int)snap.b_end[2], (int)snap.b_end[3],
           (int)snap.b_end[4], (int)snap.b_end[5], (int)snap.b_end[6], (int)snap.b_end[7],
           snap.amp_mean_x100, snap.amp_std_x100,
           snap.ramp_detected ? 1 : 0, snap.distinct_means,
           guard.all_ok ? 1 : 0, cd0c, dump_ctrl, dump_cfg, sram_u3);
}

static void cmd_ucycle3(char *args)
{
    uint32_t count = 0U;
    uint32_t channel = 6U;
    uint32_t ms = 300U;
    uint32_t freq = 2437U;
    uint32_t samples = 4096U;
    uint32_t ble_ms = 400U;
    uint32_t csi_ms = 1500U;

    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "count", &count)) continue;
        if (parse_u32_kv(tok, "channel", &channel)) continue;
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        if (parse_u32_kv(tok, "freq", &freq)) continue;
        if (parse_u32_kv(tok, "samples", &samples)) continue;
        if (parse_u32_kv(tok, "ble_ms", &ble_ms)) continue;
        if (parse_u32_kv(tok, "csi_ms", &csi_ms)) continue;
        replyf("UERR code=EINVAL msg=bad_ucycle3_arg:%s\n", tok);
        return;
    }
    if (count < 1U || count > 20U || channel < 1U || channel > 14U ||
        ms < 100U || ms > 5000U ||
        freq < SDR_RX_FREQ_MIN_MHZ || freq > SDR_RX_FREQ_MAX_MHZ ||
        samples < SDR_RX_SAMPLES_MIN || samples > SDR_RX_SAMPLES_MAX ||
        ble_ms < 100U || ble_ms > 5000U || csi_ms < 100U || csi_ms > 10000U) {
        replyf("UERR code=EINVAL msg=ucycle3_range\n");
        return;
    }

    const bool ble_en = ble_rx_is_enabled();
    radio_hal_mem_t mem_start;
    radio_hal_get_mem(&mem_start);
    uint32_t wifi_ok = 0U, sdr_ok = 0U, ble_ok = 0U, csi_ok = 0U, ramp_hits = 0U;
    uint32_t cd0c_last = 0U;
    bool guard_all_ok = mem_start.guard.all_ok;

    for (uint32_t i = 1U; i <= count; i++) {
        fg_wdt_feed();
        if (fg_fault_is_rf_uncertain()) {
            break;
        }
        wifi_rx_result_t wr;
        (void)wifi_rx_run((uint8_t)channel, ms, &wr);
        if (wr.ok) wifi_ok++;
        if (!wr.guard.all_ok) guard_all_ok = false;

        sdr_rx_result_t sr;
        (void)run_sdr_rx_guarded(freq, samples, 80U, SDR_RX_GAIN_AUTO, &sr);
        if (sr.ok) sdr_ok++;
        if (!sr.guard.all_ok) guard_all_ok = false;

        int ble_flag = -1;
        uint32_t ble_adv = 0U;
        if (ble_en) {
            ble_rx_result_t br;
            (void)ble_rx_run(ble_ms, &br);
            ble_flag = br.ok ? 1 : 0;
            ble_adv = br.adv_count;
            if (br.ok) ble_ok++;
            if (!br.guard.all_ok) guard_all_ok = false;
        }

        ucsi_diag_state_t cs;
        uint32_t cd0c = 0U;
        radio_guard_status_t cg = {0};
        esp_err_t ce = run_ucsi_window(channel, csi_ms, &cs, &cd0c, NULL, NULL, NULL, &cg);
        cd0c_last = cd0c;
        bool csi_pass = (ce == ESP_OK) && cg.all_ok && !cs.ramp_detected;
        if (csi_pass) csi_ok++;
        if (cs.ramp_detected) ramp_hits++;
        if (!cg.all_ok) guard_all_ok = false;

        replyf("UEVT3 cycle=%" PRIu32 " wifi=%d sdr=%d ble=%d ble_adv=%" PRIu32
               " csi=%d csi_frames=%" PRIu32 " ramp=%d cd0c=0x%08" PRIx32 "\n",
               i, wr.ok ? 1 : 0, sr.ok ? 1 : 0, ble_flag, ble_adv,
               csi_pass ? 1 : 0, cs.frames, cs.ramp_detected ? 1 : 0, cd0c);
    }

    radio_hal_mem_t mem_end;
    radio_hal_get_mem(&mem_end);
    radio_hal_status_t st;
    radio_hal_get_status(&st);
    if (!mem_end.guard.all_ok) guard_all_ok = false;

    int64_t heap_delta = (int64_t)mem_end.heap_int_free - (int64_t)mem_start.heap_int_free;
    bool ok = (wifi_ok == count) && (sdr_ok == count) &&
              (!ble_en || ble_ok == count) && (csi_ok == count) &&
              (ramp_hits == 0U) && guard_all_ok && (st.owner == RADIO_OWNER_IDLE);

    replyf("UCYCLE3 ok=%d count=%" PRIu32 " ble_enabled=%d"
           " wifi_ok=%" PRIu32 " sdr_ok=%" PRIu32
           " ble_ok=%" PRIu32 " csi_ok=%" PRIu32 " ramp_hits=%" PRIu32
           " cd0c_last=0x%08" PRIx32
           " heap_int_start=%" PRIu32 " heap_int_end=%" PRIu32
           " heap_int_delta=%" PRId64 " guard_ok=%d\n",
           ok ? 1 : 0, count, ble_en ? 1 : 0,
           wifi_ok, sdr_ok, ble_ok, csi_ok, ramp_hits, cd0c_last,
           mem_start.heap_int_free, mem_end.heap_int_free,
           heap_delta, guard_all_ok ? 1 : 0);
}

static void cmd_utx_status(void)
{
    fg_tx_gate_status_t st;
    fg_tx_gate_get_status(&st);
    replyf("UTX_STATUS build_enabled=%d sdr_tx_enabled=%d gatt_enabled=%d armed=%d auto_arm=%d"
           " scope=%s scope_mask=0x%02" PRIx32 " remaining_ms=%" PRIu32
           " arm_count=%" PRIu32 " disarm_count=%" PRIu32
           " deny_count=%" PRIu32 " expiry_count=%" PRIu32 " cancel_count=%" PRIu32
           " rf_owner=%s reason=%s rf_uncertain=%d\n",
           st.build_enabled ? 1 : 0, st.sdr_tx_build_enabled ? 1 : 0,
           ble_gatt_is_enabled() ? 1 : 0,
           st.armed ? 1 : 0, st.auto_arm_active ? 1 : 0,
           fg_tx_gate_scope_name(st.scope_mask), st.scope_mask,
           st.remaining_ms, st.arm_count, st.disarm_count,
           st.deny_count, st.expiry_count, st.cancel_count,
           current_rf_owner_name(), st.last_reason ? st.last_reason : "?",
           fg_fault_is_rf_uncertain() ? 1 : 0);
}

static void cmd_utx_arm(char *args)
{
    uint32_t confirm = 0U;
    uint32_t auto_req = 0U;
    uint32_t ms = 0U;
    const char *scope_str = NULL;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "confirm", &confirm)) continue;
        if (parse_u32_kv(tok, "auto", &auto_req)) continue;
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        if (parse_str_kv(tok, "scope", &scope_str)) continue;
        replyf("UERR code=EINVAL msg=bad_utx_arm_arg:%s\n", tok);
        return;
    }
    if (confirm != 1U) {
        replyf("UERR code=EINVAL msg=utx_arm_confirm_required\n");
        return;
    }
    if (auto_req == 1U) {
        esp_err_t err = fg_tx_gate_set_lab_auto(s_boot_id);
        replyf("UTX_ARM ok=%d scope=all auto_arm=%d err=%d%s\n",
               (err == ESP_OK) ? 1 : 0, (err == ESP_OK) ? 1 : 0, (int)err,
               (err == ESP_ERR_INVALID_STATE && fg_fault_is_rf_uncertain())
                   ? " step=rf_uncertain" : "");
        return;
    }
    if (scope_str == NULL) {
        replyf("UERR code=EINVAL msg=utx_arm_confirm_required\n");
        return;
    }
    uint32_t scope = FG_TX_SCOPE_NONE;
    if (!fg_tx_gate_parse_scope(scope_str, &scope)) {
        replyf("UERR code=EINVAL msg=bad_utx_scope\n");
        return;
    }
    esp_err_t err = fg_tx_gate_arm(scope, ms, s_boot_id);
    replyf("UTX_ARM ok=%d scope=%s ms=%" PRIu32 " err=%d%s\n",
           (err == ESP_OK) ? 1 : 0, fg_tx_gate_scope_name(scope), ms, (int)err,
           (err == ESP_ERR_INVALID_STATE && fg_fault_is_rf_uncertain())
               ? " step=rf_uncertain" : "");
}

static void cmd_utx_disarm(void)
{
    fg_tx_gate_disarm("manual");
    replyf("UTX_DISARM ok=1 rf_owner=%s tx_armed=%d\n",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0);
}

static void cmd_ustop(void)
{
    fg_tx_gate_disarm("stop");
    replyf("USTOP ok=1 rf_owner=%s tx_armed=%d reason=stop\n",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0);
}

static void cmd_utx_selftest(void)
{
    fg_tx_gate_selftest_t st;
    (void)fg_tx_gate_selftest(&st);
    replyf("UTX_SELFTEST ok=%d boot_disarmed=%d bad_args=%d wrong_scope=%d sdr_scope=%d"
           " ext_scopes=%d expiry=%d manual_disarm=%d fault_disarm=%d cancel_poll=%d\n",
           st.ok ? 1 : 0, st.boot_disarmed_ok ? 1 : 0,
           st.bad_args_rejected ? 1 : 0, st.wrong_scope_rejected ? 1 : 0,
           st.sdr_scope_ok ? 1 : 0, st.ext_scopes_ok ? 1 : 0,
           st.expiry_ok ? 1 : 0, st.manual_disarm_ok ? 1 : 0,
           st.fault_disarm_ok ? 1 : 0, st.cancel_poll_ok ? 1 : 0);
}

static void cmd_ufault_selftest(void)
{
    fg_fault_selftest_t st;
    (void)fg_fault_selftest(&st);
    replyf("UFAULT_SELFTEST ok=%d wdt_ok=%d teardown_lockout_ok=%d tx_disarmed_ok=%d"
           " admission_blocked_ok=%d bounded_timeout_ok=%d rtc_diag_ok=%d restore_ok=%d"
           " rf_uncertain=%d rf_owner=%s tx_armed=%d guard_ok=%d\n",
           st.ok ? 1 : 0, st.wdt_ok ? 1 : 0, st.teardown_lockout_ok ? 1 : 0,
           st.tx_disarmed_ok ? 1 : 0, st.admission_blocked_ok ? 1 : 0,
           st.bounded_timeout_ok ? 1 : 0, st.rtc_diag_ok ? 1 : 0,
           st.restore_ok ? 1 : 0, st.rf_uncertain ? 1 : 0,
           radio_hal_owner_name(st.rf_owner), st.tx_armed ? 1 : 0,
           st.guard.all_ok ? 1 : 0);
}

static void cmd_upanic(void)
{
    fg_fault_diag_status_t d;
    fg_fault_get_status(&d);
    wifi_rx_desc_guard_stats_t rxg;
    wifi_rx_get_desc_guard_stats(&rxg);
    const char *tname = (d.prev_panic_tcb_name[0] != '\0') ? d.prev_panic_tcb_name : "none";
    replyf("UPANIC seen=%" PRIu32 " rst0=0x%02x rst1=0x%02x core=%u exc=%u pseudo=%u abort=%u"
           " exccause=0x%02" PRIx32 " pc=0x%08" PRIx32 " vaddr=0x%08" PRIx32
           " a0=0x%08" PRIx32 " a1=0x%08" PRIx32 " epc1=0x%08" PRIx32 " other_pc=0x%08" PRIx32
           " tcb=0x%08" PRIx32 " tname=%s ttop=0x%08" PRIx32 " tstk=0x%08" PRIx32
           " tend=0x%08" PRIx32 " tprio=%" PRIu32 " tcore=0x%08" PRIx32
           " tw4c=0x%08" PRIx32 " tprev=0x%08" PRIx32
           " task_pc=0x%08" PRIx32 " task_a0=0x%08" PRIx32 " task_a1=0x%08" PRIx32
           " p2_pc=0x%08" PRIx32 " p2_exc=0x%02" PRIx32 " p2_vaddr=0x%08" PRIx32
           " rx_hook=%" PRIu32 " rx_tot=%" PRIu32 " rx_csi=%" PRIu32 " rx_drop=%" PRIu32
           " rx_fw0=0x%08" PRIx32 " rx_ew0=0x%08" PRIx32 " rx_cnt=%u rx_clen=%u"
           " rx_w0=0x%08" PRIx32 " rx_w1=0x%08" PRIx32 " rx_w7=0x%08" PRIx32 " rx_prom=%u\n",
           d.prev_panic_seen, (unsigned)d.rom_rst0, (unsigned)d.rom_rst1,
           (unsigned)d.prev_panic_core, (unsigned)d.prev_panic_exception,
           (unsigned)d.prev_panic_pseudo, (unsigned)d.prev_panic_abort,
           d.prev_panic_exccause, d.prev_panic_pc, d.prev_panic_excvaddr,
           d.prev_panic_a0, d.prev_panic_a1, d.prev_panic_epc1, d.prev_panic_other_pc,
           d.prev_panic_tcb, tname, d.prev_panic_tcb_top, d.prev_panic_tcb_stack,
           d.prev_panic_tcb_end, d.prev_panic_tcb_prio, d.prev_panic_tcb_core,
           d.prev_panic_tcb_w4c, d.prev_panic_tcb_prev,
           d.prev_panic_task_pc, d.prev_panic_task_a0, d.prev_panic_task_a1,
           d.prev_panic_p2_pc, d.prev_panic_p2_exc, d.prev_panic_p2_vaddr,
           rxg.hook_installs, rxg.rx_total, rxg.rx_csi_ok, rxg.rx_desc_drops,
           rxg.last_first_w0, rxg.last_end_w0, (unsigned)rxg.last_cnt,
           (unsigned)rxg.last_csi_len, rxg.last_rx_w0, rxg.last_rx_w1,
           rxg.last_rx_w7, (unsigned)rxg.last_promisc);
}

static void cmd_usdr_tx_caps(void)
{
    replyf("USDR_TX_CAPS enabled=%d freq_min_mhz=%u freq_max_mhz=%u"
           " ism_min_mhz=%u ism_max_mhz=%u ism_max_gain=%u oob_max_gain=%u"
           " max_samples=%u max_bursts=%u max_total_us=%u"
           " bands_4ghz_5ghz_hw_supported=0 rates=40,80"
           " waveforms=cw,twotone,bpsk,lte_pss,nr_pss,lte_cell,nr_ssb\n",
           fg_tx_gate_is_sdr_tx_enabled() ? 1 : 0,
           (unsigned)SDR_TX_FREQ_MIN_MHZ, (unsigned)SDR_TX_FREQ_MAX_MHZ,
           (unsigned)SDR_TX_ISM_MIN_MHZ, (unsigned)SDR_TX_ISM_MAX_MHZ,
           (unsigned)SDR_TX_ISM_MAX_GAIN, (unsigned)SDR_TX_OOB_MAX_GAIN,
           (unsigned)SDR_TX_SAMPLES_MAX, (unsigned)SDR_TX_MAX_BURSTS,
           (unsigned)SDR_TX_MAX_TOTAL_US);
}

static void cmd_usdr_tx_selftest(void)
{
    sdr_tx_selftest_t st;
    (void)sdr_tx_selftest(&st);
    replyf("USDR_TX_SELFTEST ok=%d pack_ok=%d waveforms_ok=%d"
           " disarmed_rejected=%d oob_unshielded_rejected=%d"
           " hw_limit_4g_rejected=%d hw_limit_5g_rejected=%d gain_cap_rejected=%d\n",
           st.ok ? 1 : 0, st.pack_ok ? 1 : 0, st.waveforms_ok ? 1 : 0,
           st.disarmed_rejected ? 1 : 0, st.oob_unshielded_rejected ? 1 : 0,
           st.hw_limit_4g_rejected ? 1 : 0, st.hw_limit_5g_rejected ? 1 : 0,
           st.gain_cap_rejected ? 1 : 0);
}

static bool parse_i32_kv(const char *tok, const char *key, int32_t *out)
{
    size_t klen = strlen(key);
    if (strncmp(tok, key, klen) != 0 || tok[klen] != '=') {
        return false;
    }
    const char *val = tok + klen + 1;
    if (*val == '\0') {
        return false;
    }
    char *end = NULL;
    long v = strtol(val, &end, 10);
    if (end == val || *end != '\0') {
        return false;
    }
    *out = (int32_t)v;
    return true;
}

static void cmd_usdr_tx(char *args)
{
    uint32_t freq = 0U;
    const char *wf_str = "cw";
    int32_t tone_khz = 1000;
    uint32_t gain = 0U;
    uint32_t rate = 80U;
    uint32_t samples = 4096U;
    uint32_t bursts = 20U;
    uint32_t shielded = 0U;

    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "freq", &freq)) continue;
        if (parse_str_kv(tok, "wf", &wf_str)) continue;
        if (parse_i32_kv(tok, "tone_khz", &tone_khz)) continue;
        if (parse_u32_kv(tok, "gain", &gain)) continue;
        if (parse_u32_kv(tok, "rate", &rate)) continue;
        if (parse_u32_kv(tok, "samples", &samples)) continue;
        if (parse_u32_kv(tok, "bursts", &bursts)) continue;
        if (parse_u32_kv(tok, "shielded", &shielded)) continue;
        replyf("UERR code=EINVAL msg=bad_usdr_tx_arg:%s\n", tok);
        return;
    }
    sdr_tx_waveform_t wf = SDR_TX_WF_CW;
    if (!sdr_tx_parse_waveform(wf_str, &wf) || shielded > 1U) {
        replyf("UERR code=EINVAL msg=bad_usdr_tx_arg\n");
        return;
    }
    sdr_tx_params_t p = {
        .freq_mhz = freq,
        .waveform = wf,
        .tone_khz = tone_khz,
        .gain_step = gain,
        .rate_msps = rate,
        .samples = samples,
        .bursts = bursts,
        .shielded = (shielded == 1U),
    };
    sdr_tx_result_t r;
    if (fg_fault_is_rf_uncertain()) {
        memset(&r, 0, sizeof(r));
        r.freq_mhz = p.freq_mhz;
        r.waveform = p.waveform;
        r.gain_step = p.gain_step;
        r.rate_msps = p.rate_msps;
        r.samples = p.samples;
        r.bursts_requested = p.bursts;
        r.guard = radio_hal_check_guard(true);
        r.step = "rf_uncertain";
        r.stop_reason = "rf_uncertain";
        r.err = ESP_ERR_INVALID_STATE;
    } else {
        fg_fault_set_stage(FG_SVC_SDR_TX, FG_STAGE_SDR_TX, 0U,
                           (uint8_t)RADIO_OWNER_SDR_TX, fg_tx_gate_is_armed());
        (void)sdr_tx_run(&p, &r);
        fg_fault_set_idle();
        fg_wdt_feed();
    }
    replyf("USDR_TX ok=%d lease_id=%" PRIu32 " freq=%" PRIu32 " wf=%s gain=%" PRIu32
           " rate=%" PRIu32 " samples=%" PRIu32 " bursts=%" PRIu32 " bursts_done=%" PRIu32
           " pll_ok=%d crc32=%08" PRIx32 " tx_us=%" PRId64
           " guard_ok=%d step=%s stop_reason=%s rf_owner=%s tx_armed=%d err=%d\n",
           r.ok ? 1 : 0, r.lease_id, r.freq_mhz, sdr_tx_waveform_name(r.waveform),
           r.gain_step, r.rate_msps, r.samples, r.bursts_requested, r.bursts_done,
           r.pll_ok ? 1 : 0, r.crc32, r.tx_us,
           r.guard.all_ok ? 1 : 0, r.step ? r.step : "?",
           r.stop_reason ? r.stop_reason : "?",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0, (int)r.err);
}

static void cmd_uwifi_active(char *args)
{
    uint32_t channel = 0U;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "channel", &channel)) continue;
        replyf("UERR code=EINVAL msg=bad_uwifi_active_arg:%s\n", tok);
        return;
    }
    if (channel > 14U) {
        replyf("UERR code=EINVAL msg=uwifi_active_range\n");
        return;
    }
    wifi_lab_scan_result_t r;
    (void)wifi_lab_active_scan((uint8_t)channel, NULL, 0U, NULL, &r);
    replyf("UWIFI_ACTIVE ok=%d lease_id=%" PRIu32 " channel=%u ap_count=%" PRIu32
           " tx_pwr_qdbm=%d elapsed_us=%" PRId64 " guard_ok=%d step=%s stop_reason=%s"
           " rf_owner=%s tx_armed=%d err=%d\n",
           r.ok ? 1 : 0, r.lease_id, (unsigned)r.channel, r.ap_count,
           (int)r.tx_pwr_qdbm, r.elapsed_us, r.guard.all_ok ? 1 : 0,
           r.step ? r.step : "?", r.stop_reason ? r.stop_reason : "?",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0, (int)r.err);
}

static void cmd_uwifi_join(char *args)
{
    const char *ssid = NULL;
    const char *pass = NULL;
    const char *peer_ip = NULL;
    const char *proto_str = "udp";
    uint32_t ms = 10000U;
    uint32_t port = 0U;
    uint32_t count = 3U;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_str_kv(tok, "ssid", &ssid)) continue;
        if (parse_str_kv(tok, "pass", &pass)) continue;
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        if (parse_str_kv(tok, "peer_ip", &peer_ip)) continue;
        if (parse_u32_kv(tok, "port", &port)) continue;
        if (parse_u32_kv(tok, "count", &count)) continue;
        if (parse_str_kv(tok, "proto", &proto_str)) continue;
        replyf("UERR code=EINVAL msg=bad_uwifi_join_arg\n");
        return;
    }
    bool use_tcp = false;
    if (strcmp(proto_str, "tcp") == 0) {
        use_tcp = true;
    } else if (strcmp(proto_str, "udp") != 0) {
        replyf("UERR code=EINVAL msg=bad_uwifi_join_proto\n");
        return;
    }
    if (ssid == NULL || ms < 1000U || ms > 30000U || port > 65535U || count > 10U) {
        replyf("UERR code=EINVAL msg=uwifi_join_range\n");
        return;
    }
    wifi_lab_join_result_t r;
    (void)wifi_lab_sta_join_ex(ssid, pass, ms, peer_ip, (uint16_t)port, count, use_tcp, &r);
    /* Never echo SSID, passphrase, or peer IP in reply log. */
    replyf("UWIFI_JOIN ok=%d connected=%d ip_acquired=%d lease_id=%" PRIu32 " channel=%u rssi=%d"
           " rx_pkts=%" PRIu32 " tx_pkts=%" PRIu32 " rx_bytes=%" PRIu32 " tx_bytes=%" PRIu32
           " crc_err=%" PRIu32 " integrity_ok=%d tx_pwr_qdbm=%d elapsed_us=%" PRId64
           " guard_ok=%d step=%s stop_reason=%s rf_owner=%s tx_armed=%d err=%d\n",
           r.ok ? 1 : 0, r.connected ? 1 : 0, r.ip_acquired ? 1 : 0, r.lease_id,
           (unsigned)r.channel, (int)r.rssi,
           r.rx_pkts, r.tx_pkts, r.rx_bytes, r.tx_bytes, r.crc_err,
           r.integrity_ok ? 1 : 0, (int)r.tx_pwr_qdbm, r.elapsed_us,
           r.guard.all_ok ? 1 : 0, r.step ? r.step : "?",
           r.stop_reason ? r.stop_reason : "?",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0, (int)r.err);
}

static void cmd_uble_adv(char *args)
{
    uint32_t ms = 0U;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        replyf("UERR code=EINVAL msg=bad_uble_adv_arg:%s\n", tok);
        return;
    }
    if (ms < 100U || ms > 5000U) {
        replyf("UERR code=EINVAL msg=uble_adv_range\n");
        return;
    }
    ble_lab_adv_result_t r;
    (void)ble_lab_adv_run(ms, &r);
    replyf("UBLE_ADV ok=%d enabled=%d lease_id=%" PRIu32 " ms=%" PRIu32
           " ble_pwr_dbm=%d elapsed_us=%" PRId64 " guard_ok=%d step=%s stop_reason=%s"
           " rf_owner=%s tx_armed=%d err=%d\n",
           r.ok ? 1 : 0, r.enabled ? 1 : 0, r.lease_id, r.duration_ms,
           (int)r.ble_pwr_dbm, r.elapsed_us, r.guard.all_ok ? 1 : 0,
           r.step ? r.step : "?", r.stop_reason ? r.stop_reason : "?",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0, (int)r.err);
}

static void cmd_utx_power(void)
{
    fg_tx_power_status_t st;
    fg_tx_power_get_status(&st);
    replyf("UTX_POWER wifi_req_qdbm=%d wifi_actual_qdbm=%d wifi_applied=%d"
           " wifi_min_qdbm=%d wifi_cap_qdbm=%d"
           " ble_req_dbm=%d ble_actual_dbm=%d ble_applied=%d"
           " ble_min_dbm=%d ble_cap_dbm=%d sdr_calibrated=%d\n",
           (int)st.wifi_req_qdbm, (int)st.wifi_actual_qdbm, st.wifi_applied ? 1 : 0,
           (int)FG_TX_PWR_WIFI_MIN_QDBM, (int)FG_TX_PWR_WIFI_CAP_QDBM,
           (int)st.ble_req_dbm, (int)st.ble_actual_dbm, st.ble_applied ? 1 : 0,
           (int)FG_TX_PWR_BLE_MIN_DBM, (int)FG_TX_PWR_BLE_CAP_DBM,
           st.sdr_calibrated ? 1 : 0);
}

static void cmd_utx_power_set(char *args)
{
    bool set_wifi = false;
    bool set_ble = false;
    int32_t wifi_q = 0;
    int32_t ble_d = 0;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_i32_kv(tok, "wifi_qdbm", &wifi_q)) { set_wifi = true; continue; }
        if (parse_i32_kv(tok, "ble_dbm", &ble_d)) { set_ble = true; continue; }
        replyf("UERR code=EINVAL msg=bad_utx_power_arg:%s\n", tok);
        return;
    }
    if (!set_wifi && !set_ble) {
        replyf("UERR code=EINVAL msg=utx_power_arg_required\n");
        return;
    }
    esp_err_t err = ESP_OK;
    if (set_wifi) {
        if (wifi_q < FG_TX_PWR_WIFI_MIN_QDBM || wifi_q > FG_TX_PWR_WIFI_CAP_QDBM) {
            replyf("UTX_POWER_SET ok=0 err=%d step=wifi_range\n", (int)ESP_ERR_INVALID_ARG);
            return;
        }
        err = fg_tx_power_set_wifi_qdbm((int8_t)wifi_q);
        if (err != ESP_OK) {
            replyf("UTX_POWER_SET ok=0 err=%d step=wifi_set\n", (int)err);
            return;
        }
    }
    if (set_ble) {
        if (ble_d < FG_TX_PWR_BLE_MIN_DBM || ble_d > FG_TX_PWR_BLE_CAP_DBM) {
            replyf("UTX_POWER_SET ok=0 err=%d step=ble_range\n", (int)ESP_ERR_INVALID_ARG);
            return;
        }
        err = fg_tx_power_set_ble_dbm((int8_t)ble_d);
        if (err != ESP_OK) {
            replyf("UTX_POWER_SET ok=0 err=%d step=ble_set\n", (int)err);
            return;
        }
    }
    fg_tx_power_status_t st;
    fg_tx_power_get_status(&st);
    replyf("UTX_POWER_SET ok=1 wifi_req_qdbm=%d ble_req_dbm=%d sdr_calibrated=0\n",
           (int)st.wifi_req_qdbm, (int)st.ble_req_dbm);
}

static void cmd_utx_power_selftest(void)
{
    fg_tx_power_selftest_t st;
    (void)fg_tx_power_selftest(&st);
    replyf("UTX_POWER_SELFTEST ok=%d defaults=%d wifi_high=%d wifi_low=%d"
           " ble_high=%d ble_low=%d sdr_uncal=%d cap_exceed_rejected=%d"
           " conn_fail_closed=%d sdr_calibrated=0\n",
           st.ok ? 1 : 0, st.defaults_ok ? 1 : 0,
           st.wifi_high_rejected ? 1 : 0, st.wifi_low_rejected ? 1 : 0,
           st.ble_high_rejected ? 1 : 0, st.ble_low_rejected ? 1 : 0,
           st.sdr_uncalibrated_ok ? 1 : 0, st.cap_exceed_rejected ? 1 : 0,
           st.conn_fail_closed ? 1 : 0);
}

static void cmd_uble_gatt_selftest(void)
{
    ble_gatt_selftest_t st;
    (void)ble_gatt_selftest(&st);
    replyf("UBLE_GATT_SELFTEST ok=%d built=%d init=%d svcs=%d power=%d"
           " auth_policy_ok=%d unauth_rejected=%d pwr_fail_closed_ok=%d"
           " ble_pwr_dbm=%d guard_ok=%d\n",
           st.ok ? 1 : 0, st.gatt_built ? 1 : 0, st.init_ok ? 1 : 0,
           st.svcs_ok ? 1 : 0, st.power_ok ? 1 : 0,
           st.auth_policy_ok ? 1 : 0, st.unauth_rejected ? 1 : 0,
           st.pwr_fail_closed_ok ? 1 : 0,
           (int)st.ble_pwr_dbm, st.guard.all_ok ? 1 : 0);
}

static void gatt_passkey_emit_cb(uint32_t passkey, void *ctx)
{
    (void)ctx;
    replyf("UBLE_GATT_PASSKEY pin=%06" PRIu32 "\n", passkey);
}

static void cmd_uble_gatt_srv(char *args)
{
    uint32_t ms = 3000U;
    const char *auth_str = "mitm";
    uint32_t passkey = 0U;
    bool passkey_provided = false;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        if (parse_str_kv(tok, "auth", &auth_str)) continue;
        if (parse_u32_kv(tok, "passkey", &passkey)) { passkey_provided = true; continue; }
        replyf("UERR code=EINVAL msg=bad_uble_gatt_srv_arg\n");
        return;
    }
    bool require_mitm = true;
    if (strcmp(auth_str, "mitm") == 0) {
        require_mitm = true;
    } else if (strcmp(auth_str, "enc") == 0) {
        require_mitm = false;
    } else {
        replyf("UERR code=EINVAL msg=bad_uble_gatt_auth\n");
        return;
    }
    ble_gatt_srv_result_t r;
    (void)ble_gatt_server_run_ex(ms, require_mitm, passkey, passkey_provided,
                                 gatt_passkey_emit_cb, NULL, &r);
    replyf("UBLE_GATT_SRV ok=%d connected=%d authenticated=%d auth_mode=%s"
           " unauth_rejects=%" PRIu32 " lease_id=%" PRIu32 " ms=%" PRIu32
           " writes=%" PRIu32 " reads=%" PRIu32 " notifies=%" PRIu32
           " rx_pkts=%" PRIu32 " tx_pkts=%" PRIu32 " rx_bytes=%" PRIu32 " tx_bytes=%" PRIu32
           " crc_err=%" PRIu32 " integrity_ok=%d ble_pwr_dbm=%d"
           " elapsed_us=%" PRId64 " guard_ok=%d step=%s stop_reason=%s"
           " rf_owner=%s tx_armed=%d err=%d\n",
           r.ok ? 1 : 0, r.connected ? 1 : 0, r.authenticated ? 1 : 0,
           r.require_mitm ? "mitm" : "enc", r.unauth_rejects,
           r.lease_id, r.duration_ms, r.writes, r.reads, r.notifies,
           r.rx_pkts, r.tx_pkts, r.rx_bytes, r.tx_bytes, r.crc_err,
           r.integrity_ok ? 1 : 0, (int)r.ble_pwr_dbm,
           r.elapsed_us, r.guard.all_ok ? 1 : 0,
           r.step ? r.step : "?", r.stop_reason ? r.stop_reason : "?",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0, (int)r.err);
}

static bool parse_mac_str_le(const char *s, uint8_t out[6])
{
    unsigned int b[6];
    if (s == NULL || sscanf(s, "%2x:%2x:%2x:%2x:%2x:%2x",
                            &b[0], &b[1], &b[2], &b[3], &b[4], &b[5]) != 6) {
        return false;
    }
    if (strlen(s) != 17U) {
        return false;
    }
    /* NimBLE ble_addr_t.val is little-endian. */
    for (int i = 0; i < 6; i++) {
        out[5 - i] = (uint8_t)b[i];
    }
    return true;
}

static bool parse_mac_str_be(const char *s, uint8_t out[6])
{
    unsigned int b[6];
    if (s == NULL || sscanf(s, "%2x:%2x:%2x:%2x:%2x:%2x",
                            &b[0], &b[1], &b[2], &b[3], &b[4], &b[5]) != 6) {
        return false;
    }
    if (strlen(s) != 17U) {
        return false;
    }
    /* Wi-Fi / ESP-NOW MAC addresses are big-endian (network byte order). */
    for (int i = 0; i < 6; i++) {
        out[i] = (uint8_t)b[i];
    }
    return true;
}

static void cmd_uble_gatt_cli(char *args)
{
    const char *addr_str = NULL;
    const char *name_str = NULL;
    const char *msg = "ping";
    const char *auth_str = "mitm";
    uint32_t ms = 5000U;
    uint32_t scan_ms = 0U;
    uint32_t svc = 0U;
    uint32_t addr_type = 0U;
    uint32_t passkey = 0U;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_str_kv(tok, "addr", &addr_str)) continue;
        if (parse_u32_kv(tok, "svc", &svc)) continue;
        if (parse_str_kv(tok, "name", &name_str)) continue;
        if (parse_u32_kv(tok, "scan_ms", &scan_ms)) continue;
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        if (parse_u32_kv(tok, "addr_type", &addr_type)) continue;
        if (parse_str_kv(tok, "msg", &msg)) continue;
        if (parse_str_kv(tok, "auth", &auth_str)) continue;
        if (parse_u32_kv(tok, "passkey", &passkey)) continue;
        replyf("UERR code=EINVAL msg=bad_uble_gatt_cli_arg\n");
        return;
    }
    bool require_mitm = true;
    if (strcmp(auth_str, "mitm") == 0) {
        require_mitm = true;
    } else if (strcmp(auth_str, "enc") == 0) {
        require_mitm = false;
    } else {
        replyf("UERR code=EINVAL msg=bad_uble_gatt_auth\n");
        return;
    }
    if (svc > 1U || passkey > 999999U) {
        replyf("UERR code=EINVAL msg=bad_uble_gatt_cli_arg\n");
        return;
    }
    bool use_discovery = (svc == 1U) || (name_str != NULL);
    if (use_discovery && addr_str != NULL) {
        replyf("UERR code=EINVAL msg=bad_uble_gatt_cli_mode\n");
        return;
    }
    ble_gatt_cli_result_t r;
    if (use_discovery) {
        uint32_t eff_scan_ms = (scan_ms != 0U) ? scan_ms : ((ms < 4000U) ? ms : 4000U);
        if (eff_scan_ms < 500U || eff_scan_ms > 10000U ||
            (name_str != NULL && strlen(name_str) > 24U)) {
            replyf("UERR code=EINVAL msg=bad_uble_gatt_scan_arg\n");
            return;
        }
        (void)ble_gatt_client_discover_and_ping_ex(
            (svc == 1U), name_str, eff_scan_ms, ms, msg, require_mitm, passkey, &r);
    } else {
        uint8_t addr[6];
        if (addr_str == NULL || !parse_mac_str_le(addr_str, addr) || addr_type > 1U) {
            replyf("UERR code=EINVAL msg=bad_uble_gatt_addr\n");
            return;
        }
        (void)ble_gatt_client_ping_ex(addr, (uint8_t)addr_type, ms, msg, require_mitm, passkey, &r);
    }
    /* Never echo peer MAC address, RPA, or passkey. */
    replyf("UBLE_GATT_CLI ok=%d connected=%d authenticated=%d auth_mode=%s svc=%d chr=%d"
           " subscribed=%d wrote=%d notify_ok=%d read_ok=%d echo_match=%d integrity_ok=%d"
           " read_len=%" PRIu32 " rx_bytes=%" PRIu32 " tx_bytes=%" PRIu32 " ble_pwr_dbm=%d"
           " elapsed_us=%" PRId64 " guard_ok=%d step=%s stop_reason=%s"
           " rf_owner=%s tx_armed=%d err=%d discovered=%d\n",
           r.ok ? 1 : 0, r.connected ? 1 : 0, r.authenticated ? 1 : 0,
           r.require_mitm ? "mitm" : "enc", r.svc_found ? 1 : 0, r.chr_found ? 1 : 0,
           r.subscribed ? 1 : 0, r.wrote ? 1 : 0, r.notify_ok ? 1 : 0,
           r.read_ok ? 1 : 0, r.echo_match ? 1 : 0, r.integrity_ok ? 1 : 0,
           r.read_len, r.rx_bytes, r.tx_bytes, (int)r.ble_pwr_dbm,
           r.elapsed_us, r.guard.all_ok ? 1 : 0,
           r.step ? r.step : "?", r.stop_reason ? r.stop_reason : "?",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0, (int)r.err,
           r.discovered ? 1 : 0);
}

static void cmd_uwifi_tx_selftest(void)
{
    wifi_lab_tx_selftest_t st;
    (void)wifi_lab_tx_selftest(&st);
    replyf("UWIFI_TX_SELFTEST ok=%d built=%d ap_disarmed=%d espnow_disarmed=%d"
           " bad_pass=%d bad_ch=%d bad_count=%d echo_crc_ok=%d"
           " espnow_frame_ok=%d espnow_auth_ok=%d\n",
           st.ok ? 1 : 0, st.tx_built ? 1 : 0,
           st.ap_disarmed_rejected ? 1 : 0, st.espnow_disarmed_rejected ? 1 : 0,
           st.bad_pass_rejected ? 1 : 0, st.bad_ch_rejected ? 1 : 0,
           st.bad_count_rejected ? 1 : 0, st.echo_crc_ok ? 1 : 0,
           st.espnow_frame_ok ? 1 : 0, st.espnow_auth_ok ? 1 : 0);
}

static void cmd_uwifi_ap(char *args)
{
    const char *ssid = NULL;
    const char *pass = NULL;
    uint32_t ch = 11U;
    uint32_t ms = 4000U;
    uint32_t port = WIFI_LAB_ECHO_PORT_DEFAULT;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_str_kv(tok, "ssid", &ssid)) continue;
        if (parse_str_kv(tok, "pass", &pass)) continue;
        if (parse_u32_kv(tok, "ch", &ch)) continue;
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        if (parse_u32_kv(tok, "port", &port)) continue;
        replyf("UERR code=EINVAL msg=bad_uwifi_ap_arg\n");
        return;
    }
    if (ssid == NULL || pass == NULL || ch < 1U || ch > 13U ||
        ms < 1000U || ms > 30000U || port < 1024U || port > 65535U) {
        replyf("UERR code=EINVAL msg=uwifi_ap_range\n");
        return;
    }
    wifi_lab_ap_result_t r;
    (void)wifi_lab_softap_run_ex(ssid, pass, (uint8_t)ch, ms, (uint16_t)port, &r);
    /* Never echo SSID or passphrase. */
    replyf("UWIFI_AP ok=%d lease_id=%" PRIu32 " ch=%u ms=%" PRIu32 " port=%u"
           " sta_joined=%" PRIu32 " clients_connected=%" PRIu32
           " rx_pkts=%" PRIu32 " tx_pkts=%" PRIu32 " rx_bytes=%" PRIu32 " tx_bytes=%" PRIu32
           " crc_err=%" PRIu32 " integrity_ok=%d tx_pwr_qdbm=%d elapsed_us=%" PRId64
           " guard_ok=%d step=%s stop_reason=%s rf_owner=%s tx_armed=%d err=%d\n",
           r.ok ? 1 : 0, r.lease_id, (unsigned)r.channel, r.duration_ms, (unsigned)r.port,
           r.sta_joined, r.clients_connected, r.rx_pkts, r.tx_pkts, r.rx_bytes, r.tx_bytes,
           r.crc_err, r.integrity_ok ? 1 : 0, (int)r.tx_pwr_qdbm, r.elapsed_us,
           r.guard.all_ok ? 1 : 0, r.step ? r.step : "?",
           r.stop_reason ? r.stop_reason : "?",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0, (int)r.err);
}

static void cmd_uespnow(char *args)
{
    uint32_t ch = 11U;
    uint32_t count = 5U;
    uint32_t ms = 3000U;
    const char *msg = "FG-ESPNOW-PING";
    const char *mode_str = "ping";
    const char *peer_str = NULL;
    const char *key_str = NULL;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_u32_kv(tok, "ch", &ch)) continue;
        if (parse_u32_kv(tok, "count", &count)) continue;
        if (parse_u32_kv(tok, "ms", &ms)) continue;
        if (parse_str_kv(tok, "msg", &msg)) continue;
        if (parse_str_kv(tok, "mode", &mode_str)) continue;
        if (parse_str_kv(tok, "peer", &peer_str)) continue;
        if (parse_str_kv(tok, "key", &key_str)) continue;
        replyf("UERR code=EINVAL msg=bad_uespnow_arg\n");
        return;
    }
    wifi_lab_espnow_params_t p;
    memset(&p, 0, sizeof(p));
    p.channel = (uint8_t)ch;
    p.count = count;
    p.duration_ms = ms;
    p.msg = msg;
    if (strcmp(mode_str, "listen") == 0) {
        p.listen_mode = true;
    } else if (strcmp(mode_str, "ping") != 0) {
        replyf("UERR code=EINVAL msg=bad_uespnow_mode\n");
        return;
    }
    if (peer_str != NULL) {
        if (!parse_mac_str_be(peer_str, p.peer_mac)) {
            replyf("UERR code=EINVAL msg=bad_uespnow_peer\n");
            return;
        }
        p.has_peer = true;
    }
    if (key_str != NULL) {
        p.has_key = true;
        p.key = key_str;
    }
    wifi_lab_espnow_result_t r;
    (void)wifi_lab_espnow_run(&p, &r);
    /* Never echo peer MAC or key material. */
    replyf("UESPNOW ok=%d mode=%s peer_bound=%d encrypted=%d lease_id=%" PRIu32 " ch=%u"
           " sent=%" PRIu32 " req=%" PRIu32 " send_acked=%" PRIu32
           " rx_pkts=%" PRIu32 " acks_ok=%" PRIu32 " rx_bytes=%" PRIu32 " tx_bytes=%" PRIu32
           " crc_err=%" PRIu32 " auth_err=%" PRIu32 " integrity_ok=%d"
           " tx_pwr_qdbm=%d elapsed_us=%" PRId64 " guard_ok=%d step=%s stop_reason=%s"
           " rf_owner=%s tx_armed=%d err=%d\n",
           r.ok ? 1 : 0, r.listen_mode ? "listen" : "ping",
           r.peer_bound ? 1 : 0, r.encrypted ? 1 : 0,
           r.lease_id, (unsigned)r.channel, r.sent, r.requested, r.send_acked,
           r.rx_pkts, r.acks_ok, r.rx_bytes, r.tx_bytes, r.crc_err, r.auth_err,
           r.integrity_ok ? 1 : 0, (int)r.tx_pwr_qdbm, r.elapsed_us,
           r.guard.all_ok ? 1 : 0, r.step ? r.step : "?",
           r.stop_reason ? r.stop_reason : "?",
           current_rf_owner_name(), fg_tx_gate_is_armed() ? 1 : 0, (int)r.err);
}

static bool rk_sched_exec_cb(uint32_t svc_idx, uint32_t dwell_ms,
                             rk_sched_step_result_t *step_out, void *ctx)
{
    (void)ctx;
    fg_wdt_feed();
    memset(step_out, 0, sizeof(*step_out));
    step_out->dwell_ms = dwell_ms;
    if (fg_fault_is_rf_uncertain()) {
        step_out->executed = false;
        step_out->ok = false;
        step_out->guard_ok = radio_hal_check_guard(true).all_ok;
        return false;
    }
    bool step_ok = false;
    switch (svc_idx) {
    case 0U: { /* wifi_rx */
        wifi_rx_result_t wr;
        (void)wifi_rx_run(6U, dwell_ms, &wr);
        step_out->executed = true;
        step_out->ok = wr.ok;
        step_out->guard_ok = wr.guard.all_ok;
        step_out->utility_x100 = wr.frames * 100U;
        step_ok = wr.ok;
        break;
    }
    case 1U: { /* sdr_rx */
        sdr_rx_result_t sr;
        (void)run_sdr_rx_guarded(2437U, 4096U, 80U, SDR_RX_GAIN_AUTO, &sr);
        step_out->executed = true;
        step_out->ok = sr.ok;
        step_out->guard_ok = sr.guard.all_ok;
        step_out->utility_x100 = sr.ok ? 120U : 0U;
        step_ok = sr.ok;
        break;
    }
    case 2U: { /* ble_rx */
        if (!ble_rx_is_enabled()) {
            step_out->executed = false;
            step_out->ok = true;
            step_out->guard_ok = true;
            step_ok = true;
            break;
        }
        ble_rx_result_t br;
        (void)ble_rx_run(dwell_ms, &br);
        step_out->executed = true;
        step_out->ok = br.ok;
        step_out->guard_ok = br.guard.all_ok;
        step_out->utility_x100 = br.adv_count * 25U;
        step_ok = br.ok;
        break;
    }
    case 3U: { /* wifi_csi */
        ucsi_diag_state_t cs;
        uint32_t cd0c = 0U;
        radio_guard_status_t cg = {0};
        esp_err_t ce = run_ucsi_window(6U, dwell_ms, &cs, &cd0c, NULL, NULL, NULL, &cg);
        step_out->executed = true;
        step_out->ok = (ce == ESP_OK) && !cs.ramp_detected;
        step_out->guard_ok = cg.all_ok;
        step_out->cd0c = cd0c;
        step_out->ramp_hits = cs.ramp_detected ? 1U : 0U;
        step_out->utility_x100 = cs.frames * 110U;
        step_ok = step_out->ok;
        break;
    }
    case 4U: { /* lte_rx */
        cell_multi_result_t r;
        run_cell_scan_multi(false, 2140U, SDR_RX_GAIN_AUTO, 12U, &r);
        step_out->executed = true;
        step_out->ok = r.ok;
        step_out->guard_ok = radio_hal_check_guard(true).all_ok;
        step_out->utility_x100 = r.detected ? 250U : 50U;
        step_ok = r.ok;
        break;
    }
    case 5U: { /* nr_rx */
        cell_multi_result_t r;
        run_cell_scan_multi(true, 2140U, SDR_RX_GAIN_AUTO, 8U, &r);
        step_out->executed = true;
        step_out->ok = r.ok;
        step_out->guard_ok = radio_hal_check_guard(true).all_ok;
        step_out->utility_x100 = r.detected ? 250U : 50U;
        step_ok = r.ok;
        break;
    }
    default:
        step_ok = false;
        break;
    }
    fg_wdt_feed();
    return step_ok;
}

static void cmd_usched_selftest(void)
{
    rk_sched_selftest_t st;
    (void)rk_sched_selftest(&st);
    replyf("USCHED_SELFTEST ok=%d parse=%d rr=%d edf=%d ucb=%d deadline=%d\n",
           st.ok ? 1 : 0, st.parse_ok ? 1 : 0, st.rr_order_ok ? 1 : 0,
           st.edf_urgency_ok ? 1 : 0, st.ucb_explore_ok ? 1 : 0,
           st.deadline_track_ok ? 1 : 0);
}

static void cmd_usched(char *args)
{
    const char *policy_str = NULL;
    const char *profile_str = "4service";
    uint32_t budget_ms = 0U;
    char *save = NULL;
    for (char *tok = strtok_r(args, " \t", &save); tok != NULL; tok = strtok_r(NULL, " \t", &save)) {
        if (parse_str_kv(tok, "policy", &policy_str)) continue;
        if (parse_u32_kv(tok, "budget_ms", &budget_ms)) continue;
        if (parse_str_kv(tok, "profile", &profile_str)) continue;
        replyf("UERR code=EINVAL msg=bad_usched_arg:%s\n", tok);
        return;
    }
    rk_sched_policy_t pol = RK_POLICY_RR;
    bool include_cell = false;
    if (policy_str == NULL || !rk_sched_parse_policy(policy_str, &pol) ||
        budget_ms < 5000U || budget_ms > 30000U) {
        replyf("UERR code=EINVAL msg=usched_range\n");
        return;
    }
    if (strcmp(profile_str, "6service") == 0) {
        include_cell = true;
    } else if (strcmp(profile_str, "4service") != 0) {
        replyf("UERR code=EINVAL msg=bad_usched_profile\n");
        return;
    }
    if (fg_fault_is_rf_uncertain()) {
        radio_hal_mem_t m;
        radio_hal_get_mem(&m);
        replyf("USCHED ok=0 policy=%s profile=%s budget_ms=%" PRIu32 " elapsed_ms=0"
               " steps=0 dwell_ms=0 overhead_ms=0 duty_pct_x10=0 ov_pct_x10=0"
               " misses=0 utility_x100=0 ramp_hits=0 svc_steps=0,0,0,0,0,0"
               " heap_start=%" PRIu32 " heap_end=%" PRIu32 " heap_delta=0 guard_ok=%d"
               " step=rf_uncertain err=%d\n",
               rk_sched_policy_name(pol), include_cell ? "6service" : "4service",
               budget_ms, m.heap_int_free, m.heap_int_free,
               m.guard.all_ok ? 1 : 0, (int)ESP_ERR_INVALID_STATE);
        return;
    }
    rk_sched_summary_t s;
    (void)rk_sched_run(pol, budget_ms, include_cell, rk_sched_exec_cb, NULL, &s);
    if (fg_fault_is_rf_uncertain()) {
        s.ok = false;
    }
    uint32_t duty_x10 = (s.elapsed_ms > 0U)
                            ? (uint32_t)(((uint64_t)s.active_dwell_ms * 1000ULL) / s.elapsed_ms)
                            : 0U;
    uint32_t ov_x10 = (s.elapsed_ms > 0U)
                          ? (uint32_t)(((uint64_t)s.overhead_ms * 1000ULL) / s.elapsed_ms)
                          : 0U;
    replyf("USCHED ok=%d policy=%s profile=%s budget_ms=%" PRIu32 " elapsed_ms=%" PRIu32
           " steps=%" PRIu32 " dwell_ms=%" PRIu32 " overhead_ms=%" PRIu32
           " duty_pct_x10=%" PRIu32 " ov_pct_x10=%" PRIu32
           " misses=%" PRIu32 " utility_x100=%" PRIu32 " ramp_hits=%" PRIu32
           " svc_steps=%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32 ",%" PRIu32
           " heap_start=%" PRIu32 " heap_end=%" PRIu32 " heap_delta=%" PRId32 " guard_ok=%d\n",
           s.ok ? 1 : 0, rk_sched_policy_name(s.policy),
           s.include_cell ? "6service" : "4service",
           s.budget_ms, s.elapsed_ms, s.total_steps,
           s.active_dwell_ms, s.overhead_ms, duty_x10, ov_x10,
           s.deadline_misses, s.utility_sum_x100, s.ramp_hits,
           s.svc_steps[0], s.svc_steps[1], s.svc_steps[2],
           s.svc_steps[3], s.svc_steps[4], s.svc_steps[5],
           s.heap_start, s.heap_end, s.heap_delta, s.guard_ok ? 1 : 0);
}

static bool fc_sched_run_bridge(const char *policy, uint32_t budget_ms,
                                const char *profile, fc_sched_result_t *out, void *ctx)
{
    (void)ctx;
    rk_sched_policy_t pol = RK_POLICY_EDF;
    if (!rk_sched_parse_policy(policy, &pol)) {
        return false;
    }
    if (fg_fault_is_rf_uncertain()) {
        return false;
    }
    bool include_cell = (strcmp(profile, "6service") == 0);
    rk_sched_summary_t s;
    (void)rk_sched_run(pol, budget_ms, include_cell, rk_sched_exec_cb, NULL, &s);
    if (fg_fault_is_rf_uncertain()) {
        s.ok = false;
    }
    if (out != NULL) {
        out->steps = s.total_steps;
        out->duty_x10 = (s.elapsed_ms > 0U)
                            ? (uint32_t)(((uint64_t)s.active_dwell_ms * 1000ULL) / s.elapsed_ms)
                            : 0U;
        out->ov_x10 = (s.elapsed_ms > 0U)
                          ? (uint32_t)(((uint64_t)s.overhead_ms * 1000ULL) / s.elapsed_ms)
                          : 0U;
        out->misses = s.deadline_misses;
        out->util = s.utility_sum_x100;
        out->ramp = s.ramp_hits;
        out->guard_ok = s.guard_ok;
    }
    return s.ok;
}

static void cmd_ubootloader(char *args)
{
    while (*args == ' ' || *args == '\t') {
        args++;
    }
    if (strcmp(args, "confirm=1") != 0) {
        replyf("UERR code=EINVAL msg=ubootloader_confirm_required\n");
        return;
    }
    replyf("UBOOTLOADER ok=1\n");
    vTaskDelay(pdMS_TO_TICKS(50));
    REG_SET_BIT(RTC_CNTL_OPTION1_REG, RTC_CNTL_FORCE_DOWNLOAD_BOOT);
    esp_restart();
}

static bool handle_line(char *line)
{
    while (*line == ' ' || *line == '\t') {
        line++;
    }
    size_t len = strlen(line);
    while (len > 0 && (line[len - 1] == ' ' || line[len - 1] == '\t')) {
        line[--len] = '\0';
    }
    if (len == 0) {
        return false;
    }

    if (strcmp(line, "fgcap") == 0) {
        cmd_fgcap();
        return true;
    }
    if (strcmp(line, "STOP") == 0 || strcmp(line, "stop") == 0) {
        cmd_ustop();
        return true;
    }

    if (fg_fault_is_rf_uncertain() &&
        (strncmp(line, "fgsdr", 5) == 0 || strncmp(line, "fgcell", 6) == 0 ||
         strncmp(line, "fgscan", 6) == 0 || strncmp(line, "sniffbeacon", 11) == 0 ||
         strncmp(line, "scanall", 7) == 0 || strncmp(line, "sniffraw", 8) == 0 ||
         strncmp(line, "ble ", 4) == 0 || strncmp(line, "csi", 3) == 0 ||
         strncmp(line, "join", 4) == 0 || strncmp(line, "fgradio sched", 13) == 0)) {
        replyf("FGRADIO ERR rf_uncertain\n");
        return true;
    }

    if (flipper_compat_handle_line(line)) {
        return true;
    }

    char *sp = strpbrk(line, " \t");
    char *args = NULL;
    if (sp != NULL) {
        *sp = '\0';
        args = sp + 1;
    } else {
        args = line + len;
    }

    if (strcmp(line, "UINFO") == 0) {
        cmd_uinfo();
    } else if (strcmp(line, "USTATUS") == 0 || strcmp(line, "USTAT") == 0) {
        cmd_ustatus();
    } else if (strcmp(line, "UMEM") == 0) {
        cmd_umem();
    } else if (strcmp(line, "UBAUD") == 0) {
        cmd_ubaud(args);
    } else if (strcmp(line, "USTRESS") == 0) {
        cmd_ustress(args);
    } else if (strcmp(line, "UWIFI") == 0) {
        cmd_uwifi(args);
    } else if (strcmp(line, "USDR") == 0) {
        cmd_usdr(args);
    } else if (strcmp(line, "USDR_CAP") == 0) {
        cmd_usdr_cap(args);
    } else if (strcmp(line, "UCYCLE") == 0) {
        cmd_ucycle(args);
    } else if (strcmp(line, "ULEASE_TEST") == 0) {
        cmd_ulease_test();
    } else if (strcmp(line, "UTASK") == 0) {
        cmd_utask(args);
    } else if (strcmp(line, "UTASK_SELFTEST") == 0) {
        cmd_utask_selftest();
    } else if (strcmp(line, "UDSP_SELFTEST") == 0) {
        cmd_udsp_selftest();
    } else if (strcmp(line, "UOBS") == 0) {
        cmd_uobs(args);
    } else if (strcmp(line, "UOBS_SELFTEST") == 0) {
        cmd_uobs_selftest();
    } else if (strcmp(line, "UBLE") == 0) {
        cmd_uble(args);
    } else if (strcmp(line, "ULTE_PSS_SELFTEST") == 0) {
        cmd_ulte_pss_selftest();
    } else if (strcmp(line, "ULTE_CELL_SELFTEST") == 0) {
        cmd_ulte_cell_selftest();
    } else if (strcmp(line, "ULTE_MIB_SELFTEST") == 0) {
        cmd_ulte_mib_selftest();
    } else if (strcmp(line, "ULTE_SCAN") == 0) {
        cmd_cell_scan(false, args);
    } else if (strcmp(line, "UNR_SYNC_SELFTEST") == 0) {
        cmd_unr_sync_selftest();
    } else if (strcmp(line, "UNR_MIB_SELFTEST") == 0) {
        cmd_unr_mib_selftest();
    } else if (strcmp(line, "UNR_SCAN") == 0) {
        cmd_cell_scan(true, args);
    } else if (strcmp(line, "ULTE_E2E_SELFTEST") == 0) {
        cmd_ulte_e2e_selftest();
    } else if (strcmp(line, "UNR_E2E_SELFTEST") == 0) {
        cmd_unr_e2e_selftest();
    } else if (strcmp(line, "UCELL_SWEEP") == 0) {
        cmd_ucell_sweep(args);
    } else if (strcmp(line, "UCSI") == 0) {
        cmd_ucsi(args);
    } else if (strcmp(line, "UCYCLE3") == 0) {
        cmd_ucycle3(args);
    } else if (strcmp(line, "UTX_STATUS") == 0) {
        cmd_utx_status();
    } else if (strcmp(line, "UTX_ARM") == 0) {
        cmd_utx_arm(args);
    } else if (strcmp(line, "UTX_DISARM") == 0) {
        cmd_utx_disarm();
    } else if (strcmp(line, "UTX_SELFTEST") == 0) {
        cmd_utx_selftest();
    } else if (strcmp(line, "UFAULT_SELFTEST") == 0) {
        cmd_ufault_selftest();
    } else if (strcmp(line, "UPANIC") == 0) {
        cmd_upanic();
    } else if (strcmp(line, "UTX_POWER") == 0) {
        cmd_utx_power();
    } else if (strcmp(line, "UTX_POWER_SET") == 0) {
        cmd_utx_power_set(args);
    } else if (strcmp(line, "UTX_POWER_SELFTEST") == 0) {
        cmd_utx_power_selftest();
    } else if (strcmp(line, "UWIFI_ACTIVE") == 0) {
        cmd_uwifi_active(args);
    } else if (strcmp(line, "UWIFI_JOIN") == 0) {
        cmd_uwifi_join(args);
    } else if (strcmp(line, "UWIFI_TX_SELFTEST") == 0) {
        cmd_uwifi_tx_selftest();
    } else if (strcmp(line, "UWIFI_AP") == 0) {
        cmd_uwifi_ap(args);
    } else if (strcmp(line, "UESPNOW") == 0) {
        cmd_uespnow(args);
    } else if (strcmp(line, "UBLE_ADV") == 0) {
        cmd_uble_adv(args);
    } else if (strcmp(line, "UBLE_GATT_SELFTEST") == 0) {
        cmd_uble_gatt_selftest();
    } else if (strcmp(line, "UBLE_GATT_SRV") == 0) {
        cmd_uble_gatt_srv(args);
    } else if (strcmp(line, "UBLE_GATT_CLI") == 0) {
        cmd_uble_gatt_cli(args);
    } else if (strcmp(line, "USDR_TX_CAPS") == 0) {
        cmd_usdr_tx_caps();
    } else if (strcmp(line, "USDR_TX_SELFTEST") == 0) {
        cmd_usdr_tx_selftest();
    } else if (strcmp(line, "USDR_TX") == 0) {
        cmd_usdr_tx(args);
    } else if (strcmp(line, "USCHED_SELFTEST") == 0) {
        cmd_usched_selftest();
    } else if (strcmp(line, "USCHED") == 0) {
        cmd_usched(args);
    } else if (strcmp(line, "UBOOTLOADER") == 0) {
        cmd_ubootloader(args);
    } else if (strcmp(line, "URESET") == 0) {
        replyf("URESET ok=1\n");
        vTaskDelay(pdMS_TO_TICKS(50));
        esp_restart();
    } else {
        replyf("UERR code=EUNKNOWN msg=%s\n", line);
        return false;
    }
    return true;
}

static bool fc_cell_scan_bridge(bool is_nr, uint32_t freq_mhz, uint32_t bursts,
                                fc_cell_scan_result_t *out, void *ctx)
{
    (void)ctx;
    cell_multi_result_t r;
    run_cell_scan_multi(is_nr, freq_mhz, SDR_RX_GAIN_AUTO, bursts, &r);
    if (out != NULL) {
        out->detected = r.detected;
        out->pci = r.pci;
        out->sf = r.sf;
        out->best_papr_db = r.best_papr_db;
        out->best_corr = r.best_corr;
        out->bursts_tried = r.bursts_tried;
        out->mib_ok = r.mib_ok;
        out->sfn = r.sfn;
        out->bw_or_scs = r.bw_or_scs;
    }
    return r.ok;
}

static bool fc_cell_selftest_bridge(fc_cell_selftest_result_t *out, void *ctx)
{
    (void)ctx;
    fg_lte_pss_selftest_t s1 = {0};
    fg_lte_cell_selftest_t s2 = {0};
    fg_lte_mib_selftest_t s3 = {0};
    fg_nr_sync_selftest_t s4 = {0};
    fg_nr_mib_selftest_t s5 = {0};
    (void)fg_lte_pss_selftest(&s1);
    fg_wdt_feed();
    (void)fg_lte_cell_selftest(&s2);
    fg_wdt_feed();
    (void)fg_lte_mib_selftest(&s3);
    fg_wdt_feed();
    (void)fg_nr_sync_selftest(&s4);
    fg_wdt_feed();
    (void)fg_nr_mib_selftest(&s5);
    fg_wdt_feed();
    if (out != NULL) {
        out->lte_pss_ok = s1.ok;
        out->lte_cell_ok = s2.ok;
        out->lte_mib_ok = s3.ok;
        out->nr_sync_ok = s4.ok;
        out->nr_mib_ok = s5.ok;
    }
    return s1.ok && s2.ok && s3.ok && s4.ok && s5.ok;
}

static bool console_feed_byte(console_line_buf_t *lb, uint8_t ch, iq_transport_id_t console_id)
{
    if (ch == '\r') {
        return false;
    }
    if (ch == '\n') {
        bool disc = lb->discard;
        lb->buf[lb->pos] = '\0';
        lb->pos = 0U;
        lb->discard = false;
        if (disc) {
            return false;
        }
        g_active_console_id = console_id;
        if (handle_line(lb->buf) && console_id == IQ_TRANSPORT_UART0) {
            console_baud_touch_activity();
        }
        fg_wdt_feed();
        return true;
    }
    if (lb->discard) {
        return false;
    }
    if (lb->pos + 1U < sizeof(lb->buf)) {
        lb->buf[lb->pos++] = (char)ch;
    } else {
        lb->pos = 0U;
        lb->discard = true;
        s_uart_overflows++;
        g_active_console_id = console_id;
        replyf("UERR code=EOVERFLOW msg=line_too_long\n");
    }
    return false;
}

void app_main(void)
{
    esp_log_level_set("*", ESP_LOG_NONE);

    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    err = esp_timer_init();
    if (err != ESP_OK && err != ESP_ERR_INVALID_STATE) {
        ESP_ERROR_CHECK(err);
    }

    uart_config_t ucfg = {
        .baud_rate = CONSOLE_BAUD,
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    ESP_ERROR_CHECK(uart_driver_install(CONSOLE_UART, 1024, 1024, 0, NULL, 0));
    ESP_ERROR_CHECK(uart_param_config(CONSOLE_UART, &ucfg));
    iq_transport_init_uart0((int)CONSOLE_UART);
    (void)iq_transport_init_usb_jtag(USB_JTAG_RX_BUF_BYTES, USB_JTAG_TX_BUF_BYTES);

    s_boot_id = esp_random();
    fg_fault_diag_init(s_boot_id, esp_reset_reason());
    ESP_ERROR_CHECK(radio_hal_init());
    fg_tx_gate_init();
    fg_tx_gate_set_cancel_cb(uart_poll_tx_cancel, NULL);
    obs_init(s_boot_id);
    rk_init(s_boot_id, rk_backend_exec, NULL);
    ESP_ERROR_CHECK(wifi_rx_init());
    ESP_ERROR_CHECK(fg_wdt_subscribe_self());

    flipper_compat_io_t fc_io = {
        .write_bytes = uart_write_all,
        .write_str = uart_write_str,
        .poll_stop = uart_poll_stop,
        .cell_scan_fn = fc_cell_scan_bridge,
        .cell_selftest_fn = fc_cell_selftest_bridge,
        .sched_run_fn = fc_sched_run_bridge,
        .stress_run_fn = fc_stress_run_bridge,
        .ctx = NULL,
    };
    flipper_compat_init(&fc_io);

    /* Boot banner goes strictly to primary UART0; USB-JTAG stays silent until queried. */
    g_active_console_id = IQ_TRANSPORT_UART0;
    cmd_uinfo();

    console_line_buf_t uart_line;
    memset(&uart_line, 0, sizeof(uart_line));
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
    console_line_buf_t usb_line;
    memset(&usb_line, 0, sizeof(usb_line));
#endif
    uint8_t ch = 0;
    for (;;) {
        fg_wdt_feed();
        if (console_baud_check_revert()) {
            uart_line.pos = 0U;
            uart_line.discard = false;
        }

        bool got_any = false;
        while (uart_read_bytes(CONSOLE_UART, &ch, 1, 0) > 0) {
            got_any = true;
            if (console_feed_byte(&uart_line, ch, IQ_TRANSPORT_UART0)) {
                break;
            }
        }

#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
        if (usb_serial_jtag_is_driver_installed() && usb_serial_jtag_is_connected()) {
            while (usb_serial_jtag_read_bytes(&ch, 1, 0) > 0) {
                got_any = true;
                if (console_feed_byte(&usb_line, ch, IQ_TRANSPORT_USB_SERIAL_JTAG)) {
                    break;
                }
            }
        } else {
            usb_line.pos = 0U;
            usb_line.discard = false;
        }
#endif

        if (!got_any) {
            vTaskDelay(pdMS_TO_TICKS(10));
        }
    }
}
