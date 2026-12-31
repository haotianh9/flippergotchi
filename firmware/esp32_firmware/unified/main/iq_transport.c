/*
 * FlipperGotchi Radio OS — Stage 3 modular IQ stream transport implementation.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#include "iq_transport.h"

#include <string.h>
#include "driver/uart.h"
#include "fg_fault_diag.h"
#include "freertos/FreeRTOS.h"

#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
#include "driver/usb_serial_jtag.h"
#endif

static iq_transport_ops_t s_transports[IQ_TRANSPORT_COUNT];
static iq_transport_id_t s_active = IQ_TRANSPORT_UART0;
static int s_uart_num = (int)UART_NUM_0;

static esp_err_t uart0_iq_write(const void *data, size_t len, void *ctx)
{
    if (data == NULL && len > 0U) {
        return ESP_ERR_INVALID_ARG;
    }
    int port = (ctx != NULL) ? *(const int *)ctx : s_uart_num;
    const uint8_t *p = (const uint8_t *)data;
    size_t rem = len;
    while (rem > 0U) {
        size_t chunk = (rem > 512U) ? 512U : rem;
        int written = uart_write_bytes((uart_port_t)port, p, chunk);
        if (written <= 0) {
            return ESP_FAIL;
        }
        p += (size_t)written;
        rem -= (size_t)written;
        fg_wdt_feed();
    }
    return ESP_OK;
}

static esp_err_t uart0_iq_flush(uint32_t timeout_ms, void *ctx)
{
    int port = (ctx != NULL) ? *(const int *)ctx : s_uart_num;
    fg_wdt_feed();
    return uart_wait_tx_done((uart_port_t)port, pdMS_TO_TICKS(timeout_ms));
}

static bool uart0_iq_available(void *ctx)
{
    (void)ctx;
    return true;
}

#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
#define USB_JTAG_WRITE_SLICE_BYTES      512U
#define USB_JTAG_WRITE_SLICE_TIMEOUT_MS 80U
#define USB_JTAG_WRITE_TIMEOUT_MS       400U
#define USB_JTAG_FLUSH_SLICE_MS         80U
#define USB_JTAG_FLUSH_MAX_MS           400U

static esp_err_t usb_jtag_iq_write_ex(const void *data, size_t len,
                                      iq_abort_fn_t abort_cb, void *abort_ctx,
                                      bool *aborted_out)
{
    if (aborted_out != NULL) {
        *aborted_out = false;
    }
    if (data == NULL && len > 0U) {
        return ESP_ERR_INVALID_ARG;
    }
    if (!usb_serial_jtag_is_driver_installed() || !usb_serial_jtag_is_connected()) {
        return ESP_ERR_INVALID_STATE;
    }
    const uint8_t *p = (const uint8_t *)data;
    size_t rem = len;
    while (rem > 0U) {
        size_t chunk = (rem > USB_JTAG_WRITE_SLICE_BYTES) ? USB_JTAG_WRITE_SLICE_BYTES : rem;
        uint32_t waited_ms = 0U;
        int written = 0;
        while (waited_ms < USB_JTAG_WRITE_TIMEOUT_MS) {
            fg_wdt_feed();
            if (!usb_serial_jtag_is_connected()) {
                return ESP_ERR_INVALID_STATE;
            }
            if (abort_cb != NULL && abort_cb(abort_ctx)) {
                if (aborted_out != NULL) {
                    *aborted_out = true;
                }
                return ESP_ERR_INVALID_STATE;
            }
            uint32_t slice_ms = USB_JTAG_WRITE_TIMEOUT_MS - waited_ms;
            if (slice_ms > USB_JTAG_WRITE_SLICE_TIMEOUT_MS) {
                slice_ms = USB_JTAG_WRITE_SLICE_TIMEOUT_MS;
            }
            written = usb_serial_jtag_write_bytes(p, chunk, pdMS_TO_TICKS(slice_ms));
            if (written > 0) {
                break;
            }
            waited_ms += slice_ms;
        }
        if (written <= 0) {
            return ESP_ERR_TIMEOUT;
        }
        p += (size_t)written;
        rem -= (size_t)written;
    }
    return ESP_OK;
}

static esp_err_t usb_jtag_iq_write(const void *data, size_t len, void *ctx)
{
    (void)ctx;
    return usb_jtag_iq_write_ex(data, len, NULL, NULL, NULL);
}

static esp_err_t usb_jtag_iq_flush(uint32_t timeout_ms, void *ctx)
{
    (void)ctx;
    fg_wdt_feed();
    if (!usb_serial_jtag_is_driver_installed() || !usb_serial_jtag_is_connected()) {
        return ESP_ERR_INVALID_STATE;
    }
    uint32_t eff_ms = (timeout_ms > 0U && timeout_ms <= USB_JTAG_FLUSH_MAX_MS)
                          ? timeout_ms
                          : USB_JTAG_FLUSH_MAX_MS;
    uint32_t waited_ms = 0U;
    while (waited_ms < eff_ms) {
        fg_wdt_feed();
        if (!usb_serial_jtag_is_connected()) {
            return ESP_ERR_INVALID_STATE;
        }
        uint32_t slice_ms = eff_ms - waited_ms;
        if (slice_ms > USB_JTAG_FLUSH_SLICE_MS) {
            slice_ms = USB_JTAG_FLUSH_SLICE_MS;
        }
        esp_err_t err = usb_serial_jtag_wait_tx_done(pdMS_TO_TICKS(slice_ms));
        if (err == ESP_OK) {
            return ESP_OK;
        }
        if (err != ESP_ERR_TIMEOUT) {
            return err;
        }
        waited_ms += slice_ms;
    }
    return ESP_ERR_TIMEOUT;
}

static bool usb_jtag_iq_available(void *ctx)
{
    (void)ctx;
    return usb_serial_jtag_is_driver_installed() && usb_serial_jtag_is_connected();
}
#else
static esp_err_t usb_jtag_stub_write(const void *data, size_t len, void *ctx)
{
    (void)data;
    (void)len;
    (void)ctx;
    return ESP_ERR_NOT_SUPPORTED;
}

static esp_err_t usb_jtag_stub_flush(uint32_t timeout_ms, void *ctx)
{
    (void)timeout_ms;
    (void)ctx;
    return ESP_ERR_NOT_SUPPORTED;
}

static bool usb_jtag_stub_available(void *ctx)
{
    (void)ctx;
    return false;
}
#endif

void iq_transport_init_uart0(int uart_num)
{
    memset(s_transports, 0, sizeof(s_transports));
    s_uart_num = uart_num;
    s_transports[IQ_TRANSPORT_UART0] = (iq_transport_ops_t){
        .id = IQ_TRANSPORT_UART0,
        .name = "uart0",
        .write = uart0_iq_write,
        .flush = uart0_iq_flush,
        .is_available = uart0_iq_available,
        .ctx = &s_uart_num,
    };
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
    s_transports[IQ_TRANSPORT_USB_SERIAL_JTAG] = (iq_transport_ops_t){
        .id = IQ_TRANSPORT_USB_SERIAL_JTAG,
        .name = "usb_jtag",
        .write = usb_jtag_iq_write,
        .flush = usb_jtag_iq_flush,
        .is_available = usb_jtag_iq_available,
        .ctx = NULL,
    };
#else
    s_transports[IQ_TRANSPORT_USB_SERIAL_JTAG] = (iq_transport_ops_t){
        .id = IQ_TRANSPORT_USB_SERIAL_JTAG,
        .name = "usb_jtag",
        .write = usb_jtag_stub_write,
        .flush = usb_jtag_stub_flush,
        .is_available = usb_jtag_stub_available,
        .ctx = NULL,
    };
#endif
    s_active = IQ_TRANSPORT_UART0;
}

esp_err_t iq_transport_init_usb_jtag(uint32_t rx_buf_bytes, uint32_t tx_buf_bytes)
{
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
    if (usb_serial_jtag_is_driver_installed()) {
        return ESP_OK;
    }
    usb_serial_jtag_driver_config_t cfg = {
        .rx_buffer_size = (rx_buf_bytes > 64U) ? rx_buf_bytes : 512U,
        .tx_buffer_size = (tx_buf_bytes > 64U) ? tx_buf_bytes : 2048U,
    };
    return usb_serial_jtag_driver_install(&cfg);
#else
    (void)rx_buf_bytes;
    (void)tx_buf_bytes;
    return ESP_ERR_NOT_SUPPORTED;
#endif
}

esp_err_t iq_transport_register(const iq_transport_ops_t *ops)
{
    if (ops == NULL || (uint32_t)ops->id >= (uint32_t)IQ_TRANSPORT_COUNT || ops->write == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    s_transports[ops->id] = *ops;
    return ESP_OK;
}

bool iq_transport_is_available(iq_transport_id_t id)
{
    if ((uint32_t)id >= (uint32_t)IQ_TRANSPORT_COUNT) {
        return false;
    }
    const iq_transport_ops_t *ops = &s_transports[id];
    if (ops->write == NULL) {
        return false;
    }
    return (ops->is_available != NULL) ? ops->is_available(ops->ctx) : true;
}

esp_err_t iq_transport_select(iq_transport_id_t id)
{
    if (!iq_transport_is_available(id)) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    s_active = id;
    return ESP_OK;
}

iq_transport_id_t iq_transport_active(void)
{
    return s_active;
}

const char *iq_transport_name(iq_transport_id_t id)
{
    if ((uint32_t)id < (uint32_t)IQ_TRANSPORT_COUNT && s_transports[id].name != NULL) {
        return s_transports[id].name;
    }
    return "unknown";
}

bool iq_transport_parse(const char *name, iq_transport_id_t *out)
{
    if (name == NULL || out == NULL) {
        return false;
    }
    if (strcmp(name, "uart0") == 0) {
        *out = IQ_TRANSPORT_UART0;
        return true;
    }
    if (strcmp(name, "usb_jtag") == 0) {
        *out = IQ_TRANSPORT_USB_SERIAL_JTAG;
        return true;
    }
    return false;
}

esp_err_t iq_transport_write_id(iq_transport_id_t id, const void *data, size_t len)
{
    if ((uint32_t)id >= (uint32_t)IQ_TRANSPORT_COUNT || !iq_transport_is_available(id)) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    return s_transports[id].write(data, len, s_transports[id].ctx);
}

esp_err_t iq_transport_write_abortable(iq_transport_id_t id, const void *data, size_t len,
                                       iq_abort_fn_t abort_cb, void *abort_ctx,
                                       bool *aborted_out)
{
    if (aborted_out != NULL) {
        *aborted_out = false;
    }
    if ((uint32_t)id >= (uint32_t)IQ_TRANSPORT_COUNT || !iq_transport_is_available(id)) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    if (data == NULL && len > 0U) {
        return ESP_ERR_INVALID_ARG;
    }
#ifdef CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE
    if (id == IQ_TRANSPORT_USB_SERIAL_JTAG && s_transports[id].write == usb_jtag_iq_write) {
        return usb_jtag_iq_write_ex(data, len, abort_cb, abort_ctx, aborted_out);
    }
#endif
    const uint8_t *p = (const uint8_t *)data;
    size_t rem = len;
    const size_t max_slice = (id == IQ_TRANSPORT_USB_SERIAL_JTAG) ? 512U : 256U;
    while (rem > 0U) {
        fg_wdt_feed();
        if (!iq_transport_is_available(id)) {
            return ESP_ERR_INVALID_STATE;
        }
        if (abort_cb != NULL && abort_cb(abort_ctx)) {
            if (aborted_out != NULL) {
                *aborted_out = true;
            }
            return ESP_ERR_INVALID_STATE;
        }
        size_t chunk = (rem > max_slice) ? max_slice : rem;
        esp_err_t err = s_transports[id].write(p, chunk, s_transports[id].ctx);
        if (err != ESP_OK) {
            return err;
        }
        p += chunk;
        rem -= chunk;
    }
    return ESP_OK;
}

esp_err_t iq_transport_flush_id(iq_transport_id_t id, uint32_t timeout_ms)
{
    if ((uint32_t)id >= (uint32_t)IQ_TRANSPORT_COUNT || !iq_transport_is_available(id)) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    if (s_transports[id].flush == NULL) {
        return ESP_OK;
    }
    return s_transports[id].flush(timeout_ms, s_transports[id].ctx);
}

esp_err_t iq_transport_write(const void *data, size_t len)
{
    return iq_transport_write_id(s_active, data, len);
}

esp_err_t iq_transport_flush(uint32_t timeout_ms)
{
    return iq_transport_flush_id(s_active, timeout_ms);
}
