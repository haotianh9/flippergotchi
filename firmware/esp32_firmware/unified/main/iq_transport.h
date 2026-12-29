/*
 * FlipperGotchi Radio OS — Stage 3 modular IQ stream transport abstraction.
 *
 * Active backend: CH343 UART0 (115200 default / 1000000 via UBAUD).
 * Modular hook: native USB Serial/JTAG (GPIO19/20) can be registered or
 * enabled via CONFIG_FG_IQ_USB_SERIAL_JTAG_ENABLE without breaking
 * sdkconfig.defaults (CONFIG_ESP_CONSOLE_SECONDARY_NONE=y).
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_IQ_TRANSPORT_H_
#define FG_UNIFIED_IQ_TRANSPORT_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef esp_err_t (*iq_tx_fn_t)(const void *data, size_t len, void *ctx);
typedef bool (*iq_abort_fn_t)(void *ctx);

typedef enum {
    IQ_TRANSPORT_UART0 = 0,
    IQ_TRANSPORT_USB_SERIAL_JTAG = 1,
    IQ_TRANSPORT_COUNT
} iq_transport_id_t;

typedef struct {
    iq_transport_id_t id;
    const char *name;
    iq_tx_fn_t write;
    esp_err_t (*flush)(uint32_t timeout_ms, void *ctx);
    bool (*is_available)(void *ctx);
    void *ctx;
} iq_transport_ops_t;

void iq_transport_init_uart0(int uart_num);
esp_err_t iq_transport_init_usb_jtag(uint32_t rx_buf_bytes, uint32_t tx_buf_bytes);
esp_err_t iq_transport_register(const iq_transport_ops_t *ops);
esp_err_t iq_transport_select(iq_transport_id_t id);
iq_transport_id_t iq_transport_active(void);
bool iq_transport_is_available(iq_transport_id_t id);
const char *iq_transport_name(iq_transport_id_t id);
bool iq_transport_parse(const char *name, iq_transport_id_t *out);

esp_err_t iq_transport_write_id(iq_transport_id_t id, const void *data, size_t len);
esp_err_t iq_transport_write_abortable(iq_transport_id_t id, const void *data, size_t len,
                                       iq_abort_fn_t abort_cb, void *abort_ctx,
                                       bool *aborted_out);
esp_err_t iq_transport_flush_id(iq_transport_id_t id, uint32_t timeout_ms);
esp_err_t iq_transport_write(const void *data, size_t len);
esp_err_t iq_transport_flush(uint32_t timeout_ms);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_IQ_TRANSPORT_H_ */
