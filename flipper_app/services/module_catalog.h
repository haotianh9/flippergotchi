#pragma once

#include <furi.h>

typedef enum {
    FlipperGotchiModuleKindAutoAgent,
    FlipperGotchiModuleKindApScan,
    FlipperGotchiModuleKindBeaconSniffer,
    FlipperGotchiModuleKindPacketSniffer,
    FlipperGotchiModuleKindSchedulerBenchmark,
    FlipperGotchiModuleKindTrackedAp,
    FlipperGotchiModuleKindActiveValidation,
    FlipperGotchiModuleKindConnectionDiagnostic,
    FlipperGotchiModuleKindActiveDeauthTrial,
    FlipperGotchiModuleKindLogsSession,
    FlipperGotchiModuleKindCount,
} FlipperGotchiModuleKind;

typedef struct {
    FlipperGotchiModuleKind kind;
    const char* name;
    const char* short_name;
    const char* strategy;
    const char* command;
    uint32_t dwell_ms;
    bool active_rf;
    bool runnable;
    bool uses_scheduler;
    bool writes_windows;
    bool requires_allowlist;
} FlipperGotchiModuleDescriptor;

typedef struct {
    FlipperGotchiModuleKind kind;
    const char* strategy;
    const char* target_bssid;
    const char* target_ssid;
    uint8_t allowed_channels[16];
    size_t allowed_channel_count;
    uint32_t dwell_ms;
    uint32_t limit_ms;
    bool allowlist_required;
    bool allowlist_ok;
} FlipperGotchiModuleConfig;

const FlipperGotchiModuleDescriptor*
    flippergotchi_module_descriptor(FlipperGotchiModuleKind kind);

const char* flippergotchi_module_name(FlipperGotchiModuleKind kind);

const char* flippergotchi_module_short_name(FlipperGotchiModuleKind kind);

const char* flippergotchi_module_strategy(FlipperGotchiModuleKind kind);

const char* flippergotchi_module_command(FlipperGotchiModuleKind kind);

uint32_t flippergotchi_module_dwell_ms(FlipperGotchiModuleKind kind);

bool flippergotchi_module_is_runnable(FlipperGotchiModuleKind kind);

bool flippergotchi_module_is_active_rf(FlipperGotchiModuleKind kind);

bool flippergotchi_module_uses_scheduler(FlipperGotchiModuleKind kind);

bool flippergotchi_module_writes_windows(FlipperGotchiModuleKind kind);

bool flippergotchi_module_requires_allowlist(FlipperGotchiModuleKind kind);

FlipperGotchiModuleKind flippergotchi_module_next(FlipperGotchiModuleKind kind);

FlipperGotchiModuleKind flippergotchi_module_previous(FlipperGotchiModuleKind kind);

void flippergotchi_module_config_init(
    FlipperGotchiModuleConfig* config,
    FlipperGotchiModuleKind kind);
