#include "host_stream.h"

#include <furi_hal.h>
#include <furi_hal_usb.h>
#include <furi_hal_usb_cdc.h>

#include <string.h>

#define FLIPPERGOTCHI_HOST_STREAM_IFACE (1U)

struct FlipperGotchiHostStream {
    FuriHalUsbInterface* previous_interface;
    bool switched_interface;
    bool connected;
    bool dtr;
    FuriMutex* mutex;
    CdcCallbacks callbacks;
};

static void flippergotchi_host_stream_set_state(
    FlipperGotchiHostStream* stream,
    bool connected,
    bool keep_dtr) {
    if(!stream || !stream->mutex) return;

    furi_mutex_acquire(stream->mutex, FuriWaitForever);
    stream->connected = connected;
    if(!keep_dtr) stream->dtr = false;
    furi_mutex_release(stream->mutex);
}

static void flippergotchi_host_stream_state_callback(void* context, CdcState state) {
    FlipperGotchiHostStream* stream = context;
    flippergotchi_host_stream_set_state(stream, state == CdcStateConnected, false);
}

static void flippergotchi_host_stream_ctrl_line_callback(void* context, CdcCtrlLine ctrl_lines) {
    FlipperGotchiHostStream* stream = context;
    if(!stream || !stream->mutex) return;

    furi_mutex_acquire(stream->mutex, FuriWaitForever);
    stream->dtr = (ctrl_lines & CdcCtrlLineDTR) != 0;
    furi_mutex_release(stream->mutex);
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
    stream->callbacks.ctrl_line_callback = flippergotchi_host_stream_ctrl_line_callback;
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
    if(!stream || !line || !flippergotchi_host_stream_ready(stream)) return false;

    size_t len = strlen(line);
    if(len == 0) return false;

    furi_hal_cdc_send(FLIPPERGOTCHI_HOST_STREAM_IFACE, (uint8_t*)line, len);
    if(line[len - 1] != '\n') {
        uint8_t newline = '\n';
        furi_hal_cdc_send(FLIPPERGOTCHI_HOST_STREAM_IFACE, &newline, 1);
    }
    return true;
}
