#pragma once

#include <furi.h>
#include <stdint.h>

typedef struct FlipperGotchiUartBridge FlipperGotchiUartBridge;

typedef struct {
    uint32_t baud;
    uint32_t tx_bytes;
    uint32_t rx_bytes;
    bool connected;
} FlipperGotchiUartBridgeStats;

FlipperGotchiUartBridge* flippergotchi_uart_bridge_alloc(uint32_t baud);

void flippergotchi_uart_bridge_free(FlipperGotchiUartBridge* bridge);

void flippergotchi_uart_bridge_get_stats(
    const FlipperGotchiUartBridge* bridge,
    FlipperGotchiUartBridgeStats* stats);
