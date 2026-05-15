#include "marauder_automation.h"

static const FlipperGotchiAutomationStage flippergotchi_default_sequence[] = {
    {.command = "scanall", .dwell_ms = 15000, .capture_output = true},
    {.command = "stopscan", .dwell_ms = 1000, .capture_output = true},
    {.command = "sniffbeacon", .dwell_ms = 5000, .capture_output = true},
    {.command = "stopscan", .dwell_ms = 500, .capture_output = true},
    {.command = "sniffbeacon", .dwell_ms = 5000, .capture_output = true},
    {.command = "stopscan", .dwell_ms = 500, .capture_output = true},
    {.command = "sniffbeacon", .dwell_ms = 5000, .capture_output = true},
    {.command = "stopscan", .dwell_ms = 500, .capture_output = true},
    {.command = "sniffbeacon", .dwell_ms = 3000, .capture_output = true},
    {.command = "stopscan", .dwell_ms = 500, .capture_output = true},
};

bool flippergotchi_automation_is_enabled(void) {
    return true;
}

uint32_t flippergotchi_automation_channel_settle_ms(void) {
    return 300;
}

const FlipperGotchiAutomationStage*
    flippergotchi_automation_default_sequence(size_t* stage_count) {
    if(stage_count) {
        *stage_count = COUNT_OF(flippergotchi_default_sequence);
    }

    return flippergotchi_default_sequence;
}

const char* flippergotchi_automation_default_sniff_command(void) {
    return "sniffbeacon";
}
