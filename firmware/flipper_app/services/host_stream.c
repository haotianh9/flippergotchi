#include "host_stream.h"

#include <furi_hal.h>
#include <furi_hal_usb.h>
#include <furi_hal_usb_cdc.h>

#include <string.h>

#define FLIPPERGOTCHI_HOST_STREAM_IFACE (1U)
/* furi_hal_cdc_send() forwards straight to a USB IN endpoint whose max packet
   is 64 bytes. Larger writes are silently truncated, so every NDJSON line must
   be split into endpoint-sized packets. */
/* Stay one byte below the 64-byte endpoint packet so a full packet never
   needs a separate zero-length termination packet. */
#define FLIPPERGOTCHI_HOST_STREAM_CHUNK_SIZE (63U)
/* Larger than any JSON scratch buffer in the Flipper app (2048 bytes). */
#define FLIPPERGOTCHI_HOST_STREAM_LINE_MAX (2048U)

struct FlipperGotchiHostStream {
    FuriHalUsbInterface* previous_interface;
    bool switched_interface;
    bool connected;
    FuriMutex* mutex;
    /* One in-flight line. The TX callback emits the next chunk, so the caller
       never waits on USB and its scratch buffer cannot be overwritten mid-send. */
    bool tx_active;
    size_t tx_len;
    size_t tx_offset;
    char* tx_line;
    CdcCallbacks callbacks;
};

static void flippergotchi_host_stream_set_state(
    FlipperGotchiHostStream* stream,
    bool connected) {
    if(!stream || !stream->mutex) return;

    furi_mutex_acquire(stream->mutex, FuriWaitForever);
    stream->connected = connected;
    if(!connected) {
        /* A disconnect can strand an in-flight line because no TX callback
           will follow. Drop it and release the scratch buffer until reconnect. */
        stream->tx_active = false;
        stream->tx_len = 0;
        stream->tx_offset = 0;
        free(stream->tx_line);
        stream->tx_line = NULL;
    }
    furi_mutex_release(stream->mutex);
}

static void flippergotchi_host_stream_state_callback(void* context, CdcState state) {
    FlipperGotchiHostStream* stream = context;
    flippergotchi_host_stream_set_state(stream, state == CdcStateConnected);
}

/* Emit the next 64-byte chunk of the in-flight line. Called both by the sender
   and by the CDC TX completion callback, always under the stream mutex. */
static void flippergotchi_host_stream_send_next_chunk(FlipperGotchiHostStream* stream) {
    if(!stream || !stream->mutex) return;

    furi_mutex_acquire(stream->mutex, FuriWaitForever);
    if(stream->tx_active && stream->tx_line && stream->tx_offset < stream->tx_len) {
        size_t offset = stream->tx_offset;
        size_t chunk = stream->tx_len - offset;
        if(chunk > FLIPPERGOTCHI_HOST_STREAM_CHUNK_SIZE) {
            chunk = FLIPPERGOTCHI_HOST_STREAM_CHUNK_SIZE;
        }
        stream->tx_offset = offset + chunk;
        furi_hal_cdc_send(
            FLIPPERGOTCHI_HOST_STREAM_IFACE,
            (uint8_t*)stream->tx_line + offset,
            (uint16_t)chunk);
    } else {
        stream->tx_active = false;
    }
    furi_mutex_release(stream->mutex);
}

static void flippergotchi_host_stream_tx_callback(void* context) {
    flippergotchi_host_stream_send_next_chunk(context);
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
    if(stream->mutex) {
        furi_mutex_free(stream->mutex);
    }
    free(stream->tx_line);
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
    if(!stream || !stream->mutex || !line) return false;

    size_t len = strlen(line);
    if(len == 0) return false;
    if(len >= FLIPPERGOTCHI_HOST_STREAM_LINE_MAX - 1U) {
        len = FLIPPERGOTCHI_HOST_STREAM_LINE_MAX - 2U;
    }

    bool start_send = false;
    furi_mutex_acquire(stream->mutex, FuriWaitForever);
    if(stream->connected && !stream->tx_active) {
        if(!stream->tx_line) {
            stream->tx_line = malloc(FLIPPERGOTCHI_HOST_STREAM_LINE_MAX);
        }
        if(stream->tx_line) {
            memcpy(stream->tx_line, line, len);
            if(stream->tx_line[len - 1] != '\n') {
                stream->tx_line[len++] = '\n';
            }
            stream->tx_line[len] = '\0';
            stream->tx_len = len;
            stream->tx_offset = 0;
            stream->tx_active = true;
            start_send = true;
        }
    }
    furi_mutex_release(stream->mutex);

    if(!start_send) return false;

    /* First packet goes out after the mutex is released so the TX callback can
       safely take the lock when the endpoint becomes free again. */
    flippergotchi_host_stream_send_next_chunk(stream);
    return true;
}

bool flippergotchi_host_stream_send_line_wait(
    FlipperGotchiHostStream* stream,
    const char* line,
    uint32_t timeout_ms) {
    uint32_t started = furi_get_tick();
    while(!flippergotchi_host_stream_send_line(stream, line)) {
        if(!flippergotchi_host_stream_ready(stream)) return false;
        if((uint32_t)(furi_get_tick() - started) >= timeout_ms) return false;
        furi_delay_ms(2);
    }
    return true;
}
