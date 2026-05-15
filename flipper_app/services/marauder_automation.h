#pragma once

#include <furi.h>

typedef struct {
    const char* command;
    uint32_t dwell_ms;
    bool capture_output;
} FlipperGotchiAutomationStage;

bool flippergotchi_automation_is_enabled(void);

uint32_t flippergotchi_automation_channel_settle_ms(void);

const FlipperGotchiAutomationStage*
    flippergotchi_automation_default_sequence(size_t* stage_count);

const char* flippergotchi_automation_default_sniff_command(void);
