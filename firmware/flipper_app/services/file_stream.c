#include "file_stream.h"

#include <stdio.h>
#include <string.h>

#define FLIPPERGOTCHI_FILE_STREAM_CHUNK (192U)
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

static uint32_t flippergotchi_file_stream_crc32_update(
    uint32_t crc,
    const uint8_t* data,
    size_t length) {
    crc ^= 0xffffffffU;
    for(size_t i = 0; i < length; i++) {
        crc ^= data[i];
        for(uint8_t bit = 0; bit < 8; bit++) {
            uint32_t mask = (uint32_t)(0U - (crc & 1U));
            crc = (crc >> 1) ^ (0xedb88320U & mask);
        }
    }
    return crc ^ 0xffffffffU;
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
    const char* path) {
    if(!storage || !stream) return false;
    if(!flippergotchi_host_stream_ready(stream)) return false;
    if(!flippergotchi_file_stream_valid_path(path)) {
        return flippergotchi_file_stream_error(stream, path, "BAD_PATH");
    }

    File* file = storage_file_alloc(storage);
    if(!file) {
        return flippergotchi_file_stream_error(stream, path, "NO_FILE_OBJECT");
    }
    if(!storage_file_open(file, path, FSAM_READ, FSOM_OPEN_EXISTING)) {
        storage_file_free(file);
        return flippergotchi_file_stream_error(stream, path, "OPEN_FAILED");
    }

    uint32_t expected_bytes = (uint32_t)storage_file_size(file);
    uint32_t crc = 0;
    char line[FLIPPERGOTCHI_FILE_STREAM_LINE_MAX];
    snprintf(
        line,
        sizeof(line),
        "@FGC:FILE BEGIN path=%s bytes=%lu crc32=ieee",
        path,
        (unsigned long)expected_bytes);
    if(!flippergotchi_host_stream_send_line_wait(
           stream, line, FLIPPERGOTCHI_FILE_STREAM_SEND_TIMEOUT_MS)) {
        storage_file_close(file);
        storage_file_free(file);
        return false;
    }

    uint8_t raw[FLIPPERGOTCHI_FILE_STREAM_CHUNK];
    char encoded[((FLIPPERGOTCHI_FILE_STREAM_CHUNK + 2) / 3) * 4 + 1];
    uint32_t total = 0;
    uint32_t sequence = 0;
    bool ok = true;

    while(total < expected_bytes) {
        size_t wanted = expected_bytes - total;
        if(wanted > sizeof(raw)) wanted = sizeof(raw);
        size_t got = storage_file_read(file, raw, wanted);
        if(got == 0) {
            ok = false;
            break;
        }

        crc = flippergotchi_file_stream_crc32_update(crc, raw, got);
        total += (uint32_t)got;
        flippergotchi_file_stream_base64_encode(raw, got, encoded);
        snprintf(line, sizeof(line), "@FGC:FILE DATA %lu %s", (unsigned long)sequence++, encoded);
        if(!flippergotchi_host_stream_send_line_wait(
               stream, line, FLIPPERGOTCHI_FILE_STREAM_SEND_TIMEOUT_MS)) {
            ok = false;
            break;
        }
    }

    storage_file_close(file);
    storage_file_free(file);

    if(!ok || total != expected_bytes) {
        return flippergotchi_file_stream_error(stream, path, "READ_FAILED");
    }

    snprintf(
        line,
        sizeof(line),
        "@FGC:FILE END path=%s bytes=%lu crc32=%08lx status=ok",
        path,
        (unsigned long)total,
        (unsigned long)crc);
    return flippergotchi_host_stream_send_line_wait(
        stream, line, FLIPPERGOTCHI_FILE_STREAM_SEND_TIMEOUT_MS);
}
