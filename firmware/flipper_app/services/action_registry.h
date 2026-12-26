#pragma once

#include <furi.h>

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
    /** Phase 2: ESP-SDR bridge advertised `FGCAP ... SDR:1` over the ESP32 UART. */
    FlipperGotchiActionCapSdr = 1U << 4,
    /** Unified Radio OS: passive BLE observer advertised `FGCAP ... BLE:1`. */
    FlipperGotchiActionCapBle = 1U << 5,
} FlipperGotchiActionCapabilityFlags;

typedef enum {
    FlipperGotchiActionKindAutoAgent,
    /** Walk Survey: one-start, unbounded, strictly passive long-duration survey.
        This is a launcher like AutoAgent (not itself auto-eligible). */
    FlipperGotchiActionKindWalkSurvey,
    /** Diagnostic sink for the synthetic ESP32->Flipper UART stress mode. */
    FlipperGotchiActionKindUartStressSink,
    /** Phase 2 manual SDR actions. Receive-only; all DSP stays on the ESP32. */
    FlipperGotchiActionKindSdrSpectrum,
    FlipperGotchiActionKindSdrPower,
    FlipperGotchiActionKindSdrSnapshot,
    /** Unified Radio OS passive BLE 5.0 observer (`ble -start <ms>`). */
    FlipperGotchiActionKindBleObserver,
    /** Unified Radio OS passive LTE / 5G NR cell sync scans (`fgcell lte|nr`). */
    FlipperGotchiActionKindLteScan,
    FlipperGotchiActionKindNrScan,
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
    FlipperGotchiActionKindTargetedBeaconSniffer,
    FlipperGotchiActionKindEapolCaptureManual,
    FlipperGotchiActionKindEapolCaptureDeauthLab,
    FlipperGotchiActionKindActiveDeauthTrial,
    /** Phase 4: autonomous Owned-Link mission launcher (router transport only). */
    FlipperGotchiActionKindOwnedLinkAgent,
    /** Phase 5: autonomous Protocol-Lab mission launcher (passive capture only). */
    FlipperGotchiActionKindProtocolLabAgent,
    /** Utility actions to enter ESP32 ROM download mode and cycle 5V OTG. */
    FlipperGotchiActionKindEspBootloader,
    FlipperGotchiActionKindEspPowerCycle,
    /** Utility actions to arm/disarm the Lab TX fail-closed safety gate. */
    FlipperGotchiActionKindLabTxArm,
    FlipperGotchiActionKindLabTxDisarm,
    /** Contained-lab SDR DAC TX trial (requires armed fg_tx_gate sdr_tx scope). */
    FlipperGotchiActionKindSdrTxTrial,
    /** On-device R9 cross-radio multi-service scheduler run. */
    FlipperGotchiActionKindR9Sched,
    FlipperGotchiActionKindWiFiProfiles,
    FlipperGotchiActionKindLogsSession,
    FlipperGotchiActionKindHelp,
    FlipperGotchiActionKindCount,
} FlipperGotchiActionKind;

typedef struct {
    FlipperGotchiActionKind kind;
    const char* name;
    const char* short_name;
    const char* strategy;
    const char* command;
    FlipperGotchiActionTransportKind transport_kind;
    FlipperGotchiActionOutputKind output_kind;
    FlipperGotchiActionRiskLevel risk_level;
    uint32_t dwell_ms;
    uint32_t capability_flags;
    bool manual_allowed;
    bool runnable;
    bool requires_profile;
    bool requires_router_session;
    bool requires_allowlist;
    /** Survey Auto may select this action; independent of UI category or RF. */
    bool auto_eligible;
    bool writes_windows;
    bool uses_scheduler;
    bool opens_profiles;
    bool opens_logs;
} FlipperGotchiActionDescriptor;

/**
 * Resolved configuration of the selected action.
 *
 * Everything an action needs beyond its descriptor lives here. Currently that is
 * only the allowlist verdict: the descriptor already carries the static facts
 * (dwell, transport, capabilities), so copying them into a second struct would
 * just be a second source of truth to keep in sync.
 */
typedef struct {
    bool allowlist_ok;
} FlipperGotchiActionConfig;

const FlipperGotchiActionDescriptor*
    flippergotchi_action_descriptor(FlipperGotchiActionKind kind);

const char* flippergotchi_action_name(FlipperGotchiActionKind kind);

const char* flippergotchi_action_short_name(FlipperGotchiActionKind kind);

const char* flippergotchi_action_strategy(FlipperGotchiActionKind kind);

const char* flippergotchi_action_command(FlipperGotchiActionKind kind);

const char* flippergotchi_action_transport_name(FlipperGotchiActionTransportKind transport_kind);

const char* flippergotchi_action_output_name(FlipperGotchiActionOutputKind output_kind);

const char* flippergotchi_action_risk_name(FlipperGotchiActionRiskLevel risk_level);

bool flippergotchi_action_transport_transmits_rf(FlipperGotchiActionTransportKind transport_kind);

uint32_t flippergotchi_action_dwell_ms(FlipperGotchiActionKind kind);

bool flippergotchi_action_requires_allowlist(FlipperGotchiActionKind kind);

bool flippergotchi_action_writes_windows(FlipperGotchiActionKind kind);

bool flippergotchi_action_uses_scheduler(FlipperGotchiActionKind kind);

bool flippergotchi_action_opens_profiles(FlipperGotchiActionKind kind);

bool flippergotchi_action_opens_logs(FlipperGotchiActionKind kind);

void flippergotchi_action_config_init(
    FlipperGotchiActionConfig* config,
    FlipperGotchiActionKind kind);
