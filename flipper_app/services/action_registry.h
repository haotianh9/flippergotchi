#pragma once

#include <furi.h>

typedef enum {
    FlipperGotchiActionCategoryAll,
    FlipperGotchiActionCategoryDiscovery,
    FlipperGotchiActionCategoryCsi,
    FlipperGotchiActionCategoryRouter,
    FlipperGotchiActionCategoryActive,
    FlipperGotchiActionCategoryUtility,
    FlipperGotchiActionCategoryCount,
} FlipperGotchiActionCategory;

typedef enum {
    FlipperGotchiActionTransportPassive,
    FlipperGotchiActionTransportRouter,
    FlipperGotchiActionTransportActive,
    FlipperGotchiActionTransportUtility,
} FlipperGotchiActionTransportKind;

typedef enum {
    FlipperGotchiActionOutputTelemetry,
    FlipperGotchiActionOutputCsiSummary,
    FlipperGotchiActionOutputCsiRaw,
    FlipperGotchiActionOutputLinkRssi,
    FlipperGotchiActionOutputLinkPerf,
    FlipperGotchiActionOutputNone,
} FlipperGotchiActionOutputKind;

typedef enum {
    FlipperGotchiActionRiskLow,
    FlipperGotchiActionRiskMedium,
    FlipperGotchiActionRiskHigh,
} FlipperGotchiActionRiskLevel;

typedef enum {
    FlipperGotchiActionCapNone = 0U,
    FlipperGotchiActionCapCsi = 1U << 0,
    FlipperGotchiActionCapWifiSession = 1U << 1,
    FlipperGotchiActionCapLinkRssi = 1U << 2,
    FlipperGotchiActionCapRawCsi = 1U << 3,
} FlipperGotchiActionCapabilityFlags;

typedef enum {
    FlipperGotchiActionKindAutoAgent,
    FlipperGotchiActionKindApScan,
    FlipperGotchiActionKindBeaconSniffer,
    FlipperGotchiActionKindPacketSniffer,
    FlipperGotchiActionKindSchedulerBenchmark,
    FlipperGotchiActionKindTrackedAp,
    FlipperGotchiActionKindActiveScan,
    FlipperGotchiActionKindDirectedActiveScan,
    FlipperGotchiActionKindPassiveCsiSummary,
    FlipperGotchiActionKindPassiveCsiRaw,
    FlipperGotchiActionKindRouterLinkCheck,
    FlipperGotchiActionKindRouterSpeedTest,
    FlipperGotchiActionKindRouterCsiSummary,
    FlipperGotchiActionKindRouterCsiRaw,
    FlipperGotchiActionKindActiveValidation,
    FlipperGotchiActionKindEapolCaptureManual,
    FlipperGotchiActionKindEapolCaptureDeauthLab,
    FlipperGotchiActionKindActiveDeauthTrial,
    FlipperGotchiActionKindWiFiProfiles,
    FlipperGotchiActionKindLogsSession,
    FlipperGotchiActionKindCount,
} FlipperGotchiActionKind;

typedef struct {
    FlipperGotchiActionKind kind;
    const char* name;
    const char* short_name;
    const char* strategy;
    const char* command;
    FlipperGotchiActionCategory category;
    FlipperGotchiActionTransportKind transport_kind;
    FlipperGotchiActionOutputKind output_kind;
    FlipperGotchiActionRiskLevel risk_level;
    uint32_t dwell_ms;
    uint32_t capability_flags;
    bool manual_allowed;
    bool auto_allowed;
    bool runnable;
    bool active_rf;
    bool requires_profile;
    bool requires_router_session;
    bool requires_allowlist;
    bool writes_windows;
    bool uses_scheduler;
    bool opens_profiles;
    bool opens_logs;
} FlipperGotchiActionDescriptor;

typedef struct {
    FlipperGotchiActionKind kind;
    const char* strategy;
    const char* target_bssid;
    const char* target_ssid;
    uint8_t allowed_channels[16];
    size_t allowed_channel_count;
    uint32_t dwell_ms;
    uint32_t limit_ms;
    bool allowlist_required;
    bool allowlist_ok;
} FlipperGotchiActionConfig;

const FlipperGotchiActionDescriptor*
    flippergotchi_action_descriptor(FlipperGotchiActionKind kind);

const char* flippergotchi_action_name(FlipperGotchiActionKind kind);

const char* flippergotchi_action_short_name(FlipperGotchiActionKind kind);

const char* flippergotchi_action_strategy(FlipperGotchiActionKind kind);

const char* flippergotchi_action_command(FlipperGotchiActionKind kind);

const char* flippergotchi_action_category_name(FlipperGotchiActionCategory category);

const char* flippergotchi_action_transport_name(FlipperGotchiActionTransportKind transport_kind);

const char* flippergotchi_action_output_name(FlipperGotchiActionOutputKind output_kind);

const char* flippergotchi_action_risk_name(FlipperGotchiActionRiskLevel risk_level);

uint32_t flippergotchi_action_dwell_ms(FlipperGotchiActionKind kind);

bool flippergotchi_action_is_runnable(FlipperGotchiActionKind kind);

bool flippergotchi_action_is_manual_allowed(FlipperGotchiActionKind kind);

bool flippergotchi_action_is_auto_allowed(FlipperGotchiActionKind kind);

bool flippergotchi_action_is_active_rf(FlipperGotchiActionKind kind);

bool flippergotchi_action_requires_profile(FlipperGotchiActionKind kind);

bool flippergotchi_action_requires_router_session(FlipperGotchiActionKind kind);

bool flippergotchi_action_requires_allowlist(FlipperGotchiActionKind kind);

bool flippergotchi_action_writes_windows(FlipperGotchiActionKind kind);

bool flippergotchi_action_uses_scheduler(FlipperGotchiActionKind kind);

bool flippergotchi_action_opens_profiles(FlipperGotchiActionKind kind);

bool flippergotchi_action_opens_logs(FlipperGotchiActionKind kind);

bool flippergotchi_action_in_category(
    FlipperGotchiActionKind kind,
    FlipperGotchiActionCategory category);

FlipperGotchiActionKind flippergotchi_action_next(
    FlipperGotchiActionKind kind,
    FlipperGotchiActionCategory category);

FlipperGotchiActionKind flippergotchi_action_previous(
    FlipperGotchiActionKind kind,
    FlipperGotchiActionCategory category);

FlipperGotchiActionKind flippergotchi_action_first_in_category(
    FlipperGotchiActionCategory category);

void flippergotchi_action_config_init(
    FlipperGotchiActionConfig* config,
    FlipperGotchiActionKind kind);
