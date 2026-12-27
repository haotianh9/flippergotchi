#include "file_stream.h"

#include "app_config.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#define FLIPPERGOTCHI_FILE_STREAM_PROTOCOL "fgc-file-v2"
#define FLIPPERGOTCHI_FILE_STREAM_CHUNK (128U)
#define FLIPPERGOTCHI_FILE_STREAM_PATH_MAX (160U)
#define FLIPPERGOTCHI_FILE_STREAM_LINE_MAX (320U)
#define FLIPPERGOTCHI_FILE_STREAM_SEND_TIMEOUT_MS (5000U)

static const char base64_alphabet[] =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static size_t flippergotchi_file_stream_base64_encode(
    const uint8_t* input,
    size_t length,
    char* output) {
    size_t out = 0;
    for(size_t i = 0; i < length; i += 3) {
        uint32_t word = (uint32_t)input[i] << 16;
        size_t remaining = length - i;
        if(remaining > 1) word |= (uint32_t)input[i + 1] << 8;
        if(remaining > 2) word |= (uint32_t)input[i + 2];

        output[out++] = base64_alphabet[(word >> 18) & 0x3fU];
        output[out++] = base64_alphabet[(word >> 12) & 0x3fU];
        output[out++] = remaining > 1 ? base64_alphabet[(word >> 6) & 0x3fU] : '=';
        output[out++] = remaining > 2 ? base64_alphabet[word & 0x3fU] : '=';
    }
    output[out] = '\0';
    return out;
}

/* Keep the raw CRC32 state across every read. The previous implementation
 * XORed 0xffffffff on each update, which silently broke CRC verification for
 * any file larger than one chunk. */
static uint32_t flippergotchi_file_stream_crc32_update(
    uint32_t state,
    const uint8_t* data,
    size_t length) {
    for(size_t i = 0; i < length; i++) {
        state ^= data[i];
        for(uint8_t bit = 0; bit < 8; bit++) {
            uint32_t mask = (uint32_t)(0U - (state & 1U));
            state = (state >> 1) ^ (0xedb88320U & mask);
        }
    }
    return state;
}

static uint32_t flippergotchi_file_stream_crc32_final(uint32_t state) {
    return state ^ 0xffffffffU;
}

static bool flippergotchi_file_stream_valid_path(const char* path) {
    if(!path || strncmp(path, "/ext/", 5) != 0) return false;
    size_t length = strlen(path);
    if(length == 0 || length >= FLIPPERGOTCHI_FILE_STREAM_PATH_MAX) return false;
    for(size_t i = 0; i < length; i++) {
        unsigned char c = (unsigned char)path[i];
        if(c <= 0x20U || c == '@' || c == '\\') return false;
    }
    return true;
}

#if FLIPPERGOTCHI_PUBLIC_RELEASE
#define FS_DBG(storage, ...) ((void)0)
#else
static void flippergotchi_file_stream_debug(Storage* storage, const char* format, ...) {
    File* file = storage_file_alloc(storage);
    if(!file) return;
    if(storage_file_open(
           file,
           "/ext/apps_data/flippergotchi/stream_debug.txt",
           FSAM_WRITE,
           FSOM_OPEN_APPEND)) {
        char line[192];
        va_list args;
        va_start(args, format);
        vsnprintf(line, sizeof(line), format, args);
        va_end(args);
        storage_file_write(file, line, strlen(line));
        storage_file_close(file);
    }
    storage_file_free(file);
}
#define FS_DBG(...) flippergotchi_file_stream_debug(__VA_ARGS__)
#endif

static bool flippergotchi_file_stream_error(
    FlipperGotchiHostStream* stream,
    const char* path,
    const char* code) {
    char line[FLIPPERGOTCHI_FILE_STREAM_LINE_MAX];
    snprintf(line, sizeof(line), "@FGC:FILE ERROR path=%s code=%s", path ? path : "unknown", code);
    return flippergotchi_host_stream_send_line_wait(
        stream, line, FLIPPERGOTCHI_FILE_STREAM_SEND_TIMEOUT_MS);
}

bool flippergotchi_file_stream_send(
    Storage* storage,
    FlipperGotchiHostStream* stream,
    const char* path,
    uint32_t offset) {
    if(!storage || !stream) return false;
    if(!flippergotchi_host_stream_ready(stream)) return false;
    if(!flippergotchi_file_stream_valid_path(path)) {
        return flippergotchi_file_stream_error(stream, path, "BAD_PATH");
    }

    char line[FLIPPERGOTCHI_FILE_STREAM_LINE_MAX];
    snprintf(
        line,
        sizeof(line),
        "@FGC:FILE HELLO version=%s",
        FLIPPERGOTCHI_FILE_STREAM_PROTOCOL);
    if(!flippergotchi_host_stream_send_line_wait(
           stream, line, FLIPPERGOTCHI_FILE_STREAM_SEND_TIMEOUT_MS)) {
        FS_DBG(storage, "stream: HELLO send failed\n");
        return false;
    }

    File* file = storage_file_alloc(storage);
    if(!file) {
        return flippergotchi_file_stream_error(stream, path, "NO_FILE_OBJECT");
    }
    if(!storage_file_open(file, path, FSAM_READ, FSOM_OPEN_EXISTING)) {
        storage_file_free(file);
        return flippergotchi_file_stream_error(stream, path, "OPEN_FAILED");
    }

    const char* err_code = NULL;
    uint32_t expected_bytes = (uint32_t)storage_file_size(file);
    uint32_t crc_state = 0xffffffffU;
    uint8_t raw[FLIPPERGOTCHI_FILE_STREAM_CHUNK];
    uint32_t total = offset;
    bool ok = false;

    if(offset > expected_bytes) {
        err_code = "BAD_OFFSET";
        goto done;
    }

    /* CRC the skipped prefix so the host can prove its partial copy matches
     * this exact device file before treating DATA offsets as a resume. */
    uint32_t remaining_prefix = offset;
    while(remaining_prefix > 0) {
        size_t wanted = remaining_prefix < sizeof(raw) ? (size_t)remaining_prefix : sizeof(raw);
        size_t got = storage_file_read(file, raw, wanted);
        if(got == 0 || got > wanted) {
            err_code = "PREFIX_READ_FAILED";
            goto done;
        }
        crc_state = flippergotchi_file_stream_crc32_update(crc_state, raw, got);
        remaining_prefix -= (uint32_t)got;
    }
    if(!storage_file_seek(file, offset, true)) {
        err_code = "SEEK_FAILED";
        goto done;
    }

    snprintf(
        line,
        sizeof(line),
        "@FGC:FILE BEGIN path=%s bytes=%lu crc32=ieee version=%s offset=%lu prefix_crc32=%08lx",
        path,
        (unsigned long)expected_bytes,
        FLIPPERGOTCHI_FILE_STREAM_PROTOCOL,
        (unsigned long)offset,
        (unsigned long)flippergotchi_file_stream_crc32_final(crc_state));
    if(!flippergotchi_host_stream_send_line_wait(
           stream, line, FLIPPERGOTCHI_FILE_STREAM_SEND_TIMEOUT_MS)) {
        FS_DBG(storage, "stream: BEGIN send failed\n");
        goto done;
    }

    char encoded[((FLIPPERGOTCHI_FILE_STREAM_CHUNK + 2) / 3) * 4 + 1];
    ok = true;
    while(total < expected_bytes) {
        size_t wanted = expected_bytes - total;
        if(wanted > sizeof(raw)) wanted = sizeof(raw);
        size_t got = storage_file_read(file, raw, wanted);
        if(got == 0) {
            FS_DBG(storage, "stream: read failed at %lu/%lu\n", (unsigned long)total, (unsigned long)expected_bytes);
            ok = false;
            break;
        }

        uint32_t frame_offset = total;
        crc_state = flippergotchi_file_stream_crc32_update(crc_state, raw, got);
        total += (uint32_t)got;
        flippergotchi_file_stream_base64_encode(raw, got, encoded);
        snprintf(line, sizeof(line), "@FGC:FILE DATA %lu %s", (unsigned long)frame_offset, encoded);
        if(!flippergotchi_host_stream_send_line_wait(
               stream, line, FLIPPERGOTCHI_FILE_STREAM_SEND_TIMEOUT_MS)) {
            FS_DBG(storage, "stream: DATA send failed at %lu/%lu\n", (unsigned long)total, (unsigned long)expected_bytes);
            ok = false;
            break;
        }
        /* Give the CDC TX callback and the host reader time to drain this
         * line before the next frame is queued. */
        furi_delay_ms(10);
    }

    if(!ok || total != expected_bytes) {
        err_code = "READ_FAILED";
    }

done:
    storage_file_close(file);
    storage_file_free(file);

    if(err_code) return flippergotchi_file_stream_error(stream, path, err_code);
    if(!ok) return false;

    snprintf(
        line,
        sizeof(line),
        "@FGC:FILE END path=%s bytes=%lu crc32=%08lx status=ok",
        path,
        (unsigned long)total,
        (unsigned long)flippergotchi_file_stream_crc32_final(crc_state));
    bool end_sent = flippergotchi_host_stream_send_line_wait(
        stream, line, FLIPPERGOTCHI_FILE_STREAM_SEND_TIMEOUT_MS);
    if(!end_sent) FS_DBG(storage, "stream: END send failed\n");
    return end_sent;
}
