#include "module_catalog.h"
#include "app_config.h"

#include <string.h>

static const FlipperGotchiModuleDescriptor flippergotchi_modules[] = {
    {
        .kind = FlipperGotchiModuleKindAutoAgent,
        .name = "Auto Agent",
        .short_name = "Auto",
        .strategy = "auto-dynamic",
        .command = "",
        .dwell_ms = 0,
        .active_rf = false,
        .runnable = true,
        .uses_scheduler = true,
        .writes_windows = true,
        .requires_allowlist = false,
    },
    {
        .kind = FlipperGotchiModuleKindApScan,
        .name = "AP Scan",
        .short_name = "APScan",
        .strategy = "scan-map",
        .command = FLIPPERGOTCHI_AP_SCAN_COMMAND,
        .dwell_ms = FLIPPERGOTCHI_AP_SCAN_DWELL_MS,
        .active_rf = true,
        .runnable = true,
        .uses_scheduler = false,
        .writes_windows = false,
        .requires_allowlist = false,
    },
    {
        .kind = FlipperGotchiModuleKindBeaconSniffer,
        .name = "Beacon Sniffer",
        .short_name = "Beacon",
        .strategy = "scheduler-dwell",
        .command = FLIPPERGOTCHI_BEACON_SNIFFER_COMMAND,
        .dwell_ms = FLIPPERGOTCHI_BEACON_SNIFFER_DWELL_MS,
        .active_rf = false,
        .runnable = true,
        .uses_scheduler = true,
        .writes_windows = true,
        .requires_allowlist = false,
    },
    {
        .kind = FlipperGotchiModuleKindPacketSniffer,
        .name = "Packet Sniffer",
        .short_name = "Packet",
        .strategy = "activity-counters",
        .command = FLIPPERGOTCHI_PACKET_SNIFFER_COMMAND,
        .dwell_ms = FLIPPERGOTCHI_PACKET_SNIFFER_DWELL_MS,
        .active_rf = false,
        .runnable = (sizeof(FLIPPERGOTCHI_PACKET_SNIFFER_COMMAND) > 1),
        .uses_scheduler = true,
        .writes_windows = true,
        .requires_allowlist = false,
    },
    {
        .kind = FlipperGotchiModuleKindSchedulerBenchmark,
        .name = "Scheduler Benchmark",
        .short_name = "Bench",
        .strategy = "benchmark-dynamic",
        .command = "",
        .dwell_ms = 0,
        .active_rf = false,
        .runnable = true,
        .uses_scheduler = true,
        .writes_windows = true,
        .requires_allowlist = false,
    },
    {
        .kind = FlipperGotchiModuleKindTrackedAp,
        .name = "Tracked AP",
        .short_name = "TrackAP",
        .strategy = "tracked-ap",
        .command = FLIPPERGOTCHI_TRACKED_AP_COMMAND,
        .dwell_ms = FLIPPERGOTCHI_TRACKED_AP_DWELL_MS,
        .active_rf = true,
        .runnable = true,
        .uses_scheduler = false,
        .writes_windows = false,
        .requires_allowlist = false,
    },
    {
        .kind = FlipperGotchiModuleKindActiveValidation,
        .name = "Active Validation",
        .short_name = "Validate",
        .strategy = "owned-ap-validation",
        .command = FLIPPERGOTCHI_ACTIVE_VALIDATION_COMMAND,
        .dwell_ms = FLIPPERGOTCHI_ACTIVE_VALIDATION_DWELL_MS,
        .active_rf = true,
        .runnable = true,
        .uses_scheduler = false,
        .writes_windows = false,
        .requires_allowlist = true,
    },
    {
        .kind = FlipperGotchiModuleKindConnectionDiagnostic,
        .name = "Connection Diagnostic",
        .short_name = "ConnDiag",
        .strategy = "station-diagnostic",
        .command = FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_COMMAND,
        .dwell_ms = FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_DWELL_MS,
        .active_rf = true,
        .runnable = (sizeof(FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_COMMAND) > 1),
        .uses_scheduler = false,
        .writes_windows = false,
        .requires_allowlist = true,
    },
    {
        .kind = FlipperGotchiModuleKindActiveDeauthTrial,
        .name = "Active Deauth Trial",
        .short_name = "Deauth",
        .strategy = "owned-ap-deauth-trial",
        .command = "",
        .dwell_ms = 0,
        .active_rf = true,
        .runnable = true,
        .uses_scheduler = false,
        .writes_windows = false,
        .requires_allowlist = true,
    },
    {
        .kind = FlipperGotchiModuleKindLogsSession,
        .name = "Logs/Session",
        .short_name = "Logs",
        .strategy = "session-inspect",
        .command = "",
        .dwell_ms = 0,
        .active_rf = false,
        .runnable = false,
        .uses_scheduler = false,
        .writes_windows = false,
        .requires_allowlist = false,
    },
};

static bool flippergotchi_module_kind_valid(FlipperGotchiModuleKind kind) {
    return kind < FlipperGotchiModuleKindCount;
}

const FlipperGotchiModuleDescriptor*
    flippergotchi_module_descriptor(FlipperGotchiModuleKind kind) {
    if(!flippergotchi_module_kind_valid(kind)) kind = FlipperGotchiModuleKindAutoAgent;

    for(size_t i = 0; i < COUNT_OF(flippergotchi_modules); i++) {
        if(flippergotchi_modules[i].kind == kind) return &flippergotchi_modules[i];
    }

    return &flippergotchi_modules[0];
}

const char* flippergotchi_module_name(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->name;
}

const char* flippergotchi_module_short_name(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->short_name;
}

const char* flippergotchi_module_strategy(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->strategy;
}

const char* flippergotchi_module_command(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->command;
}

uint32_t flippergotchi_module_dwell_ms(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->dwell_ms;
}

bool flippergotchi_module_is_runnable(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->runnable;
}

bool flippergotchi_module_is_active_rf(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->active_rf;
}

bool flippergotchi_module_uses_scheduler(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->uses_scheduler;
}

bool flippergotchi_module_writes_windows(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->writes_windows;
}

bool flippergotchi_module_requires_allowlist(FlipperGotchiModuleKind kind) {
    return flippergotchi_module_descriptor(kind)->requires_allowlist;
}

FlipperGotchiModuleKind flippergotchi_module_next(FlipperGotchiModuleKind kind) {
    uint8_t next = (uint8_t)kind + 1;
    if(next >= FlipperGotchiModuleKindCount) next = 0;
    return (FlipperGotchiModuleKind)next;
}

FlipperGotchiModuleKind flippergotchi_module_previous(FlipperGotchiModuleKind kind) {
    if(kind == 0 || kind >= FlipperGotchiModuleKindCount) {
        return (FlipperGotchiModuleKind)(FlipperGotchiModuleKindCount - 1);
    }
    return (FlipperGotchiModuleKind)((uint8_t)kind - 1);
}

void flippergotchi_module_config_init(
    FlipperGotchiModuleConfig* config,
    FlipperGotchiModuleKind kind) {
    if(!config) return;

    memset(config, 0, sizeof(FlipperGotchiModuleConfig));
    const FlipperGotchiModuleDescriptor* descriptor = flippergotchi_module_descriptor(kind);
    config->kind = descriptor->kind;
    config->strategy = descriptor->strategy;
    config->dwell_ms = descriptor->dwell_ms;
    config->limit_ms = descriptor->dwell_ms;
    config->allowlist_required = descriptor->requires_allowlist;
    config->allowlist_ok = !descriptor->requires_allowlist;
}
