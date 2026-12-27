#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <storage/storage.h>

/**
 * Escape a string for embedding inside a JSON string literal.
 *
 * - `"` and `\` are backslash-escaped
 * - printable ASCII is copied verbatim
 * - anything else (control characters, non-ASCII bytes) becomes `_`, so a
 *   single telemetry record always stays on one line and stays parseable
 *
 * The output is always NUL-terminated and never overflows `dest_size`.
 */
void flippergotchi_json_escape(char* dest, size_t dest_size, const char* src);

/**
 * Trim leading/trailing spaces, tabs, CR and LF in place.
 */
void flippergotchi_str_trim(char* text);

/** Parse "1", "true", or "yes" as true. */
bool flippergotchi_str_parse_bool(const char* value);

typedef void (*FlipperGotchiKvCallback)(void* context, const char* key, const char* value);

/**
 * Shared key=value SD config file loader. Skips blank lines and `#` comments,
 * trims keys and values, and handles a final line with or without trailing LF.
 */
bool flippergotchi_kv_file_load(
    Storage* storage,
    const char* path,
    FlipperGotchiKvCallback callback,
    void* context);

/**
 * Shared SD config file writer: ensures apps_data/flippergotchi exists,
 * creates/overwrites `path`, writes `data[0..len)`, syncs, and closes.
 */
bool flippergotchi_kv_file_save(
    Storage* storage,
    const char* path,
    const char* data,
    size_t len);
