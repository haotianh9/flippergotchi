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
