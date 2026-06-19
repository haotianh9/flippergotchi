#include "action_registry.h"

#include "app_config.h"

#include <string.h>

static const FlipperGotchiActionDescriptor flippergotchi_actions[] = {
    {
        .kind = FlipperGotchiActionKindAutoAgent,
        .name = "Auto Agent",
        .short_name = "Auto",
        .strategy = "auto-policy",
        .command = "",
        .category = FlipperGotchiActionCategoryDiscovery,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = true,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = true,
        .uses_scheduler = true,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindApScan,
        .name = "AP Scan",
        .short_name = "APScan",
        .strategy = "scan-map",
        .command = FLIPPERGOTCHI_AP_SCAN_COMMAND,
        .category = FlipperGotchiActionCategoryDiscovery,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_AP_SCAN_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = true,
        .runnable = true,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindBeaconSniffer,
        .name = "Beacon Sniffer",
        .short_name = "Beacon",
        .strategy = "scheduler-dwell",
        .command = FLIPPERGOTCHI_BEACON_SNIFFER_COMMAND,
        .category = FlipperGotchiActionCategoryDiscovery,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_BEACON_SNIFFER_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = true,
        .runnable = true,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = true,
        .uses_scheduler = true,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindPacketSniffer,
        .name = "Packet Sniffer",
        .short_name = "Packet",
        .strategy = "activity-counters",
        .command = FLIPPERGOTCHI_PACKET_SNIFFER_COMMAND,
        .category = FlipperGotchiActionCategoryDiscovery,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_PACKET_SNIFFER_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = FLIPPERGOTCHI_AUTO_ALLOW_PACKET_SNIFFER,
        .runnable = (sizeof(FLIPPERGOTCHI_PACKET_SNIFFER_COMMAND) > 1),
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = true,
        .uses_scheduler = true,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindSchedulerBenchmark,
        .name = "Scheduler Benchmark",
        .short_name = "Bench",
        .strategy = "benchmark-policy",
        .command = "",
        .category = FlipperGotchiActionCategoryDiscovery,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = true,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = true,
        .uses_scheduler = true,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindTrackedAp,
        .name = "Tracked AP",
        .short_name = "TrackAP",
        .strategy = "tracked-ap",
        .command = FLIPPERGOTCHI_TRACKED_AP_COMMAND,
        .category = FlipperGotchiActionCategoryDiscovery,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_TRACKED_AP_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = true,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindActiveScan,
        .name = "Active Scan",
        .short_name = "ActScan",
        .strategy = "active-ap-discovery",
        .command = FLIPPERGOTCHI_ACTIVE_SCAN_COMMAND,
        .category = FlipperGotchiActionCategoryDiscovery,
        .transport_kind = FlipperGotchiActionTransportActive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_ACTIVE_SCAN_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = (sizeof(FLIPPERGOTCHI_ACTIVE_SCAN_COMMAND) > 1),
        .active_rf = true,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindDirectedActiveScan,
        .name = "Directed Active Scan",
        .short_name = "DirScan",
        .strategy = "directed-active-discovery",
        .command = FLIPPERGOTCHI_DIRECTED_ACTIVE_SCAN_COMMAND,
        .category = FlipperGotchiActionCategoryDiscovery,
        .transport_kind = FlipperGotchiActionTransportActive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_DIRECTED_ACTIVE_SCAN_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = (sizeof(FLIPPERGOTCHI_DIRECTED_ACTIVE_SCAN_COMMAND) > 1),
        .active_rf = true,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = true,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindPassiveCsiSummary,
        .name = "Passive CSI Summary",
        .short_name = "CSIPSum",
        .strategy = "csi-passive-summary",
        .command = FLIPPERGOTCHI_CSI_PASSIVE_SUMMARY_COMMAND,
        .category = FlipperGotchiActionCategoryCsi,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputCsiSummary,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_CSI_PASSIVE_SUMMARY_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapCsi,
        .manual_allowed = true,
        .auto_allowed = FLIPPERGOTCHI_AUTO_ALLOW_PASSIVE_CSI,
        .runnable = true,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindPassiveCsiRaw,
        .name = "Passive CSI Raw",
        .short_name = "CSIPRaw",
        .strategy = "csi-passive-raw",
        .command = FLIPPERGOTCHI_CSI_PASSIVE_RAW_COMMAND,
        .category = FlipperGotchiActionCategoryCsi,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputCsiRaw,
        .risk_level = FlipperGotchiActionRiskMedium,
        .dwell_ms = FLIPPERGOTCHI_CSI_PASSIVE_RAW_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapCsi | FlipperGotchiActionCapRawCsi,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = true,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindRouterLinkCheck,
        .name = "Router Link Check",
        .short_name = "RLink",
        .strategy = "router-link-rssi",
        .command = FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_COMMAND,
        .category = FlipperGotchiActionCategoryRouter,
        .transport_kind = FlipperGotchiActionTransportRouter,
        .output_kind = FlipperGotchiActionOutputLinkRssi,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapWifiSession | FlipperGotchiActionCapLinkRssi,
        .manual_allowed = true,
        .auto_allowed = FLIPPERGOTCHI_AUTO_ALLOW_ROUTER_ACTIONS,
        .runnable = true,
        .active_rf = true,
        .requires_profile = true,
        .requires_router_session = true,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindRouterSpeedTest,
        .name = "Router Speed Test",
        .short_name = "RSpeed",
        .strategy = "router-link-performance",
        .command = "",
        .category = FlipperGotchiActionCategoryRouter,
        .transport_kind = FlipperGotchiActionTransportRouter,
        .output_kind = FlipperGotchiActionOutputLinkPerf,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_ROUTER_SPEED_TEST_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapWifiSession | FlipperGotchiActionCapLinkRssi,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = true,
        .active_rf = true,
        .requires_profile = true,
        .requires_router_session = true,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindRouterCsiSummary,
        .name = "Router CSI Summary",
        .short_name = "CSIRSum",
        .strategy = "csi-router-summary",
        .command = FLIPPERGOTCHI_CSI_ROUTER_SUMMARY_COMMAND,
        .category = FlipperGotchiActionCategoryCsi,
        .transport_kind = FlipperGotchiActionTransportRouter,
        .output_kind = FlipperGotchiActionOutputCsiSummary,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_CSI_ROUTER_SUMMARY_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapCsi | FlipperGotchiActionCapWifiSession |
                            FlipperGotchiActionCapLinkRssi,
        .manual_allowed = true,
        .auto_allowed = FLIPPERGOTCHI_AUTO_ALLOW_ROUTER_ACTIONS,
        .runnable = true,
        .active_rf = true,
        .requires_profile = true,
        .requires_router_session = true,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindRouterCsiRaw,
        .name = "Router CSI Raw",
        .short_name = "CSIRRaw",
        .strategy = "csi-router-raw",
        .command = FLIPPERGOTCHI_CSI_ROUTER_RAW_COMMAND,
        .category = FlipperGotchiActionCategoryCsi,
        .transport_kind = FlipperGotchiActionTransportRouter,
        .output_kind = FlipperGotchiActionOutputCsiRaw,
        .risk_level = FlipperGotchiActionRiskMedium,
        .dwell_ms = FLIPPERGOTCHI_CSI_ROUTER_RAW_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapCsi | FlipperGotchiActionCapWifiSession |
                            FlipperGotchiActionCapLinkRssi | FlipperGotchiActionCapRawCsi,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = true,
        .active_rf = true,
        .requires_profile = true,
        .requires_router_session = true,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindActiveValidation,
        .name = "Active Validation",
        .short_name = "Validate",
        .strategy = "passive-ap-validation",
        .command = FLIPPERGOTCHI_ACTIVE_VALIDATION_COMMAND,
        .category = FlipperGotchiActionCategoryActive,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_ACTIVE_VALIDATION_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = FLIPPERGOTCHI_AUTO_ALLOW_ACTIVE_VALIDATION,
        .runnable = true,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = FLIPPERGOTCHI_ACTIVE_VALIDATION_REQUIRE_ALLOWLIST,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindEapolCaptureManual,
        .name = "EAPOL Capture Manual",
        .short_name = "EAPMan",
        .strategy = "eapol-manual-reconnect",
        .command = FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_COMMAND,
        .category = FlipperGotchiActionCategoryActive,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = (sizeof(FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_COMMAND) > 1),
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = true,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindEapolCaptureDeauthLab,
        .name = "EAPOL Capture Deauth Lab",
        .short_name = "EAPLab",
        .strategy = "eapol-deauth-allowlist",
        .command = FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_COMMAND,
        .category = FlipperGotchiActionCategoryActive,
        .transport_kind = FlipperGotchiActionTransportActive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskHigh,
        .dwell_ms = FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = true,
        .active_rf = true,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = true,
        .writes_windows = true,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
        .active_rf = true,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = true,
        .writes_windows = true,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindActiveDeauthTrial,
        .name = "Active Deauth Trial",
        .short_name = "Deauth",
        .strategy = "owned-ap-deauth-trial",
        .command = "",
        .category = FlipperGotchiActionCategoryActive,
        .transport_kind = FlipperGotchiActionTransportActive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskHigh,
        .dwell_ms = FLIPPERGOTCHI_ACTIVE_TRIAL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = FLIPPERGOTCHI_AUTO_ALLOW_ACTIVE_DEAUTH,
        .runnable = true,
        .active_rf = true,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = true,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindWiFiProfiles,
        .name = "WiFi Profiles",
        .short_name = "Profiles",
        .strategy = "wifi-profiles",
        .command = "",
        .category = FlipperGotchiActionCategoryUtility,
        .transport_kind = FlipperGotchiActionTransportUtility,
        .output_kind = FlipperGotchiActionOutputNone,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = false,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = true,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindLogsSession,
        .name = "Logs/Session",
        .short_name = "Logs",
        .strategy = "session-inspect",
        .command = "",
        .category = FlipperGotchiActionCategoryUtility,
        .transport_kind = FlipperGotchiActionTransportUtility,
        .output_kind = FlipperGotchiActionOutputNone,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .auto_allowed = false,
        .runnable = false,
        .active_rf = false,
        .requires_profile = false,
        .requires_router_session = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = true,
    },
};

static const char* flippergotchi_action_category_names[] = {
    "All", "Discovery", "CSI", "Router", "Active", "Utility",
};

static const char* flippergotchi_action_transport_names[] = {
    "passive", "router", "active", "utility",
};

static const char* flippergotchi_action_output_names[] = {
    "telemetry", "csi_summary", "csi_raw", "link_rssi", "link_perf", "none",
};

static const char* flippergotchi_action_risk_names[] = {
    "low", "medium", "high",
};

static bool flippergotchi_action_kind_valid(FlipperGotchiActionKind kind) {
    return kind < FlipperGotchiActionKindCount;
}

const FlipperGotchiActionDescriptor*
    flippergotchi_action_descriptor(FlipperGotchiActionKind kind) {
    if(!flippergotchi_action_kind_valid(kind)) {
        kind = FlipperGotchiActionKindAutoAgent;
    }

    for(size_t i = 0; i < COUNT_OF(flippergotchi_actions); i++) {
        if(flippergotchi_actions[i].kind == kind) {
            return &flippergotchi_actions[i];
        }
    }

    return &flippergotchi_actions[0];
}

const char* flippergotchi_action_name(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->name;
}

const char* flippergotchi_action_short_name(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->short_name;
}

const char* flippergotchi_action_strategy(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->strategy;
}

const char* flippergotchi_action_command(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->command;
}

const char* flippergotchi_action_category_name(FlipperGotchiActionCategory category) {
    if(category >= COUNT_OF(flippergotchi_action_category_names)) {
        return flippergotchi_action_category_names[0];
    }
    return flippergotchi_action_category_names[category];
}

const char* flippergotchi_action_transport_name(FlipperGotchiActionTransportKind transport_kind) {
    if(transport_kind >= COUNT_OF(flippergotchi_action_transport_names)) {
        return flippergotchi_action_transport_names[0];
    }
    return flippergotchi_action_transport_names[transport_kind];
}

const char* flippergotchi_action_output_name(FlipperGotchiActionOutputKind output_kind) {
    if(output_kind >= COUNT_OF(flippergotchi_action_output_names)) {
        return flippergotchi_action_output_names[0];
    }
    return flippergotchi_action_output_names[output_kind];
}

const char* flippergotchi_action_risk_name(FlipperGotchiActionRiskLevel risk_level) {
    if(risk_level >= COUNT_OF(flippergotchi_action_risk_names)) {
        return flippergotchi_action_risk_names[0];
    }
    return flippergotchi_action_risk_names[risk_level];
}

uint32_t flippergotchi_action_dwell_ms(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->dwell_ms;
}

bool flippergotchi_action_is_runnable(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->runnable;
}

bool flippergotchi_action_is_manual_allowed(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->manual_allowed;
}

bool flippergotchi_action_is_auto_allowed(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->auto_allowed;
}

bool flippergotchi_action_is_active_rf(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->active_rf;
}

bool flippergotchi_action_requires_profile(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->requires_profile;
}

bool flippergotchi_action_requires_router_session(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->requires_router_session;
}

bool flippergotchi_action_requires_allowlist(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->requires_allowlist;
}

bool flippergotchi_action_writes_windows(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->writes_windows;
}

bool flippergotchi_action_uses_scheduler(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->uses_scheduler;
}

bool flippergotchi_action_opens_profiles(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->opens_profiles;
}

bool flippergotchi_action_opens_logs(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->opens_logs;
}

bool flippergotchi_action_in_category(
    FlipperGotchiActionKind kind,
    FlipperGotchiActionCategory category) {
    if(category == FlipperGotchiActionCategoryAll) return true;
    return flippergotchi_action_descriptor(kind)->category == category;
}

FlipperGotchiActionKind flippergotchi_action_first_in_category(
    FlipperGotchiActionCategory category) {
    for(size_t i = 0; i < COUNT_OF(flippergotchi_actions); i++) {
        if(flippergotchi_action_in_category(flippergotchi_actions[i].kind, category)) {
            return flippergotchi_actions[i].kind;
        }
    }

    return FlipperGotchiActionKindAutoAgent;
}

FlipperGotchiActionKind flippergotchi_action_next(
    FlipperGotchiActionKind kind,
    FlipperGotchiActionCategory category) {
    uint8_t next = (uint8_t)kind;
    for(size_t i = 0; i < FlipperGotchiActionKindCount; i++) {
        next = (uint8_t)((next + 1U) % FlipperGotchiActionKindCount);
        if(flippergotchi_action_in_category((FlipperGotchiActionKind)next, category)) {
            return (FlipperGotchiActionKind)next;
        }
    }
    return flippergotchi_action_first_in_category(category);
}

FlipperGotchiActionKind flippergotchi_action_previous(
    FlipperGotchiActionKind kind,
    FlipperGotchiActionCategory category) {
    uint8_t previous = (uint8_t)kind;
    for(size_t i = 0; i < FlipperGotchiActionKindCount; i++) {
        previous = previous == 0 ? (FlipperGotchiActionKindCount - 1U) : (previous - 1U);
        if(flippergotchi_action_in_category((FlipperGotchiActionKind)previous, category)) {
            return (FlipperGotchiActionKind)previous;
        }
    }
    return flippergotchi_action_first_in_category(category);
}

void flippergotchi_action_config_init(
    FlipperGotchiActionConfig* config,
    FlipperGotchiActionKind kind) {
    if(!config) return;

    memset(config, 0, sizeof(FlipperGotchiActionConfig));
    const FlipperGotchiActionDescriptor* descriptor = flippergotchi_action_descriptor(kind);
    config->kind = descriptor->kind;
    config->strategy = descriptor->strategy;
    config->dwell_ms = descriptor->dwell_ms;
    config->limit_ms = descriptor->dwell_ms;
    config->allowlist_required = descriptor->requires_allowlist;
    config->allowlist_ok = !descriptor->requires_allowlist;
}
