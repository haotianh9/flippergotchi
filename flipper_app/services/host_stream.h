#pragma once

#include <furi.h>

typedef struct FlipperGotchiHostStream FlipperGotchiHostStream;

FlipperGotchiHostStream* flippergotchi_host_stream_alloc(void);

void flippergotchi_host_stream_free(FlipperGotchiHostStream* stream);

bool flippergotchi_host_stream_ready(const FlipperGotchiHostStream* stream);

bool flippergotchi_host_stream_send_line(FlipperGotchiHostStream* stream, const char* line);
