#pragma once

#include <stddef.h>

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
 *
 * Used by the two `key=value` config readers (`active_targets.txt` and the
 * router speed-test config). It exists once so the two parsers cannot disagree
 * about what a "trimmed" line is.
 */
void flippergotchi_str_trim(char* text);
