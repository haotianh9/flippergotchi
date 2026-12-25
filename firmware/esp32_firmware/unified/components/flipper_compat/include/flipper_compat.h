/*
 * FlipperGotchi Radio OS — Receive-only FlipperGotchi UART compatibility adapter.
 *
 * Bridges fgcap / fgradio / fgsdr and passive Wi-Fi Marauder-compatible commands
 * onto the unified R2 radio_hal / wifi_rx / sdr_rx services without reboot.
 * Strictly receive-only: no Wi-Fi TX/deauth, no cellular TX.
 *
 * SPDX-License-Identifier: LicenseRef-MITNC-1.0
 */
#ifndef FG_UNIFIED_FLIPPER_COMPAT_H_
#define FG_UNIFIED_FLIPPER_COMPAT_H_

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    void (*write_bytes)(const void *data, size_t len, void *ctx);
    void (*write_str)(const char *s, void *ctx);
    bool (*poll_stop)(void *ctx); /* returns true if stopscan/fgradio stop arrived */
    void *ctx;
} flipper_compat_io_t;

void flipper_compat_init(const flipper_compat_io_t *io);

/* Returns true if the command line belonged to the Flipper compatibility surface. */
bool flipper_compat_handle_line(char *line);

/* Current logical radio mode name ("IDLE", "WIFI", or "SDR"). */
const char *flipper_compat_mode_name(void);

#ifdef __cplusplus
}
#endif

#endif /* FG_UNIFIED_FLIPPER_COMPAT_H_ */
