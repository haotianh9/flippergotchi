#pragma once

#include <stdbool.h>
#include <storage/storage.h>

#include "host_stream.h"

/** Stream one SD file over USB CDC using framed, checksummed records. */
bool flippergotchi_file_stream_send(
    Storage* storage,
    FlipperGotchiHostStream* stream,
    const char* path);
