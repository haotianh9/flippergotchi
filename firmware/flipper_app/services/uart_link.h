#pragma once

#include <furi.h>
#include <furi_hal.h>

#define FLIPPERGOTCHI_UART_RX_CHUNK_MAX (256)

typedef struct FlipperGotchiUartLink FlipperGotchiUartLink;

typedef void (*FlipperGotchiUartRxCallback)(
    const uint8_t* data,
    size_t len,
    void* context);

FlipperGotchiUartLink*
    flippergotchi_uart_link_alloc(FuriHalSerialId serial_id, uint32_t baudrate);

void flippergotchi_uart_link_free(FlipperGotchiUartLink* uart);

void flippergotchi_uart_link_set_rx_callback(
    FlipperGotchiUartLink* uart,
    FlipperGotchiUartRxCallback callback,
    void* context);

bool flippergotchi_uart_link_tx(FlipperGotchiUartLink* uart, const uint8_t* data, size_t len);

bool flippergotchi_uart_link_tx_line(FlipperGotchiUartLink* uart, const char* line);

/** Phase-1 health accounting: bytes received from the ESP32 and bytes dropped
 *  because the RX stream buffer was full (UART overflow). */
typedef struct {
    uint32_t rx_bytes;
    uint32_t rx_dropped;
} FlipperGotchiUartStats;

void flippergotchi_uart_link_get_stats(
    FlipperGotchiUartLink* uart,
    FlipperGotchiUartStats* stats);

void flippergotchi_uart_link_reset_stats(FlipperGotchiUartLink* uart);
