#pragma once

#include <stdbool.h>
#include <stdint.h>
#include <storage/storage.h>

#include "host_stream.h"

/** Stream one SD file over USB CDC using framed, checksummed records.
 *
 * `offset` resumes a file transfer at an absolute byte offset. The firmware
 * emits a v2 HELLO/BEGIN frame, CRC-checks the skipped prefix, and labels each
 * DATA frame with its absolute byte offset.
 */
bool flippergotchi_file_stream_send(
    Storage* storage,
    FlipperGotchiHostStream* stream,
    const char* path,
    uint32_t offset);
