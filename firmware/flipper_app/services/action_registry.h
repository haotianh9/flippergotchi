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
    /** Unified Radio OS RC1: S3 standard low-power Lab TX compiled (not rx_only). */
    FlipperGotchiActionCapLabTx = 1U << 6,
    /** Unified Radio OS RC1: BLE GATT server/client compiled on S3 backend. */
    FlipperGotchiActionCapBleGatt = 1U << 7,
    /** Unified Radio OS RC1: Wi-Fi SoftAP lab service compiled on S3 backend. */
    FlipperGotchiActionCapWifiSoftAp = 1U << 8,
    /** Unified Radio OS RC1: optional ESP-NOW peer exchange compiled on S3 backend. */
    FlipperGotchiActionCapEspNow = 1U << 9,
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
    /** Utility actions to arm/disarm/inspect the Lab TX fail-closed safety gate. */
    FlipperGotchiActionKindLabTxStatus,
    FlipperGotchiActionKindLabTxArm,
    FlipperGotchiActionKindLabTxDisarm,
    /** Qualified S3 standard low-power Wi-Fi / BLE / optional ESP-NOW lab actions. */
    FlipperGotchiActionKindWifiLabSta,
    FlipperGotchiActionKindWifiLabSoftAp,
    FlipperGotchiActionKindBleLabAdv,
    FlipperGotchiActionKindBleLabGattServer,
    FlipperGotchiActionKindBleLabGattClient,
    FlipperGotchiActionKindEspNowPeer,
    /** Contained-lab SDR DAC TX trial (dev profile only; excluded in public release). */
    FlipperGotchiActionKindSdrTxTrial,
    /** On-device R9 cross-radio multi-service scheduler run. */
    FlipperGotchiActionKindR9Sched,
    FlipperGotchiActionKindWiFiProfiles,
    FlipperGotchiActionKindLogsSession,
    FlipperGotchiActionKindHelp,
    FlipperGotchiActionKindCount,
} FlipperGotchiActionKind;

typedef struct {
    const char* name;
    const char* short_name;
    const char* strategy;
    const char* command;
    uint16_t dwell_ms;
    uint16_t capability_flags;
    FlipperGotchiActionKind kind;
    FlipperGotchiActionTransportKind transport_kind;
    FlipperGotchiActionOutputKind output_kind;
    FlipperGotchiActionRiskLevel risk_level;
    bool manual_allowed : 1;
    bool runnable : 1;
    bool requires_profile : 1;
    bool requires_router_session : 1;
    bool requires_allowlist : 1;
    /** Survey Auto may select this action; independent of UI category or RF. */
    bool auto_eligible : 1;
    bool writes_windows : 1;
    bool uses_scheduler : 1;
    bool opens_profiles : 1;
    bool opens_logs : 1;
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

/** True only when `kind` is valid and admitted in the compiled FAP build profile. */
bool flippergotchi_action_is_admitted(FlipperGotchiActionKind kind);

/** True for legacy intrusive, credential-oriented, or uncontrolled experimental
 *  TX actions excluded from the public release FAP profile. */
bool flippergotchi_action_is_excluded_in_release(FlipperGotchiActionKind kind);

/** True for S3 standard low-power Lab TX actions (Wi-Fi/BLE/ESP-NOW). */
bool flippergotchi_action_is_standard_lab_tx(FlipperGotchiActionKind kind);

/** Build profile identifier ("public_release" or "dev"). */
const char* flippergotchi_build_profile_name(void);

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
