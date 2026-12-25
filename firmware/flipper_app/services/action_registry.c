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
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = true,
        .uses_scheduler = true,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindWalkSurvey,
        .name = "Walk Survey",
        .short_name = "Walk",
        .strategy = "walk-survey-passive",
        .command = "",
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        /* A launcher, not a survey candidate: it is never auto-selected by itself. */
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = true,
        .uses_scheduler = true,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindUartStressSink,
        .name = "UART Stress Sink",
        .short_name = "StressSink",
        .strategy = "uart-stress-sink",
        .command = "",
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_UART_STRESS_SINK_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindSdrSpectrum,
        .name = "SDR Spectrum",
        .short_name = "SDRSpec",
        .strategy = "sdr-spectrum",
        .command = "fgsdr spectrum 1000",
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 1000,
        .capability_flags = FlipperGotchiActionCapSdr,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindSdrPower,
        .name = "SDR Power",
        .short_name = "SDRPwr",
        .strategy = "sdr-power",
        .command = "fgsdr power 1000",
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 1000,
        .capability_flags = FlipperGotchiActionCapSdr,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindSdrSnapshot,
        .name = "SDR IQ Snapshot",
        .short_name = "SDRIQ",
        .strategy = "sdr-snapshot",
        .command = "fgsdr snapshot 2048",
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 2000,
        .capability_flags = FlipperGotchiActionCapSdr,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindBleObserver,
        .name = "BLE Observer",
        .short_name = "BLEObs",
        .strategy = "ble-passive-observer",
        .command = FLIPPERGOTCHI_BLE_OBSERVER_COMMAND,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_BLE_OBSERVER_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapBle,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindApScan,
        .name = "AP Scan",
        .short_name = "APScan",
        .strategy = "scan-map",
        .command = FLIPPERGOTCHI_AP_SCAN_COMMAND,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_AP_SCAN_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = true,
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
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_BEACON_SNIFFER_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = true,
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
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_PACKET_SNIFFER_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = (sizeof(FLIPPERGOTCHI_PACKET_SNIFFER_COMMAND) > 1),
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = true,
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
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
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
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_TRACKED_AP_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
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
        .transport_kind = FlipperGotchiActionTransportActive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_ACTIVE_SCAN_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = (sizeof(FLIPPERGOTCHI_ACTIVE_SCAN_COMMAND) > 1),
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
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
        .transport_kind = FlipperGotchiActionTransportActive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_DIRECTED_ACTIVE_SCAN_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = (sizeof(FLIPPERGOTCHI_DIRECTED_ACTIVE_SCAN_COMMAND) > 1),
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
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
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputCsiSummary,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_CSI_PASSIVE_SUMMARY_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapCsi,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = true,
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
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputCsiRaw,
        .risk_level = FlipperGotchiActionRiskMedium,
        .dwell_ms = FLIPPERGOTCHI_CSI_PASSIVE_RAW_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapCsi | FlipperGotchiActionCapRawCsi,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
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
        .transport_kind = FlipperGotchiActionTransportRouter,
        .output_kind = FlipperGotchiActionOutputLinkRssi,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapWifiSession | FlipperGotchiActionCapLinkRssi,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = true,
        .requires_router_session = true,
        .auto_eligible = true,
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
        .transport_kind = FlipperGotchiActionTransportRouter,
        .output_kind = FlipperGotchiActionOutputLinkPerf,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_ROUTER_SPEED_TEST_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapWifiSession | FlipperGotchiActionCapLinkRssi,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = true,
        .requires_router_session = true,
        .auto_eligible = false,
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
        .transport_kind = FlipperGotchiActionTransportRouter,
        .output_kind = FlipperGotchiActionOutputCsiSummary,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_CSI_ROUTER_SUMMARY_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapCsi | FlipperGotchiActionCapWifiSession |
                            FlipperGotchiActionCapLinkRssi,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = true,
        .requires_router_session = true,
        .auto_eligible = true,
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
        .transport_kind = FlipperGotchiActionTransportRouter,
        .output_kind = FlipperGotchiActionOutputCsiRaw,
        .risk_level = FlipperGotchiActionRiskMedium,
        .dwell_ms = FLIPPERGOTCHI_CSI_ROUTER_RAW_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapCsi | FlipperGotchiActionCapWifiSession |
                            FlipperGotchiActionCapLinkRssi | FlipperGotchiActionCapRawCsi,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = true,
        .requires_router_session = true,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    /* Targeted Beacon Sniffer: a channel-locked variant of Beacon Sniffer.
       Same passive `sniffbeacon` transport, but parked on the channel of a
       configured owned/target AP instead of scanning. It is NOT an active
       frame-injection action; the only difference from Beacon Sniffer is the
       `channel -s <n>` lock and the target selection in auto mode. */
    {
        .kind = FlipperGotchiActionKindTargetedBeaconSniffer,
        .name = "Targeted Beacon Sniffer",
        .short_name = "TgtBeacon",
        .strategy = "targeted-beacon",
        .command = FLIPPERGOTCHI_TARGETED_BEACON_SNIFFER_COMMAND,
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_TARGETED_BEACON_SNIFFER_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = true,
        .requires_allowlist = false,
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
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = (sizeof(FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_COMMAND) > 1),
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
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
        .transport_kind = FlipperGotchiActionTransportActive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskHigh,
        .dwell_ms = FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_DWELL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = true,
        .writes_windows = true,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    {
        .kind = FlipperGotchiActionKindActiveDeauthTrial,
        .name = "Active Deauth",
        .short_name = "Deauth",
        .strategy = "owned-ap-deauth-trial",
        .command = "",
        .transport_kind = FlipperGotchiActionTransportActive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskHigh,
        .dwell_ms = FLIPPERGOTCHI_ACTIVE_TRIAL_MS,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = true,
        .requires_allowlist = true,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    /* Phase 4: Owned-Link autonomous mission. Router transport only — it tends
       the OWNER's own access point (connect, maintain link, router CSI). It never
       injects frames at third parties, so it cannot widen what the operator may
       do. Not a manual single action; it launches the mission loop. */
    {
        .kind = FlipperGotchiActionKindOwnedLinkAgent,
        .name = "Owned Link Agent",
        .short_name = "OLink",
        .strategy = "owned-link-mission",
        .command = "",
        .transport_kind = FlipperGotchiActionTransportRouter,
        .output_kind = FlipperGotchiActionOutputLinkRssi,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapWifiSession | FlipperGotchiActionCapLinkRssi,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = true,
        .requires_router_session = true,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = true,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
    /* Phase 5: Protocol-Lab autonomous mission. A CLOSED loop for an AUTHORISED
       lab target only. It captures EAPOL passively and verifies the evidence; it
       NEVER transmits deauth. Deauth stays a separate, manual, allowlist-gated
       action and is never reached from this loop. requires_allowlist gates the
       target; an explicit authorisation flag (set by a manual capture or config)
       gates the loop itself. */
    {
        .kind = FlipperGotchiActionKindProtocolLabAgent,
        .name = "Protocol Lab Agent",
        .short_name = "PLab",
        .strategy = "protocol-lab-mission",
        .command = "",
        .transport_kind = FlipperGotchiActionTransportPassive,
        .output_kind = FlipperGotchiActionOutputTelemetry,
        .risk_level = FlipperGotchiActionRiskMedium,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = true,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = true,
        .writes_windows = true,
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
        .transport_kind = FlipperGotchiActionTransportUtility,
        .output_kind = FlipperGotchiActionOutputNone,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = false,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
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
        .transport_kind = FlipperGotchiActionTransportUtility,
        .output_kind = FlipperGotchiActionOutputNone,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = false,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = true,
    },
    {
        .kind = FlipperGotchiActionKindHelp,
        .name = "Help",
        .short_name = "Help",
        .strategy = "button-help",
        .command = "",
        .transport_kind = FlipperGotchiActionTransportUtility,
        .output_kind = FlipperGotchiActionOutputNone,
        .risk_level = FlipperGotchiActionRiskLow,
        .dwell_ms = 0,
        .capability_flags = FlipperGotchiActionCapNone,
        .manual_allowed = true,
        .runnable = false,
        .requires_profile = false,
        .requires_router_session = false,
        .auto_eligible = false,
        .requires_allowlist = false,
        .writes_windows = false,
        .uses_scheduler = false,
        .opens_profiles = false,
        .opens_logs = false,
    },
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

bool flippergotchi_action_transport_transmits_rf(FlipperGotchiActionTransportKind transport_kind) {
    return transport_kind == FlipperGotchiActionTransportRouter ||
           transport_kind == FlipperGotchiActionTransportActive;
}

uint32_t flippergotchi_action_dwell_ms(FlipperGotchiActionKind kind) {
    return flippergotchi_action_descriptor(kind)->dwell_ms;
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

void flippergotchi_action_config_init(
    FlipperGotchiActionConfig* config,
    FlipperGotchiActionKind kind) {
    if(!config) return;

    memset(config, 0, sizeof(FlipperGotchiActionConfig));
    config->allowlist_ok = !flippergotchi_action_requires_allowlist(kind);
}
