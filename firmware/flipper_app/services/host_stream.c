#include "host_stream.h"

#include <furi_hal.h>
#include <furi_hal_usb.h>
#include <furi_hal_usb_cdc.h>

#include <furi/core/semaphore.h>
#include <string.h>

#define FLIPPERGOTCHI_HOST_STREAM_IFACE (1U)
/* furi_hal_cdc_send() forwards straight to a USB IN endpoint whose max packet
   is 64 bytes. Larger writes are silently truncated, so every NDJSON line must
   be split into endpoint-sized packets. */
#define FLIPPERGOTCHI_HOST_STREAM_CHUNK_SIZE (64U)
#define FLIPPERGOTCHI_HOST_STREAM_TX_TIMEOUT_MS (50U)

struct FlipperGotchiHostStream {
    FuriHalUsbInterface* previous_interface;
    bool switched_interface;
    bool connected;
    FuriMutex* mutex;
    FuriSemaphore* tx_done;
    CdcCallbacks callbacks;
};

static void flippergotchi_host_stream_set_state(
    FlipperGotchiHostStream* stream,
    bool connected) {
    if(!stream || !stream->mutex) return;

    furi_mutex_acquire(stream->mutex, FuriWaitForever);
    stream->connected = connected;
    furi_mutex_release(stream->mutex);
}

static void flippergotchi_host_stream_state_callback(void* context, CdcState state) {
    FlipperGotchiHostStream* stream = context;
    flippergotchi_host_stream_set_state(stream, state == CdcStateConnected);
}

/* The TX callback is the only reliable "endpoint free again" signal. USB CDC
   writes are non-blocking and a write issued while the previous packet is
   still in flight is dropped, so chunked sends must wait for this callback. */
static void flippergotchi_host_stream_tx_callback(void* context) {
    FlipperGotchiHostStream* stream = context;
    if(stream && stream->tx_done) {
        furi_semaphore_release(stream->tx_done);
    }
}

FlipperGotchiHostStream* flippergotchi_host_stream_alloc(void) {
    FlipperGotchiHostStream* stream = malloc(sizeof(FlipperGotchiHostStream));
    if(!stream) return NULL;

    memset(stream, 0, sizeof(*stream));
    stream->mutex = furi_mutex_alloc(FuriMutexTypeNormal);
    if(!stream->mutex) {
        free(stream);
        return NULL;
    }
    /* One token means the endpoint is free before the first packet. */
    stream->tx_done = furi_semaphore_alloc(1, 1);
    if(!stream->tx_done) {
        furi_mutex_free(stream->mutex);
        free(stream);
        return NULL;
    }

    stream->previous_interface = furi_hal_usb_get_config();
    if(stream->previous_interface != &usb_cdc_dual) {
        stream->switched_interface = furi_hal_usb_set_config(&usb_cdc_dual, NULL);
        if(stream->switched_interface) {
            furi_delay_ms(100);
        }
    }

    memset(&stream->callbacks, 0, sizeof(stream->callbacks));
    stream->callbacks.state_callback = flippergotchi_host_stream_state_callback;
    stream->callbacks.tx_ep_callback = flippergotchi_host_stream_tx_callback;
    furi_hal_cdc_set_callbacks(FLIPPERGOTCHI_HOST_STREAM_IFACE, &stream->callbacks, stream);

    return stream;
}

void flippergotchi_host_stream_free(FlipperGotchiHostStream* stream) {
    if(!stream) return;

    furi_hal_cdc_set_callbacks(FLIPPERGOTCHI_HOST_STREAM_IFACE, NULL, NULL);
    if(stream->switched_interface && stream->previous_interface) {
        furi_hal_usb_set_config(stream->previous_interface, NULL);
    }
    if(stream->tx_done) {
        furi_semaphore_free(stream->tx_done);
    }
    if(stream->mutex) {
        furi_mutex_free(stream->mutex);
    }
    free(stream);
}

bool flippergotchi_host_stream_ready(const FlipperGotchiHostStream* stream) {
    if(!stream || !stream->mutex) return false;

    bool ready = false;
    furi_mutex_acquire(stream->mutex, FuriWaitForever);
    ready = stream->connected;
    furi_mutex_release(stream->mutex);
    return ready;
}

bool flippergotchi_host_stream_send_line(FlipperGotchiHostStream* stream, const char* line) {
    if(!stream || !stream->mutex || !stream->tx_done || !line) return false;

    size_t len = strlen(line);
    if(len == 0) return false;

    /* Keep the whole line inside one critical section so two producers cannot
       interleave packets from different records on the same CDC endpoint. */
    furi_mutex_acquire(stream->mutex, FuriWaitForever);
    bool connected = stream->connected;
    bool sent = false;

    if(connected) {
        size_t offset = 0;
        sent = true;
        while(offset < len) {
            size_t chunk = len - offset;
            if(chunk > FLIPPERGOTCHI_HOST_STREAM_CHUNK_SIZE) {
                chunk = FLIPPERGOTCHI_HOST_STREAM_CHUNK_SIZE;
            }
            if(furi_semaphore_acquire(stream->tx_done, FLIPPERGOTCHI_HOST_STREAM_TX_TIMEOUT_MS) !=
               FuriStatusOk) {
                sent = false;
                break;
            }
            furi_hal_cdc_send(
                FLIPPERGOTCHI_HOST_STREAM_IFACE, (uint8_t*)line + offset, (uint16_t)chunk);
            offset += chunk;
        }

        if(sent && line[len - 1] != '\n') {
            uint8_t newline = '\n';
            if(furi_semaphore_acquire(
                   stream->tx_done, FLIPPERGOTCHI_HOST_STREAM_TX_TIMEOUT_MS) == FuriStatusOk) {
                furi_hal_cdc_send(FLIPPERGOTCHI_HOST_STREAM_IFACE, &newline, 1);
            } else {
                sent = false;
            }
        }
    }

    furi_mutex_release(stream->mutex);
    return sent;
}
