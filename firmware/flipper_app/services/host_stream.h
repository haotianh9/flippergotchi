#pragma once

#include <furi.h>

typedef struct FlipperGotchiHostStream FlipperGotchiHostStream;

FlipperGotchiHostStream* flippergotchi_host_stream_alloc(void);

void flippergotchi_host_stream_free(FlipperGotchiHostStream* stream);

bool flippergotchi_host_stream_ready(const FlipperGotchiHostStream* stream);

bool flippergotchi_host_stream_send_line(FlipperGotchiHostStream* stream, const char* line);

/** Send a line, retrying while the CDC endpoint is still draining. */
bool flippergotchi_host_stream_send_line_wait(
    FlipperGotchiHostStream* stream,
    const char* line,
    uint32_t timeout_ms);
