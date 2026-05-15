#include "marauder_automation.h"
#include "app_config.h"

static const FlipperGotchiAutomationStage flippergotchi_default_sequence[] = {
    {.command = FLIPPERGOTCHI_AUTO_SCAN_COMMAND,
     .dwell_ms = FLIPPERGOTCHI_AUTO_SCAN_DWELL_MS,
     .capture_output = true},
    {.command = FLIPPERGOTCHI_STOP_COMMAND, .dwell_ms = 1000, .capture_output = true},
    {.command = FLIPPERGOTCHI_AUTO_SNIFF_COMMAND,
     .dwell_ms = FLIPPERGOTCHI_AUTO_SNIFF_DWELL_MS,
     .capture_output = true},
    {.command = FLIPPERGOTCHI_STOP_COMMAND, .dwell_ms = 500, .capture_output = true},
    {.command = FLIPPERGOTCHI_AUTO_SNIFF_COMMAND,
     .dwell_ms = FLIPPERGOTCHI_AUTO_SNIFF_DWELL_MS,
     .capture_output = true},
    {.command = FLIPPERGOTCHI_STOP_COMMAND, .dwell_ms = 500, .capture_output = true},
    {.command = FLIPPERGOTCHI_AUTO_SNIFF_COMMAND,
     .dwell_ms = FLIPPERGOTCHI_AUTO_SNIFF_DWELL_MS,
     .capture_output = true},
    {.command = FLIPPERGOTCHI_STOP_COMMAND, .dwell_ms = 500, .capture_output = true},
    {.command = FLIPPERGOTCHI_AUTO_SNIFF_COMMAND,
     .dwell_ms = FLIPPERGOTCHI_AUTO_SHORT_SNIFF_DWELL_MS,
     .capture_output = true},
    {.command = FLIPPERGOTCHI_STOP_COMMAND, .dwell_ms = 500, .capture_output = true},
};

bool flippergotchi_automation_is_enabled(void) {
    return true;
}

uint32_t flippergotchi_automation_channel_settle_ms(void) {
    return FLIPPERGOTCHI_CHANNEL_SETTLE_MS;
}

const FlipperGotchiAutomationStage*
    flippergotchi_automation_default_sequence(size_t* stage_count) {
    if(stage_count) {
        *stage_count = COUNT_OF(flippergotchi_default_sequence);
    }

    return flippergotchi_default_sequence;
}

const char* flippergotchi_automation_default_sniff_command(void) {
    return FLIPPERGOTCHI_AUTO_SNIFF_COMMAND;
}
