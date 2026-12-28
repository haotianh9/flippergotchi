#include "uart_link.h"

#include <furi_hal_serial.h>
#include <furi_hal_serial_control.h>

typedef enum {
    FlipperGotchiUartWorkerEventStop = (1 << 0),
    FlipperGotchiUartWorkerEventRx = (1 << 1),
} FlipperGotchiUartWorkerEvent;

#define FLIPPERGOTCHI_UART_WORKER_EVENTS \
    (FlipperGotchiUartWorkerEventStop | FlipperGotchiUartWorkerEventRx)

struct FlipperGotchiUartLink {
    FuriThread* worker_thread;
    FuriStreamBuffer* rx_stream;
    FuriHalSerialHandle* serial_handle;
    uint8_t rx_buf[FLIPPERGOTCHI_UART_RX_CHUNK_MAX];
    FlipperGotchiUartRxCallback rx_callback;
    void* rx_context;
    volatile uint32_t rx_bytes;
    volatile uint32_t rx_dropped;
    /* IRQ writes rx_queued_bytes; the worker removes from it. The other
       counters are written only by the worker or only by the IRQ, so a 32-bit
       aligned read is sufficient for diagnostics. */
    volatile uint32_t rx_queued_bytes;
    volatile uint32_t rx_queue_high_watermark;
    volatile uint32_t rx_consumed_bytes;
    volatile uint32_t rx_callbacks;
    volatile uint32_t rx_max_chunk;
};

static void flippergotchi_uart_link_on_irq(
    FuriHalSerialHandle* handle,
    FuriHalSerialRxEvent event,
    void* context) {
    FlipperGotchiUartLink* uart = context;
    if(!uart || !uart->rx_stream) return;

    if(event & FuriHalSerialRxEventData) {
        uint32_t pushed = 0;
        bool received_any = false;
        while(furi_hal_serial_async_rx_available(handle)) {
            uint8_t data = furi_hal_serial_async_rx(handle);
            received_any = true;
            uart->rx_bytes++;
            /* Non-blocking send: a full stream buffer means the RX worker is not
               keeping up, which is a real overflow. Count the drop instead of
               silently losing the byte. */
            if(furi_stream_buffer_send(uart->rx_stream, &data, 1, 0) != 1) {
                uart->rx_dropped++;
            } else {
                pushed++;
            }
        }
        if(pushed > 0U) {
            uint32_t queued =
                __atomic_fetch_add(&uart->rx_queued_bytes, pushed, __ATOMIC_RELAXED) + pushed;
            if(queued > uart->rx_queue_high_watermark) {
                uart->rx_queue_high_watermark = queued;
            }
        }
        if(received_any && uart->worker_thread) {
            furi_thread_flags_set(
                furi_thread_get_id(uart->worker_thread), FlipperGotchiUartWorkerEventRx);
        }
    }
}

static int32_t flippergotchi_uart_link_worker(void* context) {
    FlipperGotchiUartLink* uart = context;

    while(true) {
        uint32_t events = furi_thread_flags_wait(
            FLIPPERGOTCHI_UART_WORKER_EVENTS, FuriFlagWaitAny, FuriWaitForever);
        furi_check((events & FuriFlagError) == 0);

        if(events & FlipperGotchiUartWorkerEventStop) break;

        if(events & FlipperGotchiUartWorkerEventRx) {
            size_t len = 0;
            do {
                len = furi_stream_buffer_receive(
                    uart->rx_stream, uart->rx_buf, sizeof(uart->rx_buf), 0);
                if(len > 0) {
                    __atomic_fetch_sub(&uart->rx_queued_bytes, (uint32_t)len, __ATOMIC_RELAXED);
                    uart->rx_consumed_bytes += (uint32_t)len;
                    uart->rx_callbacks++;
                    if(len > uart->rx_max_chunk) {
                        uart->rx_max_chunk = len;
                    }
                }
                if(len > 0 && uart->rx_callback) {
                    uart->rx_callback(uart->rx_buf, len, uart->rx_context);
                }
            } while(len > 0);
        }
    }

    return 0;
}

FlipperGotchiUartLink*
    flippergotchi_uart_link_alloc(FuriHalSerialId serial_id, uint32_t baudrate) {
    FlipperGotchiUartLink* uart = malloc(sizeof(FlipperGotchiUartLink));
    if(!uart) return NULL;

    uart->rx_callback = NULL;
    uart->rx_context = NULL;
    uart->serial_handle = NULL;
    uart->rx_bytes = 0;
    uart->rx_dropped = 0;
    uart->rx_queued_bytes = 0;
    uart->rx_queue_high_watermark = 0;
    uart->rx_consumed_bytes = 0;
    uart->rx_callbacks = 0;
    uart->rx_max_chunk = 0;
    uart->rx_stream = furi_stream_buffer_alloc(FLIPPERGOTCHI_UART_STREAM_SIZE, 1);
    uart->worker_thread = furi_thread_alloc();

    if(!uart->rx_stream || !uart->worker_thread) {
        flippergotchi_uart_link_free(uart);
        return NULL;
    }

    furi_thread_set_name(uart->worker_thread, "FgUartRx");
    /* RX callback splits raw-frame and line-parser frames (noinline) so peak
       stack stays well under 3 kB; 4 kB leaves >1 kB headroom. */
    furi_thread_set_stack_size(uart->worker_thread, 4096);
    furi_thread_set_context(uart->worker_thread, uart);
    furi_thread_set_callback(uart->worker_thread, flippergotchi_uart_link_worker);
    furi_thread_start(uart->worker_thread);

    uart->serial_handle = furi_hal_serial_control_acquire(serial_id);
    if(!uart->serial_handle) {
        flippergotchi_uart_link_free(uart);
        return NULL;
    }

    furi_hal_serial_init(uart->serial_handle, baudrate);
    furi_hal_serial_async_rx_start(
        uart->serial_handle, flippergotchi_uart_link_on_irq, uart, false);

    return uart;
}

void flippergotchi_uart_link_free(FlipperGotchiUartLink* uart) {
    if(!uart) return;

    if(uart->serial_handle) {
        furi_hal_serial_async_rx_stop(uart->serial_handle);
        furi_hal_serial_deinit(uart->serial_handle);
        furi_hal_serial_control_release(uart->serial_handle);
    }

    if(uart->worker_thread) {
        furi_thread_flags_set(
            furi_thread_get_id(uart->worker_thread), FlipperGotchiUartWorkerEventStop);
        furi_thread_join(uart->worker_thread);
        furi_thread_free(uart->worker_thread);
    }

    if(uart->rx_stream) {
        furi_stream_buffer_free(uart->rx_stream);
    }

    free(uart);
}

void flippergotchi_uart_link_set_rx_callback(
    FlipperGotchiUartLink* uart,
    FlipperGotchiUartRxCallback callback,
    void* context) {
    furi_assert(uart);
    uart->rx_callback = callback;
    uart->rx_context = context;
}

bool flippergotchi_uart_link_tx(FlipperGotchiUartLink* uart, const uint8_t* data, size_t len) {
    if(!uart || !uart->serial_handle || !data || len == 0) return false;

    furi_hal_serial_tx(uart->serial_handle, data, len);
    furi_hal_serial_tx_wait_complete(uart->serial_handle);
    return true;
}

bool flippergotchi_uart_link_tx_line(FlipperGotchiUartLink* uart, const char* line) {
    if(!line) return false;

    if(!flippergotchi_uart_link_tx(uart, (const uint8_t*)line, strlen(line))) return false;
    // Marauder's companion app sends LF only; matching that transport avoids
    // subtle CLI behavior differences on the ESP32 side.
    return flippergotchi_uart_link_tx(uart, (const uint8_t*)"\n", 1);
}

void flippergotchi_uart_link_get_stats(
    FlipperGotchiUartLink* uart,
    FlipperGotchiUartStats* stats) {
    if(!uart || !stats) return;
    stats->rx_bytes = uart->rx_bytes;
    stats->rx_dropped = uart->rx_dropped;
    stats->rx_consumed_bytes = uart->rx_consumed_bytes;
    stats->rx_callbacks = uart->rx_callbacks;
    stats->rx_max_chunk = uart->rx_max_chunk;
    stats->rx_queue_high_watermark = uart->rx_queue_high_watermark;
}

void flippergotchi_uart_link_reset_stats(FlipperGotchiUartLink* uart) {
    if(!uart) return;
    uart->rx_bytes = 0;
    uart->rx_dropped = 0;
    uart->rx_consumed_bytes = 0;
    uart->rx_callbacks = 0;
    uart->rx_max_chunk = 0;
    /* The live backlog is not cleared; a reset must not hide queued bytes. */
    uart->rx_queue_high_watermark = __atomic_load_n(&uart->rx_queued_bytes, __ATOMIC_RELAXED);
}
