#include "uart_bridge.h"

#include <furi_hal_serial.h>
#include <furi_hal_serial_control.h>
#include <furi_hal_usb.h>
#include <furi_hal_usb_cdc.h>

#include <string.h>

#define FG_BRIDGE_IFACE       (1U)
#define FG_BRIDGE_TX_MAX      (CDC_DATA_SZ - 1U) /* 63 B avoids USB FS ZLP delays */
#define FG_BRIDGE_STREAM_SIZE (4096U)
#define FG_BRIDGE_DEFAULT_BAUD (115200U)
#define FG_BRIDGE_MIN_BAUD    (9600U)
#define FG_BRIDGE_MAX_BAUD    (921600U)
#define FG_BRIDGE_TX_SEM_MS   (50U)

typedef enum {
    FgBridgeFlagStop = (1U << 0),
    FgBridgeFlagRx = (1U << 1),
    FgBridgeFlagBaud = (1U << 2),
} FgBridgeFlags;

#define FG_BRIDGE_CDC_FLAGS  (FgBridgeFlagStop | FgBridgeFlagRx | FgBridgeFlagBaud)
#define FG_BRIDGE_UART_FLAGS (FgBridgeFlagStop | FgBridgeFlagRx)

struct FlipperGotchiUartBridge {
    FuriHalUsbInterface* previous_interface;
    bool switched_interface;
    FuriHalSerialHandle* serial;
    FuriStreamBuffer* uart_rx_stream;
    FuriSemaphore* tx_sem;
    FuriThread* cdc_rx_thread;
    FuriThread* uart_rx_thread;
    CdcCallbacks cdc_callbacks;
    volatile uint32_t baud;
    volatile uint32_t pending_baud;
    volatile uint32_t tx_bytes; /* CDC1 -> UART */
    volatile uint32_t rx_bytes; /* UART -> CDC1 */
    volatile bool connected;
    volatile bool stopping;
};

static uint32_t fg_bridge_clamp_baud(uint32_t baud) {
    if(baud < FG_BRIDGE_MIN_BAUD || baud > FG_BRIDGE_MAX_BAUD) {
        return FG_BRIDGE_DEFAULT_BAUD;
    }
    return baud;
}

static void fg_bridge_cdc_state_cb(void* context, CdcState state) {
    FlipperGotchiUartBridge* bridge = context;
    if(!bridge) return;
    bool conn = (state == CdcStateConnected);
    bridge->connected = conn;
    if(conn && bridge->tx_sem) {
        furi_semaphore_release(bridge->tx_sem);
    }
}

static void fg_bridge_cdc_tx_ep_cb(void* context) {
    FlipperGotchiUartBridge* bridge = context;
    if(!bridge || !bridge->tx_sem) return;
    furi_semaphore_release(bridge->tx_sem);
}

static void fg_bridge_cdc_rx_ep_cb(void* context) {
    FlipperGotchiUartBridge* bridge = context;
    if(!bridge || !bridge->cdc_rx_thread) return;
    furi_thread_flags_set(furi_thread_get_id(bridge->cdc_rx_thread), FgBridgeFlagRx);
}

static void fg_bridge_cdc_config_cb(void* context, struct usb_cdc_line_coding* config) {
    FlipperGotchiUartBridge* bridge = context;
    if(!bridge || !config) return;
    uint32_t next_baud = config->dwDTERate;
    if(next_baud >= FG_BRIDGE_MIN_BAUD && next_baud <= FG_BRIDGE_MAX_BAUD) {
        bridge->pending_baud = next_baud;
        if(bridge->cdc_rx_thread) {
            furi_thread_flags_set(furi_thread_get_id(bridge->cdc_rx_thread), FgBridgeFlagBaud);
        }
    }
}

static void fg_bridge_uart_irq_cb(
    FuriHalSerialHandle* handle,
    FuriHalSerialRxEvent event,
    void* context) {
    FlipperGotchiUartBridge* bridge = context;
    if(!bridge || !bridge->uart_rx_stream) return;

    if(event & FuriHalSerialRxEventData) {
        bool pushed = false;
        while(furi_hal_serial_async_rx_available(handle)) {
            uint8_t byte = furi_hal_serial_async_rx(handle);
            if(furi_stream_buffer_send(bridge->uart_rx_stream, &byte, 1, 0) == 1) {
                pushed = true;
            }
        }
        if(pushed && bridge->uart_rx_thread) {
            furi_thread_flags_set(furi_thread_get_id(bridge->uart_rx_thread), FgBridgeFlagRx);
        }
    }
}

static int32_t fg_bridge_cdc_rx_worker(void* context) {
    FlipperGotchiUartBridge* bridge = context;
    uint8_t buf[CDC_DATA_SZ];

    while(!bridge->stopping) {
        uint32_t flags = furi_thread_flags_wait(FG_BRIDGE_CDC_FLAGS, FuriFlagWaitAny, 100);
        if(flags & FuriFlagError) {
            if(flags == (uint32_t)FuriFlagErrorTimeout) continue;
            break;
        }
        if(flags & FgBridgeFlagStop) break;

        if(flags & FgBridgeFlagBaud) {
            uint32_t target = bridge->pending_baud;
            if(bridge->serial && target >= FG_BRIDGE_MIN_BAUD && target <= FG_BRIDGE_MAX_BAUD &&
               target != bridge->baud) {
                if(furi_hal_serial_is_baud_rate_supported(bridge->serial, target)) {
                    furi_hal_serial_set_br(bridge->serial, target);
                    bridge->baud = target;
                }
            }
        }

        if(flags & FgBridgeFlagRx) {
            while(!bridge->stopping) {
                int32_t n = furi_hal_cdc_receive(FG_BRIDGE_IFACE, buf, CDC_DATA_SZ);
                if(n <= 0) break;
                if(bridge->serial) {
                    furi_hal_serial_tx(bridge->serial, buf, (size_t)n);
                    furi_hal_serial_tx_wait_complete(bridge->serial);
                }
                bridge->tx_bytes += (uint32_t)n;
            }
        }
    }

    return 0;
}

static int32_t fg_bridge_uart_rx_worker(void* context) {
    FlipperGotchiUartBridge* bridge = context;
    uint8_t buf[FG_BRIDGE_TX_MAX];

    while(!bridge->stopping) {
        uint32_t flags = furi_thread_flags_wait(FG_BRIDGE_UART_FLAGS, FuriFlagWaitAny, 100);
        if(flags & FuriFlagError) {
            if(flags == (uint32_t)FuriFlagErrorTimeout) continue;
            break;
        }
        if(flags & FgBridgeFlagStop) break;

        while(!bridge->stopping) {
            size_t n = furi_stream_buffer_receive(
                bridge->uart_rx_stream, buf, sizeof(buf), 0);
            if(n == 0) break;
            if(!bridge->connected) {
                continue;
            }
            if(furi_semaphore_acquire(bridge->tx_sem, FG_BRIDGE_TX_SEM_MS) == FuriStatusOk) {
                if(bridge->connected && !bridge->stopping) {
                    furi_hal_cdc_send(FG_BRIDGE_IFACE, buf, (uint16_t)n);
                    bridge->rx_bytes += (uint32_t)n;
                } else {
                    furi_semaphore_release(bridge->tx_sem);
                }
            }
        }
    }

    return 0;
}

FlipperGotchiUartBridge* flippergotchi_uart_bridge_alloc(uint32_t baud) {
    FlipperGotchiUartBridge* bridge = malloc(sizeof(FlipperGotchiUartBridge));
    if(!bridge) return NULL;
    memset(bridge, 0, sizeof(*bridge));

    bridge->baud = fg_bridge_clamp_baud(baud);
    bridge->pending_baud = bridge->baud;
    bridge->uart_rx_stream = furi_stream_buffer_alloc(FG_BRIDGE_STREAM_SIZE, 1);
    bridge->tx_sem = furi_semaphore_alloc(1, 1);
    bridge->cdc_rx_thread = furi_thread_alloc();
    bridge->uart_rx_thread = furi_thread_alloc();
    if(!bridge->uart_rx_stream || !bridge->tx_sem || !bridge->cdc_rx_thread ||
       !bridge->uart_rx_thread) {
        flippergotchi_uart_bridge_free(bridge);
        return NULL;
    }

    bridge->serial = furi_hal_serial_control_acquire(FuriHalSerialIdUsart);
    if(!bridge->serial) {
        flippergotchi_uart_bridge_free(bridge);
        return NULL;
    }

    furi_thread_set_name(bridge->cdc_rx_thread, "FgBridgeCdcRx");
    furi_thread_set_stack_size(bridge->cdc_rx_thread, 2048);
    furi_thread_set_context(bridge->cdc_rx_thread, bridge);
    furi_thread_set_callback(bridge->cdc_rx_thread, fg_bridge_cdc_rx_worker);

    furi_thread_set_name(bridge->uart_rx_thread, "FgBridgeUartRx");
    furi_thread_set_stack_size(bridge->uart_rx_thread, 2048);
    furi_thread_set_context(bridge->uart_rx_thread, bridge);
    furi_thread_set_callback(bridge->uart_rx_thread, fg_bridge_uart_rx_worker);

    furi_thread_start(bridge->cdc_rx_thread);
    furi_thread_start(bridge->uart_rx_thread);

    furi_hal_serial_init(bridge->serial, bridge->baud);
    furi_hal_serial_async_rx_start(bridge->serial, fg_bridge_uart_irq_cb, bridge, false);

    bridge->previous_interface = furi_hal_usb_get_config();
    if(bridge->previous_interface != &usb_cdc_dual) {
        bridge->switched_interface = furi_hal_usb_set_config(&usb_cdc_dual, NULL);
        if(bridge->switched_interface) {
            furi_delay_ms(100);
        }
    }

    bridge->cdc_callbacks.state_callback = fg_bridge_cdc_state_cb;
    bridge->cdc_callbacks.tx_ep_callback = fg_bridge_cdc_tx_ep_cb;
    bridge->cdc_callbacks.rx_ep_callback = fg_bridge_cdc_rx_ep_cb;
    bridge->cdc_callbacks.config_callback = fg_bridge_cdc_config_cb;
    furi_hal_cdc_set_callbacks(FG_BRIDGE_IFACE, &bridge->cdc_callbacks, bridge);

    return bridge;
}

void flippergotchi_uart_bridge_free(FlipperGotchiUartBridge* bridge) {
    if(!bridge) return;

    bridge->stopping = true;
    bridge->connected = false;

    furi_hal_cdc_set_callbacks(FG_BRIDGE_IFACE, NULL, NULL);
    if(bridge->tx_sem) {
        furi_semaphore_release(bridge->tx_sem);
    }

    if(bridge->serial) {
        furi_hal_serial_async_rx_stop(bridge->serial);
        furi_hal_serial_deinit(bridge->serial);
        furi_hal_serial_control_release(bridge->serial);
        bridge->serial = NULL;
    }

    if(bridge->cdc_rx_thread) {
        furi_thread_flags_set(furi_thread_get_id(bridge->cdc_rx_thread), FgBridgeFlagStop);
        furi_thread_join(bridge->cdc_rx_thread);
        furi_thread_free(bridge->cdc_rx_thread);
        bridge->cdc_rx_thread = NULL;
    }

    if(bridge->uart_rx_thread) {
        furi_thread_flags_set(furi_thread_get_id(bridge->uart_rx_thread), FgBridgeFlagStop);
        furi_thread_join(bridge->uart_rx_thread);
        furi_thread_free(bridge->uart_rx_thread);
        bridge->uart_rx_thread = NULL;
    }

    if(bridge->switched_interface && bridge->previous_interface) {
        furi_hal_usb_set_config(bridge->previous_interface, NULL);
    }

    if(bridge->tx_sem) {
        furi_semaphore_free(bridge->tx_sem);
    }
    if(bridge->uart_rx_stream) {
        furi_stream_buffer_free(bridge->uart_rx_stream);
    }
    free(bridge);
}

void flippergotchi_uart_bridge_get_stats(
    const FlipperGotchiUartBridge* bridge,
    FlipperGotchiUartBridgeStats* stats) {
    if(!stats) return;
    if(!bridge) {
        memset(stats, 0, sizeof(*stats));
        return;
    }
    stats->baud = bridge->baud;
    stats->tx_bytes = bridge->tx_bytes;
    stats->rx_bytes = bridge->rx_bytes;
    stats->connected = bridge->connected;
}
