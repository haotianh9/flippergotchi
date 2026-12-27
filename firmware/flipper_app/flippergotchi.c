#include <furi.h>
#include <furi_hal.h>
#include <furi/core/memmgr.h>
#include <furi/core/memmgr_heap.h>

#include <expansion/expansion.h>
#include <gui/canvas.h>
#include <gui/elements.h>
#include <gui/gui.h>
#include <gui/modules/submenu.h>
#include <gui/modules/text_box.h>
#include <gui/modules/text_input.h>
#include <gui/modules/widget.h>
#include <gui/view.h>
#include <gui/view_dispatcher.h>
#include <storage/storage.h>

#include <stdio.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>

#include "services/active_trials.h"
#include "services/active_targets_config.h"
#include "services/action_registry.h"
#include "services/agent_belief.h"
#include "services/auto_policy.h"
#include "services/mission_state.h"
#include "services/app_config.h"
#include "services/action_outcome.h"
#include "services/action_outcome_derive.h"
#include "services/text_util.h"
#include "services/capability_state.h"
#include "services/channel_scheduler.h"
#include "services/file_stream.h"
#include "services/host_stream.h"
#include "services/lab_config.h"
#include "services/lab_radio.h"
#include "services/router_speed_test_config.h"
#include "services/router_session.h"
#include "services/sdr_session.h"
#include "services/storage_log.h"
#include "services/telemetry_parser.h"
#include "services/uart_bridge.h"
#include "services/uart_link.h"
#include "services/walk_session.h"
#include "services/wifi_profiles.h"

#define TAG "FlipperGotchi"

/* --- Helpers --- */

#define bool_str(b) ((b) ? "true" : "false")

#define FLIPPERGOTCHI_UART_BAUD (115200)
#define FLIPPERGOTCHI_RAW_PREFIX "session"
#define FLIPPERGOTCHI_TELEMETRY_PREFIX "session"
#define FLIPPERGOTCHI_WINDOWS_PREFIX "windows"
#define FLIPPERGOTCHI_MODULE_PREFIX "module"
#define FLIPPERGOTCHI_START_DEBUG_FILE EXT_PATH("apps_data/flippergotchi/start_debug.txt")
#define FLIPPERGOTCHI_PREVIEW_SIZE (64)
#define FLIPPERGOTCHI_STATUS_SIZE (40)
#define FLIPPERGOTCHI_LABEL_SIZE (48)
#define FLIPPERGOTCHI_MODE_SIZE (24)
#define FLIPPERGOTCHI_POLICY_REASON_SIZE (96)
#define FLIPPERGOTCHI_STRATEGY_SIZE (28)
#define FLIPPERGOTCHI_SESSION_ID_SIZE (32)
#define FLIPPERGOTCHI_PROFILE_PREVIEW_SIZE (48)
#define FLIPPERGOTCHI_WIFI_COMMAND_SIZE (256)
#define FLIPPERGOTCHI_LINE_SIZE (192)
#define FLIPPERGOTCHI_SEEN_BSSID_HASH_COUNT (512)
#define FLIPPERGOTCHI_WINDOW_BSSID_HASH_COUNT (64)
#define FLIPPERGOTCHI_PROFILE_MENU_SELECT_BASE (100U)
#define FLIPPERGOTCHI_PROFILE_MENU_ADD (1000U)
#define FLIPPERGOTCHI_PROFILE_MENU_EDIT (1001U)
#define FLIPPERGOTCHI_PROFILE_MENU_DELETE (1002U)
#define FLIPPERGOTCHI_RAW_FRAME_PREFIX "session"
#define FLIPPERGOTCHI_RAW_FRAME_BEGIN "[BUF/BEGIN]"
#define FLIPPERGOTCHI_RAW_FRAME_CLOSE "[BUF/CLOSE]"
#define FLIPPERGOTCHI_PARAM_LINE_COUNT (3U)

typedef enum {
    FlipperGotchiRunStateIdle,
    FlipperGotchiRunStateRunning,
    FlipperGotchiRunStateStopping,
    FlipperGotchiRunStateError,
} FlipperGotchiRunState;

typedef enum {
    FlipperGotchiOuterModeAuto,
    /** One-start, unbounded, strictly passive long survey (Issue #1 MVP). */
    FlipperGotchiOuterModeWalk,
    /** Phase 2 manual ESP-SDR actions (receive-only). */
    FlipperGotchiOuterModeSdr,
    FlipperGotchiOuterModeDiscovery,
    FlipperGotchiOuterModeCsi,
    FlipperGotchiOuterModeConnect,
    /** RC1-1: Lab TX policy/status/arm-disarm gate. */
    FlipperGotchiOuterModeLabTx,
    /** RC1-1: Standard low-power Wi-Fi & optional ESP-NOW lab communication. */
    FlipperGotchiOuterModeWifiLab,
    /** RC1-1: Standard low-power BLE Advertising & authenticated GATT lab. */
    FlipperGotchiOuterModeBleLab,
    FlipperGotchiOuterModeUtility,
    FlipperGotchiOuterModeOwnedLink,
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    FlipperGotchiOuterModeActive,
    FlipperGotchiOuterModeProtocolLab,
#endif
    FlipperGotchiOuterModeCount,
} FlipperGotchiOuterMode;

typedef enum {
    FlipperGotchiUiParamNone,
    FlipperGotchiUiParamChannel,
    FlipperGotchiUiParamPrimarySsid,
    FlipperGotchiUiParamPrimaryBssid,
    FlipperGotchiUiParamSecondarySsid,
    FlipperGotchiUiParamSecondaryBssid,
    FlipperGotchiUiParamSecondaryClientMac,
    FlipperGotchiUiParamDuration,
    FlipperGotchiUiParamTargetIp,
    FlipperGotchiUiParamUdpPort,
    FlipperGotchiUiParamTcpPort,
    FlipperGotchiUiParamTcpEnabled,
    FlipperGotchiUiParamLabArmScope,
    FlipperGotchiUiParamLabStaPeerIp,
    FlipperGotchiUiParamLabEchoPort,
    FlipperGotchiUiParamLabStaProto,
    FlipperGotchiUiParamLabStaCount,
    FlipperGotchiUiParamLabBleAuth,
    FlipperGotchiUiParamLabBlePasskey,
    FlipperGotchiUiParamLabBlePeerMac,
    FlipperGotchiUiParamLabBleAddrType,
    FlipperGotchiUiParamLabEspNowEnabled,
    FlipperGotchiUiParamLabEspNowMode,
    FlipperGotchiUiParamLabEspNowPeerMac,
    FlipperGotchiUiParamLabEspNowKey,
    FlipperGotchiUiParamLabEspNowCount,
} FlipperGotchiUiParamKind;

typedef enum {
    FlipperGotchiViewIdMain,
    FlipperGotchiViewIdProfiles,
    FlipperGotchiViewIdHelp,
    FlipperGotchiViewIdTextInput,
} FlipperGotchiViewId;

typedef enum {
    FlipperGotchiProfileEditNone,
    FlipperGotchiProfileEditAddSsid,
    FlipperGotchiProfileEditAddPassword,
    FlipperGotchiProfileEditEditSsid,
    FlipperGotchiProfileEditEditPassword,
    FlipperGotchiProfileEditActiveTargetField,
    FlipperGotchiProfileEditRouterSpeedTargetIp,
    FlipperGotchiProfileEditRouterSpeedUdpPort,
    FlipperGotchiProfileEditRouterSpeedTcpPort,
    FlipperGotchiProfileEditLabField,
} FlipperGotchiProfileEditStage;

#define FLIPPERGOTCHI_WALK_MAX_SCRIPTED_MARKS (16U)
/* Ignore a stop key that arrives immediately after autostart. A long OK press
   in the action menu can emit an extra short OK on release, which otherwise
   stops the run ~40 ms after it starts with no data collected. */
#define FLIPPERGOTCHI_RUN_STOP_DEBOUNCE_MS (500U)

typedef struct {
    bool has_action;
    bool rejected_action;
    bool autostart;
    FlipperGotchiActionKind action;
    uint32_t startup_delay_ms;
    bool has_channel;
    uint8_t channel;
    bool has_dwell;
    uint32_t dwell_ms;
    uint32_t scripted_marks_ms[FLIPPERGOTCHI_WALK_MAX_SCRIPTED_MARKS];
    uint8_t scripted_mark_count;
    bool has_stream;
    char stream_path[160];
    uint32_t stream_offset;
    bool has_bridge;
    uint32_t bridge_baud;
    bool keep_otg_on_exit;
} FlipperGotchiLaunchConfig;

typedef struct {
    bool active;
    uint32_t start_tick;
    uint32_t cycle_count;
    uint32_t dwell_ms;
    uint8_t channel;
    uint16_t aps_seen;
    uint16_t new_aps;
    uint16_t new_in_window;
    uint16_t new_in_session;
    uint16_t known_repeat;
    uint16_t beacons;
    uint16_t probes;
    uint16_t mgmt_frames;
    uint16_t ctrl_frames;
    uint16_t data_frames;
    uint16_t eapol;
    uint16_t fcs_fail_reported;
    uint16_t unique_transmitter_count;
    uint16_t unique_receiver_count;
    int32_t rssi_sum;
    uint16_t rssi_count;
    int16_t rssi_min;
    int16_t rssi_max;
    uint32_t bssid_hashes[FLIPPERGOTCHI_WINDOW_BSSID_HASH_COUNT];
    size_t bssid_hash_count;
} FlipperGotchiWindowStats;

typedef struct {
    FlipperGotchiRunState state;
    uint32_t rx_bytes;
    uint32_t rx_chunks;
    uint32_t telemetry_events;
    uint32_t unique_bssids;
    uint32_t windows;
    uint32_t last_score_x100;
    uint32_t cycle_count;
    uint32_t dwell_ms;
    uint8_t active_channel;
    FlipperGotchiActionKind selected_action;
    FlipperGotchiActionKind running_action;
    FlipperGotchiOuterMode selected_outer_mode;
    bool outer_menu_visible;
    uint16_t beacons;
    uint16_t probes;
    uint16_t mgmt_frames;
    uint16_t ctrl_frames;
    uint16_t data_frames;
    uint16_t eapol_frames;
    uint16_t unique_transmitters;
    uint16_t unique_receivers;
    bool window_rssi_valid;
    int16_t window_rssi_mean;
    int16_t window_rssi_min;
    int16_t window_rssi_max;
    bool link_rssi_valid;
    int16_t link_rssi;
    bool ping_valid;
    uint16_t ping_rtt_ms;
    uint16_t ping_loss_pct;
    bool throughput_valid;
    uint32_t throughput_mbps_x100;
    char mode[FLIPPERGOTCHI_MODE_SIZE];
    char module[FLIPPERGOTCHI_MODE_SIZE];
    char strategy[FLIPPERGOTCHI_STRATEGY_SIZE];
    char status[FLIPPERGOTCHI_STATUS_SIZE];
    bool params_visible;
    uint8_t selected_param_index;
    uint8_t param_count;
    char param_lines[FLIPPERGOTCHI_PARAM_LINE_COUNT][40];
    char raw_label[FLIPPERGOTCHI_LABEL_SIZE];
    char json_label[FLIPPERGOTCHI_LABEL_SIZE];
    char profile[FLIPPERGOTCHI_PROFILE_PREVIEW_SIZE];
    char last_rx[FLIPPERGOTCHI_PREVIEW_SIZE];
    bool lab_view_active;
    char lab_line1[40];
    char lab_line2[40];
    char lab_line3[40];
} FlipperGotchiViewModel;

typedef struct {
    Gui* gui;
    Storage* storage;
    ViewDispatcher* view_dispatcher;
    View* view;
    Submenu* profiles_submenu;
    TextBox* help_text_box;
    TextInput* text_input;
    FuriMutex* io_mutex;
    FuriThread* automation_thread;
    FlipperGotchiUartLink* uart;
    FlipperGotchiHostStream* host_stream;
    FlipperGotchiStorageLog* raw_log;
    FlipperGotchiStorageLog* raw_frame_log;
    FlipperGotchiStorageLog* telemetry_log;
    FlipperGotchiStorageLog* windows_log;
    FlipperGotchiStorageLog* action_log;
    FlipperGotchiWiFiProfiles* wifi_profiles;
    FlipperGotchiRouterSpeedTestConfig speed_test_config;
    FlipperGotchiActiveTargetsConfig active_targets_config;
    FlipperGotchiLabConfig lab_config;
    FlipperGotchiLabState lab_state;
    FlipperGotchiChannelScheduler scheduler;
    FlipperGotchiActionConfig action_config;
    FlipperGotchiAutoPolicyState auto_policy;
    /** Phase-2 belief state: per (instrument class, channel) estimates. */
    FlipperGotchiBelief belief;
    /** Per-action event baseline, so deltas are real counts. */
    uint32_t event_snapshot;
    uint32_t bssid_snapshot;
    /** Channel the current decision was scored against, for belief attribution. */
    uint8_t survey_channel_used;
    /** Mission budget and autonomous stop. */
    FlipperGotchiMissionState mission;
    FlipperGotchiCapabilityState capabilities;
    /** Phase 2 SDR bridge state, populated from FGCAP/FGSDR CONFIG lines. */
    SdrSessionCapability sdr_capabilities;
    FlipperGotchiWindowStats window;
    /** Completed window retained until the Walk Survey trace row is written.
        The standard window writer resets `window`, so reading it after the
        action returns would report zero APs for every walk cycle. */
    FlipperGotchiWindowStats completed_window;
    bool has_completed_window;
    volatile bool stop_requested;
    bool running;
    bool keep_otg_on_exit;
    bool skip_stopscan_on_exit;
    uint32_t run_start_tick;
    /** Shared index for every artifact of the current run. */
    uint32_t log_session_index;
    /** True only while a strategy-independent reference scan is running. */
    bool walk_reference_active;
    bool outer_menu_visible;
    bool params_visible;
    FlipperGotchiOuterMode selected_outer_mode;
    FlipperGotchiActionKind selected_action;
    FlipperGotchiActionKind running_action;
    FlipperGotchiActionKind selected_action_by_mode[FlipperGotchiOuterModeCount];
    uint8_t selected_param_index;
    uint32_t telemetry_events;
    /** Phase-1 health accounting: malformed telemetry lines and the per-cycle
        UART snapshots used to classify timeout / overflow. */
    uint32_t parser_errors;
    uint32_t rx_snapshot;
    uint32_t dropped_snapshot;
    uint32_t rx_consumed_snapshot;
    uint32_t rx_callbacks_snapshot;
    uint32_t parser_snapshot;
    uint32_t sd_written_snapshot;
    uint32_t unique_bssids;
    uint32_t windows;
    uint32_t last_score_x100;
    uint32_t cycle_count;
    /** Walk Survey state (Issue #1). Held in a focused service so the session
        schema, bounded fingerprint sketch and crossover logic stay out of the
        already-large application file. */
    FlipperGotchiWalkSession walk;
    /** Optional unattended MARK schedule from `loader open ... mark=<ms>`.
        Manual Up presses and scripted marks share the same record writer. */
    uint32_t scripted_marks_ms[FLIPPERGOTCHI_WALK_MAX_SCRIPTED_MARKS];
    uint8_t scripted_mark_count;
    uint8_t scripted_mark_next;
    uint32_t dwell_ms;
    uint8_t active_channel;
    uint8_t passive_csi_channel;
    uint32_t dwell_override_ms[FlipperGotchiActionKindCount];
    uint8_t channel_override_by_action[FlipperGotchiActionKindCount];
    bool sniff_target_monitor_active;
    bool sniff_target_seen;
    int sniff_target_rssi;
    uint8_t sniff_target_channel;
    uint32_t session_counter;
    size_t profile_edit_index;
    FlipperGotchiProfileEditStage profile_edit_stage;
    char active_mode[FLIPPERGOTCHI_MODE_SIZE];
    char active_strategy[FLIPPERGOTCHI_STRATEGY_SIZE];
    char active_policy_reason[FLIPPERGOTCHI_POLICY_REASON_SIZE];
    int32_t decision_value_x100;
    int32_t decision_runner_up_x100;
    uint8_t decision_candidate_count;
    uint8_t decision_channel;
    char decision_runner_up_action[24];
    char line_buf[FLIPPERGOTCHI_LINE_SIZE];
    char escaped_ssid[128];
    char escaped_bssid[40];
    char escaped_source[32];
    char escaped_status[64];
    char escaped_detail[128];
    char escaped_ip[32];
    char escaped_gateway[32];
    char telemetry_json[1536];
    char window_json[1152];
    char module_json[2048];
    /** Guards the shared JSON scratch buffers while a line is being streamed.
        CDC writes are chunked and can wait for USB TX completion, so callers
        must not overwrite the source buffer mid-send. */
    FuriMutex* json_mutex;
    char session_id[FLIPPERGOTCHI_SESSION_ID_SIZE];
    char profile_ssid_buf[FLIPPERGOTCHI_WIFI_SSID_SIZE];
    char profile_password_buf[FLIPPERGOTCHI_WIFI_PASSWORD_SIZE];
    FlipperGotchiUiParamKind active_target_edit_kind;
    char active_target_ssid_buf[FLIPPERGOTCHI_TELEMETRY_SSID_SIZE];
    char active_target_bssid_buf[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char active_target_client_mac_buf[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char router_speed_target_ip_buf[FLIPPERGOTCHI_ROUTER_SPEED_TEST_IP_SIZE];
    char router_speed_udp_port_buf[8];
    char router_speed_tcp_port_buf[8];
    FlipperGotchiUiParamKind lab_edit_kind;
    char lab_text_buf[36];
    char lab_ble_passkey[8];
    char lab_espnow_key[36];
    char sniff_target_bssid[FLIPPERGOTCHI_TELEMETRY_BSSID_SIZE];
    char sniff_target_ssid[FLIPPERGOTCHI_WIFI_SSID_SIZE];
    char router_join_ip[FLIPPERGOTCHI_TELEMETRY_IP_SIZE];
    char router_join_gateway[FLIPPERGOTCHI_TELEMETRY_IP_SIZE];
    char router_connect_detail[FLIPPERGOTCHI_TELEMETRY_DETAIL_SIZE];
    size_t line_len;
    uint32_t seen_bssid_hashes[FLIPPERGOTCHI_SEEN_BSSID_HASH_COUNT];
    size_t seen_bssid_hash_count;
    size_t raw_frame_begin_match;
    size_t raw_frame_close_match;
    bool raw_frame_capture_active;
    bool raw_frame_artifact_seen;
    bool raw_frame_truncated;
    bool router_join_ip_seen;
    bool router_join_gateway_seen;
    bool router_session_ready;
    bool startup_recovery_sent;
    bool router_legacy_fallback_active;
    bool router_connect_failed;
    bool router_link_ping_seen;
    bool router_link_ping_ok;
    bool latest_link_rssi_seen;
    int latest_link_rssi;
    bool latest_ping_seen;
    uint16_t latest_ping_rtt_ms;
    uint16_t latest_ping_loss_pct;
    bool latest_speed_test_seen;
    uint32_t latest_speed_test_mbps_x100;
    /** Phase 5: EAPOL frames seen in the most recent capture window, copied out
     *  before the window is finished so the Protocol-Lab loop can verify
     *  handshake evidence without racing the window reset. */
    uint16_t last_eapol_observed;
} FlipperGotchiApp;

static void flippergotchi_profiles_menu_callback(void* context, uint32_t index);

static bool flippergotchi_profile_text_validator(
    const char* text,
    FuriString* error,
    void* context);

static void flippergotchi_refresh_selection_model(
    FlipperGotchiApp* app,
    FlipperGotchiRunState state,
    const char* status_override);

static bool flippergotchi_module_allowlist_ready(
    const FlipperGotchiApp* app,
    FlipperGotchiActionKind module,
    char* reason,
    size_t reason_size);

static char flippergotchi_ascii_lower(char c);
static void flippergotchi_log_tx_locked(
    FlipperGotchiApp* app,
    const char* prefix,
    const char* line);
static bool flippergotchi_action_uses_lab_view(FlipperGotchiActionKind action);
static void flippergotchi_format_lab_lines_locked(
    const FlipperGotchiApp* app,
    char l1[40],
    char l2[40],
    char l3[40]);

static FlipperGotchiApp* flippergotchi_callback_app = NULL;

static const char* flippergotchi_help_text =
    "FlipperGotchi Help\n"
    "\n"
    "Outer menu\n"
    "- Up/Down: mode\n"
    "- OK: open mode\n"
    "- Back: exit app\n"
    "\n"
    "Inner action view\n"
    "- Left/Right: action\n"
    "- OK: start/open\n"
    "- Hold OK: params\n"
    "- Back: outer menu\n"
    "\n"
    "Parameter pane\n"
    "- Up/Down: choose\n"
    "- Left/Right: edit\n"
    "- OK: edit text/start\n"
    "- Back: close pane\n"
    "\n"
    "Running\n"
    "- OK: stop\n"
    "- Back: stop\n"
    "\n"
    "SDR (receive-only)\n"
    "- Spectrum/Power: FFT on ESP32\n"
    "- IQ Snapshot: 2048 samples, CRC-checked\n"
    "- Channel param maps to 2.4 GHz freq\n"
    "\n"
    "Standard Low-Power Lab\n"
    "- Lab TX: Status, Arm (scoped), Disarm\n"
    "- WiFi Lab: ActScan, STA, SoftAP, ESP-NOW\n"
    "- BLE Lab: Adv, GATT Server, GATT Client\n"
    "- Fail-closed on rx_only/disarmed\n"
    "- Hold OK to set scope/peer/port/auth\n"
    "\n"
    "Utility\n"
    "- WiFi Profiles: saved SSIDs\n"
    "- Logs/Session: log path hint\n"
    "- ESPBoot: enter DL mode (keeps 5V)\n"
    "- ESPPwr: cycle 5V OTG rail\n";

static const char* flippergotchi_yes_no(bool value) {
    return value ? "Y" : "N";
}

static const char* flippergotchi_transport_tag(FlipperGotchiActionTransportKind transport_kind) {
    switch(transport_kind) {
    case FlipperGotchiActionTransportPassive:
        return "pass";
    case FlipperGotchiActionTransportRouter:
        return "rout";
    case FlipperGotchiActionTransportActive:
        return "actv";
    case FlipperGotchiActionTransportUtility:
        return "util";
    default:
        return "unk";
    }
}

static const FlipperGotchiActionKind flippergotchi_outer_mode_auto_actions[] = {
    FlipperGotchiActionKindAutoAgent,
    FlipperGotchiActionKindSchedulerBenchmark,
    FlipperGotchiActionKindWalkSurvey,
};

static const FlipperGotchiActionKind flippergotchi_outer_mode_walk_actions[] = {
    FlipperGotchiActionKindWalkSurvey,
    FlipperGotchiActionKindUartStressSink,
};

static const FlipperGotchiActionKind flippergotchi_outer_mode_sdr_actions[] = {
    FlipperGotchiActionKindSdrSpectrum,
    FlipperGotchiActionKindSdrPower,
    FlipperGotchiActionKindSdrSnapshot,
    FlipperGotchiActionKindBleObserver,
    FlipperGotchiActionKindLteScan,
    FlipperGotchiActionKindNrScan,
    FlipperGotchiActionKindR9Sched,
};

static const FlipperGotchiActionKind flippergotchi_outer_mode_discovery_actions[] = {
    FlipperGotchiActionKindApScan,
    FlipperGotchiActionKindBeaconSniffer,
    FlipperGotchiActionKindPacketSniffer,
    FlipperGotchiActionKindTrackedAp,
    FlipperGotchiActionKindTargetedBeaconSniffer,
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    FlipperGotchiActionKindEapolCaptureManual,
#endif
};

static const FlipperGotchiActionKind flippergotchi_outer_mode_csi_actions[] = {
    FlipperGotchiActionKindPassiveCsiSummary,
    FlipperGotchiActionKindPassiveCsiRaw,
    FlipperGotchiActionKindRouterCsiSummary,
    FlipperGotchiActionKindRouterCsiRaw,
};

static const FlipperGotchiActionKind flippergotchi_outer_mode_connect_actions[] = {
    FlipperGotchiActionKindRouterLinkCheck,
    FlipperGotchiActionKindRouterSpeedTest,
};

static const FlipperGotchiActionKind flippergotchi_outer_mode_lab_tx_actions[] = {
    FlipperGotchiActionKindLabTxStatus,
    FlipperGotchiActionKindLabTxArm,
    FlipperGotchiActionKindLabTxDisarm,
};

static const FlipperGotchiActionKind flippergotchi_outer_mode_wifi_lab_actions[] = {
    FlipperGotchiActionKindActiveScan,
    FlipperGotchiActionKindDirectedActiveScan,
    FlipperGotchiActionKindWifiLabSta,
    FlipperGotchiActionKindWifiLabSoftAp,
    FlipperGotchiActionKindEspNowPeer,
};

static const FlipperGotchiActionKind flippergotchi_outer_mode_ble_lab_actions[] = {
    FlipperGotchiActionKindBleLabAdv,
    FlipperGotchiActionKindBleLabGattServer,
    FlipperGotchiActionKindBleLabGattClient,
};

static const FlipperGotchiActionKind flippergotchi_outer_mode_utility_actions[] = {
    FlipperGotchiActionKindEspBootloader,
    FlipperGotchiActionKindEspPowerCycle,
    FlipperGotchiActionKindWiFiProfiles,
    FlipperGotchiActionKindLogsSession,
    FlipperGotchiActionKindHelp,
};

/* Missions (spec §3.2): user-selected, never auto-switched. Each mission mode's
 * first action is its autonomous launcher; the remaining entries are the manual
 * building blocks the mission is allowed to use, selectable by the operator.
 * The mission KIND follows the user's selection — it is never inferred from an
 * observation — so a mission can never silently switch into a different one. */
static const FlipperGotchiActionKind flippergotchi_outer_mode_owned_link_actions[] = {
    FlipperGotchiActionKindOwnedLinkAgent,
    FlipperGotchiActionKindRouterLinkCheck,
    FlipperGotchiActionKindRouterSpeedTest,
    FlipperGotchiActionKindRouterCsiSummary,
};
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
static const FlipperGotchiActionKind flippergotchi_outer_mode_active_actions[] = {
    FlipperGotchiActionKindActiveScan,
    FlipperGotchiActionKindDirectedActiveScan,
    FlipperGotchiActionKindSdrTxTrial,
    FlipperGotchiActionKindEapolCaptureDeauthLab,
    FlipperGotchiActionKindActiveDeauthTrial,
};
static const FlipperGotchiActionKind flippergotchi_outer_mode_protocol_lab_actions[] = {
    FlipperGotchiActionKindProtocolLabAgent,
    FlipperGotchiActionKindEapolCaptureManual,
};
#endif

typedef struct {
    const char* name;
    const char* tag;
    const FlipperGotchiActionKind* actions;
    size_t action_count;
} FlipperGotchiOuterModeDef;

static const FlipperGotchiOuterModeDef flippergotchi_outer_modes[] = {
    [FlipperGotchiOuterModeAuto] =
        {.name = "Auto",
         .tag = "auto",
         .actions = flippergotchi_outer_mode_auto_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_auto_actions)},
    [FlipperGotchiOuterModeWalk] =
        {.name = "Walk",
         .tag = "walk",
         .actions = flippergotchi_outer_mode_walk_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_walk_actions)},
    [FlipperGotchiOuterModeSdr] =
        {.name = "SDR",
         .tag = "sdr",
         .actions = flippergotchi_outer_mode_sdr_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_sdr_actions)},
    [FlipperGotchiOuterModeDiscovery] =
        {.name = "Discovery",
         .tag = "disc",
         .actions = flippergotchi_outer_mode_discovery_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_discovery_actions)},
    [FlipperGotchiOuterModeCsi] =
        {.name = "CSI",
         .tag = "csi",
         .actions = flippergotchi_outer_mode_csi_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_csi_actions)},
    [FlipperGotchiOuterModeConnect] =
        {.name = "Connect",
         .tag = "conn",
         .actions = flippergotchi_outer_mode_connect_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_connect_actions)},
    [FlipperGotchiOuterModeLabTx] =
        {.name = "Lab TX",
         .tag = "labtx",
         .actions = flippergotchi_outer_mode_lab_tx_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_lab_tx_actions)},
    [FlipperGotchiOuterModeWifiLab] =
        {.name = "WiFi Lab",
         .tag = "wlab",
         .actions = flippergotchi_outer_mode_wifi_lab_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_wifi_lab_actions)},
    [FlipperGotchiOuterModeBleLab] =
        {.name = "BLE Lab",
         .tag = "blab",
         .actions = flippergotchi_outer_mode_ble_lab_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_ble_lab_actions)},
    [FlipperGotchiOuterModeUtility] =
        {.name = "Utility",
         .tag = "util",
         .actions = flippergotchi_outer_mode_utility_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_utility_actions)},
    [FlipperGotchiOuterModeOwnedLink] =
        {.name = "Owned Link",
         .tag = "owned",
         .actions = flippergotchi_outer_mode_owned_link_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_owned_link_actions)},
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    [FlipperGotchiOuterModeActive] =
        {.name = "Active (Dev)",
         .tag = "actv",
         .actions = flippergotchi_outer_mode_active_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_active_actions)},
    [FlipperGotchiOuterModeProtocolLab] =
        {.name = "Protocol Lab",
         .tag = "proto",
         .actions = flippergotchi_outer_mode_protocol_lab_actions,
         .action_count = COUNT_OF(flippergotchi_outer_mode_protocol_lab_actions)},
#endif
};

static bool flippergotchi_outer_mode_valid(FlipperGotchiOuterMode mode) {
    return mode < FlipperGotchiOuterModeCount;
}

static FlipperGotchiOuterMode flippergotchi_outer_mode_normalize(FlipperGotchiOuterMode mode) {
    return flippergotchi_outer_mode_valid(mode) ? mode : FlipperGotchiOuterModeAuto;
}

static const FlipperGotchiOuterModeDef*
    flippergotchi_outer_mode_def(FlipperGotchiOuterMode mode) {
    return &flippergotchi_outer_modes[flippergotchi_outer_mode_normalize(mode)];
}

static const char* flippergotchi_outer_mode_name(FlipperGotchiOuterMode mode) {
    return flippergotchi_outer_mode_def(mode)->name;
}

static const char* flippergotchi_outer_mode_tag(FlipperGotchiOuterMode mode) {
    return flippergotchi_outer_mode_def(mode)->tag;
}

static bool flippergotchi_action_in_outer_mode(
    FlipperGotchiActionKind action,
    FlipperGotchiOuterMode mode) {
    const FlipperGotchiOuterModeDef* def = flippergotchi_outer_mode_def(mode);
    for(size_t i = 0; i < def->action_count; i++) {
        if(def->actions[i] == action) {
            return true;
        }
    }
    return false;
}

static FlipperGotchiOuterMode flippergotchi_action_outer_mode(FlipperGotchiActionKind action) {
    for(size_t i = 0; i < FlipperGotchiOuterModeCount; i++) {
        if(flippergotchi_action_in_outer_mode(action, (FlipperGotchiOuterMode)i)) {
            return (FlipperGotchiOuterMode)i;
        }
    }
    return FlipperGotchiOuterModeAuto;
}

static FlipperGotchiActionKind flippergotchi_outer_mode_first_action(FlipperGotchiOuterMode mode) {
    const FlipperGotchiOuterModeDef* def = flippergotchi_outer_mode_def(mode);
    return def->action_count > 0 ? def->actions[0] : FlipperGotchiActionKindAutoAgent;
}

/* Step to the adjacent action in the mode's list.
 * direction = +1 (right) or -1 (left); wraps around in both directions. */
static FlipperGotchiActionKind flippergotchi_outer_mode_adjacent_action(
    FlipperGotchiOuterMode mode,
    FlipperGotchiActionKind current,
    int direction) {
    const FlipperGotchiOuterModeDef* def = flippergotchi_outer_mode_def(mode);
    if(def->action_count == 0) {
        return FlipperGotchiActionKindAutoAgent;
    }

    for(size_t i = 0; i < def->action_count; i++) {
        if(def->actions[i] == current) {
            size_t next = (i + (size_t)(direction > 0 ? 1 : -1) + def->action_count) %
                          def->action_count;
            return def->actions[next];
        }
    }

    return def->actions[0];
}

static FlipperGotchiOuterMode flippergotchi_outer_mode_previous(FlipperGotchiOuterMode mode) {
    mode = flippergotchi_outer_mode_normalize(mode);
    return mode == FlipperGotchiOuterModeAuto ? (FlipperGotchiOuterMode)(FlipperGotchiOuterModeCount - 1U) :
                                                (FlipperGotchiOuterMode)(mode - 1U);
}

static FlipperGotchiOuterMode flippergotchi_outer_mode_next(FlipperGotchiOuterMode mode) {
    mode = flippergotchi_outer_mode_normalize(mode);
    return (FlipperGotchiOuterMode)((mode + 1U) % FlipperGotchiOuterModeCount);
}

/* Map a selected outer mode to its mission. Only the two mission modes change the
 * kind; everything else is a manual single action and keeps the default Survey
 * mission. This is why a mission can never auto-promote: the kind follows the
 * user's selection, it is never inferred from what an action observed. */
static FlipperGotchiMissionKind flippergotchi_outer_mode_mission_kind(
    FlipperGotchiOuterMode mode) {
    switch(flippergotchi_outer_mode_normalize(mode)) {
    case FlipperGotchiOuterModeOwnedLink:
        return FlipperGotchiMissionOwnedLink;
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    case FlipperGotchiOuterModeProtocolLab:
        return FlipperGotchiMissionProtocolLab;
#endif
    default:
        return FlipperGotchiMissionSurvey;
    }
}

static const char* flippergotchi_path_label(const char* path) {
    if(!path || path[0] == '\0') return "";
    const char* slash = strrchr(path, '/');
    return slash ? slash + 1 : path;
}

static void flippergotchi_write_start_debug(FlipperGotchiApp* app, const char* fmt, ...) {
    if(!app || !app->storage || !fmt) return;

    if(!storage_simply_mkdir(app->storage, EXT_PATH("apps_data")) ||
       !storage_simply_mkdir(app->storage, FLIPPERGOTCHI_APP_FOLDER)) {
        return;
    }

    File* file = storage_file_alloc(app->storage);
    if(!file) return;

    if(storage_file_open(file, FLIPPERGOTCHI_START_DEBUG_FILE, FSAM_WRITE, FSOM_OPEN_APPEND)) {
        char line[256];
        va_list args;
        va_start(args, fmt);
        int len = vsnprintf(line, sizeof(line), fmt, args);
        va_end(args);
        if(len > 0) {
            size_t to_write = (size_t)len;
            if(to_write >= sizeof(line)) to_write = sizeof(line) - 1;
            storage_file_write(file, line, to_write);
        }
        storage_file_close(file);
    }

    storage_file_free(file);
}

static const char* flippergotchi_selected_outer_mode_name(const FlipperGotchiApp* app) {
    return app ? flippergotchi_outer_mode_name(app->selected_outer_mode) : "Auto";
}

static const char* flippergotchi_selected_short_name(const FlipperGotchiApp* app) {
    return app ? flippergotchi_action_short_name(app->selected_action) : "";
}

static const char* flippergotchi_selected_strategy(const FlipperGotchiApp* app) {
    return app ? flippergotchi_action_strategy(app->selected_action) : "";
}

static const char* flippergotchi_running_name(const FlipperGotchiApp* app) {
    return app ? flippergotchi_action_name(app->running_action) : "";
}

static const char* flippergotchi_running_short_name(const FlipperGotchiApp* app) {
    return app ? flippergotchi_action_short_name(app->running_action) : "";
}

static bool flippergotchi_equals_case_insensitive(const char* left, const char* right) {
    if(!left || !right) return false;

    while(*left != '\0' && *right != '\0') {
        if(flippergotchi_ascii_lower(*left) != flippergotchi_ascii_lower(*right)) {
            return false;
        }
        left++;
        right++;
    }

    return *left == '\0' && *right == '\0';
}

static bool flippergotchi_parse_bool_token(const char* value) {
    return value && (flippergotchi_equals_case_insensitive(value, "1") ||
                     flippergotchi_equals_case_insensitive(value, "true") ||
                     flippergotchi_equals_case_insensitive(value, "yes") ||
                     flippergotchi_equals_case_insensitive(value, "on"));
}

static bool flippergotchi_is_launch_delimiter(char c) {
    return c == ' ' || c == ',' || c == ';' || c == '\t' || c == '\r' || c == '\n';
}

static uint32_t flippergotchi_parse_u32_token(const char* text, uint32_t fallback) {
    if(!text || text[0] == '\0') {
        return fallback;
    }

    char* end = NULL;
    unsigned long parsed = strtoul(text, &end, 10);
    if(!end || *end != '\0') {
        return fallback;
    }

    return (uint32_t)parsed;
}

static bool flippergotchi_action_from_token(
    const char* token,
    FlipperGotchiActionKind* out_action) {
    if(!token || token[0] == '\0' || !out_action) return false;

    for(uint8_t i = 0; i < FlipperGotchiActionKindCount; i++) {
        FlipperGotchiActionKind kind = (FlipperGotchiActionKind)i;
        if(!flippergotchi_action_is_admitted(kind)) continue;
        if(flippergotchi_equals_case_insensitive(token, flippergotchi_action_short_name(kind)) ||
           flippergotchi_equals_case_insensitive(token, flippergotchi_action_name(kind))) {
            *out_action = kind;
            return true;
        }
    }

#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    if(flippergotchi_equals_case_insensitive(token, "Active Deauth Trial") &&
       flippergotchi_action_is_admitted(FlipperGotchiActionKindActiveDeauthTrial)) {
        *out_action = FlipperGotchiActionKindActiveDeauthTrial;
        return true;
    }
#endif

    return false;
}

static FlipperGotchiLaunchConfig flippergotchi_parse_launch_config(const char* args) {
    FlipperGotchiLaunchConfig config = {
        .has_action = false,
        .rejected_action = false,
        .autostart = false,
        .action = FlipperGotchiActionKindAutoAgent,
        .startup_delay_ms = 2000,
        .has_channel = false,
        .channel = 0,
        .has_dwell = false,
        .dwell_ms = 0,
        .has_stream = false,
        .stream_offset = 0,
        .has_bridge = false,
        .bridge_baud = FLIPPERGOTCHI_UART_BAUD,
        .keep_otg_on_exit = false,
    };

    if(!args || args[0] == '\0') {
        return config;
    }

    char* copy = strdup(args);
    if(!copy) {
        return config;
    }

    char* cursor = copy;
    while(*cursor != '\0') {
        while(flippergotchi_is_launch_delimiter(*cursor)) {
            cursor++;
        }
        if(*cursor == '\0') {
            break;
        }

        char* token = cursor;
        while(*cursor != '\0' && !flippergotchi_is_launch_delimiter(*cursor)) {
            cursor++;
        }
        if(*cursor != '\0') {
            *cursor = '\0';
            cursor++;
        }

        char* equals = strchr(token, '=');
        if(equals) {
            *equals = '\0';
            const char* key = token;
            const char* value = equals + 1;

            if(flippergotchi_equals_case_insensitive(key, "action")) {
                if(flippergotchi_action_from_token(value, &config.action)) {
                    config.has_action = true;
                    config.rejected_action = false;
                } else {
                    config.has_action = false;
                    config.rejected_action = true;
                }
            } else if(
                flippergotchi_equals_case_insensitive(key, "delay") ||
                flippergotchi_equals_case_insensitive(key, "delay_ms")) {
                config.startup_delay_ms = flippergotchi_parse_u32_token(value, config.startup_delay_ms);
            } else if(
                flippergotchi_equals_case_insensitive(key, "channel") ||
                flippergotchi_equals_case_insensitive(key, "ch")) {
                uint32_t channel = flippergotchi_parse_u32_token(value, 0);
                if(channel >= 1 && channel <= 14) {
                    config.has_channel = true;
                    config.channel = (uint8_t)channel;
                }
            } else if(
                flippergotchi_equals_case_insensitive(key, "dwell") ||
                flippergotchi_equals_case_insensitive(key, "dwell_ms")) {
                uint32_t dwell_ms = flippergotchi_parse_u32_token(value, 0);
                if(dwell_ms >= 100U && dwell_ms <= 60000U) {
                    config.has_dwell = true;
                    config.dwell_ms = dwell_ms;
                }
            } else if(
                flippergotchi_equals_case_insensitive(key, "start") ||
                flippergotchi_equals_case_insensitive(key, "run") ||
                flippergotchi_equals_case_insensitive(key, "autostart")) {
                config.autostart = flippergotchi_parse_bool_token(value);
            } else if(
                flippergotchi_equals_case_insensitive(key, "stream") ||
                flippergotchi_equals_case_insensitive(key, "stream_file")) {
                if(value && value[0] != '\0') {
                    snprintf(config.stream_path, sizeof(config.stream_path), "%s", value);
                    config.has_stream = true;
                }
            } else if(
                flippergotchi_equals_case_insensitive(key, "stream_offset") ||
                flippergotchi_equals_case_insensitive(key, "offset")) {
                config.stream_offset = flippergotchi_parse_u32_token(value, 0);
            } else if(flippergotchi_equals_case_insensitive(key, "bridge")) {
                config.has_bridge = flippergotchi_parse_bool_token(value);
            } else if(
                flippergotchi_equals_case_insensitive(key, "baud") ||
                flippergotchi_equals_case_insensitive(key, "bridge_baud")) {
                uint32_t baud = flippergotchi_parse_u32_token(value, FLIPPERGOTCHI_UART_BAUD);
                if(baud >= 9600U && baud <= 921600U) {
                    config.bridge_baud = baud;
                }
            } else if(flippergotchi_equals_case_insensitive(key, "keep_otg")) {
                config.keep_otg_on_exit = flippergotchi_parse_bool_token(value);
            } else if(
                flippergotchi_equals_case_insensitive(key, "mark") ||
                flippergotchi_equals_case_insensitive(key, "mark_ms")) {
                if(config.scripted_mark_count < FLIPPERGOTCHI_WALK_MAX_SCRIPTED_MARKS) {
                    uint32_t mark_ms = flippergotchi_parse_u32_token(value, 0);
                    if(mark_ms > 0) {
                        config.scripted_marks_ms[config.scripted_mark_count++] = mark_ms;
                    }
                }
            }
            continue;
        }

        if(flippergotchi_equals_case_insensitive(token, "start") ||
           flippergotchi_equals_case_insensitive(token, "run") ||
           flippergotchi_equals_case_insensitive(token, "autostart")) {
            config.autostart = true;
            continue;
        }
        if(flippergotchi_equals_case_insensitive(token, "bridge")) {
            config.has_bridge = true;
            continue;
        }
        if(flippergotchi_equals_case_insensitive(token, "keep_otg")) {
            config.keep_otg_on_exit = true;
            continue;
        }

        FlipperGotchiActionKind parsed_action = FlipperGotchiActionKindAutoAgent;
        if(flippergotchi_action_from_token(token, &parsed_action)) {
            config.has_action = true;
            config.rejected_action = false;
            config.action = parsed_action;
        } else {
            config.rejected_action = true;
        }
    }

    if(config.rejected_action) {
        /* Fail-closed: never fall back to autostarting AutoAgent when a caller
           requested an excluded or unknown action via CLI/launch args. */
        config.autostart = false;
    }

    free(copy);
    return config;
}

static void flippergotchi_session_id_new(FlipperGotchiApp* app) {
    app->session_counter++;
    snprintf(
        app->session_id,
        sizeof(app->session_id),
        "%s_%lu",
        flippergotchi_action_transport_name(
            flippergotchi_action_descriptor(app->selected_action)->transport_kind),
        (unsigned long)app->session_counter);
}

static void flippergotchi_profile_preview(
    const FlipperGotchiWiFiProfiles* profiles,
    char* out,
    size_t out_size) {
    if(out_size == 0) return;

    const FlipperGotchiWiFiProfile* profile = flippergotchi_wifi_profiles_selected(profiles);
    if(!profile) {
        snprintf(out, out_size, "%s", "profile:none");
        return;
    }

    size_t ssid_chars = out_size > 9 ? out_size - 9 : 0;
    snprintf(out, out_size, "profile:%.*s", (int)ssid_chars, profile->ssid);
}

static bool flippergotchi_action_supports_channel_param(FlipperGotchiActionKind action) {
    switch(action) {
    case FlipperGotchiActionKindBeaconSniffer:
    case FlipperGotchiActionKindPacketSniffer:
    case FlipperGotchiActionKindActiveScan:
    case FlipperGotchiActionKindPassiveCsiSummary:
    case FlipperGotchiActionKindPassiveCsiRaw:
    case FlipperGotchiActionKindTargetedBeaconSniffer:
    case FlipperGotchiActionKindEapolCaptureManual:
    case FlipperGotchiActionKindEapolCaptureDeauthLab:
    case FlipperGotchiActionKindActiveDeauthTrial:
    case FlipperGotchiActionKindSdrSpectrum:
    case FlipperGotchiActionKindSdrPower:
    case FlipperGotchiActionKindSdrSnapshot:
    case FlipperGotchiActionKindWifiLabSoftAp:
    case FlipperGotchiActionKindEspNowPeer:
        return true;
    default:
        return false;
    }
}

static bool flippergotchi_action_supports_duration_param(FlipperGotchiActionKind action) {
    switch(action) {
    case FlipperGotchiActionKindAutoAgent:
    case FlipperGotchiActionKindSchedulerBenchmark:
    case FlipperGotchiActionKindLabTxStatus:
    case FlipperGotchiActionKindLabTxDisarm:
    case FlipperGotchiActionKindWiFiProfiles:
    case FlipperGotchiActionKindLogsSession:
    case FlipperGotchiActionKindHelp:
        return false;
    default:
        return true;
    }
}

static bool flippergotchi_action_is_router_speed_test(FlipperGotchiActionKind action) {
    return action == FlipperGotchiActionKindRouterSpeedTest;
}

#define flippergotchi_action_supports_tcp_param(a)        flippergotchi_action_is_router_speed_test(a)
#define flippergotchi_action_supports_target_ip_param(a)  flippergotchi_action_is_router_speed_test(a)
#define flippergotchi_action_supports_udp_port_param(a)   flippergotchi_action_is_router_speed_test(a)
#define flippergotchi_action_supports_tcp_port_param(a)   flippergotchi_action_is_router_speed_test(a)

static bool flippergotchi_action_uses_primary_target(FlipperGotchiActionKind action) {
    return action == FlipperGotchiActionKindDirectedActiveScan ||
           action == FlipperGotchiActionKindTargetedBeaconSniffer ||
           action == FlipperGotchiActionKindEapolCaptureManual;
}

#define flippergotchi_action_supports_primary_ssid_param(a)      flippergotchi_action_uses_primary_target(a)
#define flippergotchi_action_supports_primary_bssid_param(a)     flippergotchi_action_uses_primary_target(a)
#define flippergotchi_action_uses_primary_target_channel(a)       flippergotchi_action_uses_primary_target(a)

static bool flippergotchi_action_uses_secondary_target(FlipperGotchiActionKind action) {
    return action == FlipperGotchiActionKindEapolCaptureDeauthLab ||
           action == FlipperGotchiActionKindActiveDeauthTrial;
}

#define flippergotchi_action_supports_secondary_ssid_param(a)           flippergotchi_action_uses_secondary_target(a)
#define flippergotchi_action_supports_secondary_bssid_param(a)           flippergotchi_action_uses_secondary_target(a)
#define flippergotchi_action_supports_secondary_client_mac_param(a)      flippergotchi_action_uses_secondary_target(a)
#define flippergotchi_action_uses_secondary_target_channel(a)           flippergotchi_action_uses_secondary_target(a)

static bool flippergotchi_parameter_kind_is_text(FlipperGotchiUiParamKind kind) {
    return kind == FlipperGotchiUiParamPrimarySsid ||
           kind == FlipperGotchiUiParamPrimaryBssid ||
           kind == FlipperGotchiUiParamSecondarySsid ||
           kind == FlipperGotchiUiParamSecondaryBssid ||
           kind == FlipperGotchiUiParamSecondaryClientMac ||
           kind == FlipperGotchiUiParamTargetIp || kind == FlipperGotchiUiParamUdpPort ||
           kind == FlipperGotchiUiParamTcpPort ||
           kind == FlipperGotchiUiParamLabStaPeerIp ||
           kind == FlipperGotchiUiParamLabEchoPort ||
           kind == FlipperGotchiUiParamLabBlePasskey ||
           kind == FlipperGotchiUiParamLabBlePeerMac ||
           kind == FlipperGotchiUiParamLabEspNowPeerMac ||
           kind == FlipperGotchiUiParamLabEspNowKey;
}

static const char* flippergotchi_action_channel_base_label(FlipperGotchiActionKind action) {
    switch(action) {
    case FlipperGotchiActionKindBeaconSniffer:
    case FlipperGotchiActionKindPacketSniffer:
        return "auto";
    case FlipperGotchiActionKindPassiveCsiSummary:
    case FlipperGotchiActionKindPassiveCsiRaw:
        return "base";
    case FlipperGotchiActionKindDirectedActiveScan:
    case FlipperGotchiActionKindTargetedBeaconSniffer:
    case FlipperGotchiActionKindEapolCaptureManual:
        return "tgt";
    case FlipperGotchiActionKindEapolCaptureDeauthLab:
    case FlipperGotchiActionKindActiveDeauthTrial:
        return "lab";
    case FlipperGotchiActionKindSdrSpectrum:
    case FlipperGotchiActionKindSdrPower:
    case FlipperGotchiActionKindSdrSnapshot:
        return "ch";
    default:
        return "def";
    }
}

static uint32_t flippergotchi_action_duration_max_ms(FlipperGotchiActionKind action) {
    switch(action) {
    case FlipperGotchiActionKindActiveDeauthTrial:
        return FLIPPERGOTCHI_ACTIVE_TRIAL_MAX_MS;
    case FlipperGotchiActionKindTargetedBeaconSniffer:
        return FLIPPERGOTCHI_TARGETED_BEACON_SNIFFER_MAX_MS;
    case FlipperGotchiActionKindEapolCaptureManual:
    case FlipperGotchiActionKindEapolCaptureDeauthLab:
        return FLIPPERGOTCHI_EAPOL_CAPTURE_MAX_MS;
    case FlipperGotchiActionKindBleObserver:
        return 15000U;
    case FlipperGotchiActionKindLabTxArm:
        return FLIPPERGOTCHI_LAB_ARM_MAX_MS;
    case FlipperGotchiActionKindWifiLabSta:
    case FlipperGotchiActionKindWifiLabSoftAp:
    case FlipperGotchiActionKindBleLabGattServer:
    case FlipperGotchiActionKindEspNowPeer:
        return 30000U;
    case FlipperGotchiActionKindBleLabAdv:
        return 5000U;
    case FlipperGotchiActionKindBleLabGattClient:
        return 15000U;
    default:
        return 60000U;
    }
}

static uint32_t flippergotchi_action_default_duration_ms(
    const FlipperGotchiApp* app,
    FlipperGotchiActionKind action) {
    if(action == FlipperGotchiActionKindLabTxArm && app && app->lab_config.arm_duration_ms > 0U) {
        return app->lab_config.arm_duration_ms;
    }
    if(action == FlipperGotchiActionKindRouterSpeedTest) {
        if(app && app->speed_test_config.duration_ms > 0) {
            return app->speed_test_config.duration_ms;
        }
        return 5000U;
    }

    if(action == FlipperGotchiActionKindBeaconSniffer ||
       action == FlipperGotchiActionKindPacketSniffer) {
        if(app) {
            return flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
        }
    }

    uint32_t dwell_ms = flippergotchi_action_dwell_ms(action);
    return dwell_ms > 0 ? dwell_ms : 5000U;
}

static uint32_t flippergotchi_action_effective_duration_ms(
    const FlipperGotchiApp* app,
    FlipperGotchiActionKind action) {
    if(!app || action >= FlipperGotchiActionKindCount) {
        return 5000U;
    }

    uint32_t override_ms = app->dwell_override_ms[action];
    if(override_ms > 0) {
        uint32_t max_ms = flippergotchi_action_duration_max_ms(action);
        if(max_ms > 0 && override_ms > max_ms) {
            override_ms = max_ms;
        }
        return override_ms;
    }

    return flippergotchi_action_default_duration_ms(app, action);
}

static uint8_t flippergotchi_action_preview_channel(
    const FlipperGotchiApp* app,
    FlipperGotchiActionKind action) {
    if(!app) return FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;

    if(action < FlipperGotchiActionKindCount) {
        uint8_t override_channel = app->channel_override_by_action[action];
        if(override_channel >= 1 && override_channel <= 14) {
            return override_channel;
        }
    }

    switch(action) {
    case FlipperGotchiActionKindDirectedActiveScan:
    case FlipperGotchiActionKindTargetedBeaconSniffer:
    case FlipperGotchiActionKindEapolCaptureManual:
        return (app->active_targets_config.primary.channel >= 1 &&
                app->active_targets_config.primary.channel <= 14) ?
                   app->active_targets_config.primary.channel :
                   FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;
    case FlipperGotchiActionKindEapolCaptureDeauthLab:
    case FlipperGotchiActionKindActiveDeauthTrial:
        return (app->active_targets_config.secondary.channel >= 1 &&
                app->active_targets_config.secondary.channel <= 14) ?
                   app->active_targets_config.secondary.channel :
                   FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;
    case FlipperGotchiActionKindPassiveCsiSummary:
    case FlipperGotchiActionKindPassiveCsiRaw:
        return (app->passive_csi_channel >= 1 && app->passive_csi_channel <= 14) ?
                   app->passive_csi_channel :
                   FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;
    case FlipperGotchiActionKindWifiLabSoftAp:
        return (app->lab_config.softap_channel >= 1 && app->lab_config.softap_channel <= 13) ?
                   app->lab_config.softap_channel :
                   11U;
    case FlipperGotchiActionKindEspNowPeer:
        return (app->lab_config.espnow_channel >= 1 && app->lab_config.espnow_channel <= 13) ?
                   app->lab_config.espnow_channel :
                   11U;
    case FlipperGotchiActionKindBeaconSniffer:
    case FlipperGotchiActionKindPacketSniffer: {
        uint8_t channel = flippergotchi_channel_scheduler_current(&app->scheduler);
        return (channel >= 1 && channel <= 14) ? channel : FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;
    }
    default:
        return (app->active_channel >= 1 && app->active_channel <= 14) ? app->active_channel :
                                                                          FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;
    }
}

static size_t flippergotchi_action_parameter_count(
    const FlipperGotchiApp* app,
    FlipperGotchiActionKind action) {
    UNUSED(app);
    size_t count = 0;
    if(action == FlipperGotchiActionKindLabTxArm) count++; /* LabArmScope */
    if(flippergotchi_action_supports_channel_param(action)) count++;
    if(action == FlipperGotchiActionKindWifiLabSta) {
        count += 4U; /* PeerIp, EchoPort, Proto, Count */
    }
    if(action == FlipperGotchiActionKindWifiLabSoftAp) {
        count++; /* EchoPort */
    }
    if(action == FlipperGotchiActionKindBleLabGattServer) {
        count += 2U; /* BleAuth, BlePasskey */
    }
    if(action == FlipperGotchiActionKindBleLabGattClient) {
        count += 4U; /* PeerMac, AddrType, BleAuth, BlePasskey */
    }
    if(action == FlipperGotchiActionKindEspNowPeer) {
        count += 5U; /* Enabled, Mode, PeerMac, Key, Count */
    }
    if(flippergotchi_action_supports_primary_ssid_param(action)) count++;
    if(flippergotchi_action_supports_primary_bssid_param(action)) count++;
    if(flippergotchi_action_supports_secondary_ssid_param(action)) count++;
    if(flippergotchi_action_supports_secondary_bssid_param(action)) count++;
    if(flippergotchi_action_supports_secondary_client_mac_param(action)) count++;
    if(flippergotchi_action_supports_target_ip_param(action)) count++;
    if(flippergotchi_action_supports_udp_port_param(action)) count++;
    if(flippergotchi_action_supports_tcp_port_param(action)) count++;
    if(flippergotchi_action_supports_duration_param(action)) count++;
    if(flippergotchi_action_supports_tcp_param(action)) count++;
    return count;
}

static FlipperGotchiUiParamKind flippergotchi_action_parameter_kind(
    const FlipperGotchiApp* app,
    FlipperGotchiActionKind action,
    size_t index) {
    UNUSED(app);
    size_t cursor = 0;
    if(action == FlipperGotchiActionKindLabTxArm) {
        if(cursor == index) return FlipperGotchiUiParamLabArmScope;
        cursor++;
    }
    if(flippergotchi_action_supports_channel_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamChannel;
        cursor++;
    }
    if(action == FlipperGotchiActionKindWifiLabSta) {
        if(cursor == index) return FlipperGotchiUiParamLabStaPeerIp;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabEchoPort;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabStaProto;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabStaCount;
        cursor++;
    }
    if(action == FlipperGotchiActionKindWifiLabSoftAp) {
        if(cursor == index) return FlipperGotchiUiParamLabEchoPort;
        cursor++;
    }
    if(action == FlipperGotchiActionKindBleLabGattServer) {
        if(cursor == index) return FlipperGotchiUiParamLabBleAuth;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabBlePasskey;
        cursor++;
    }
    if(action == FlipperGotchiActionKindBleLabGattClient) {
        if(cursor == index) return FlipperGotchiUiParamLabBlePeerMac;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabBleAddrType;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabBleAuth;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabBlePasskey;
        cursor++;
    }
    if(action == FlipperGotchiActionKindEspNowPeer) {
        if(cursor == index) return FlipperGotchiUiParamLabEspNowEnabled;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabEspNowMode;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabEspNowPeerMac;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabEspNowKey;
        cursor++;
        if(cursor == index) return FlipperGotchiUiParamLabEspNowCount;
        cursor++;
    }
    if(flippergotchi_action_supports_primary_ssid_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamPrimarySsid;
        cursor++;
    }
    if(flippergotchi_action_supports_primary_bssid_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamPrimaryBssid;
        cursor++;
    }
    if(flippergotchi_action_supports_secondary_ssid_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamSecondarySsid;
        cursor++;
    }
    if(flippergotchi_action_supports_secondary_bssid_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamSecondaryBssid;
        cursor++;
    }
    if(flippergotchi_action_supports_secondary_client_mac_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamSecondaryClientMac;
        cursor++;
    }
    if(flippergotchi_action_supports_target_ip_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamTargetIp;
        cursor++;
    }
    if(flippergotchi_action_supports_udp_port_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamUdpPort;
        cursor++;
    }
    if(flippergotchi_action_supports_tcp_port_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamTcpPort;
        cursor++;
    }
    if(flippergotchi_action_supports_duration_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamDuration;
        cursor++;
    }
    if(flippergotchi_action_supports_tcp_param(action)) {
        if(cursor == index) return FlipperGotchiUiParamTcpEnabled;
    }
    return FlipperGotchiUiParamNone;
}

static size_t flippergotchi_action_parameter_index_clamp(
    const FlipperGotchiApp* app,
    FlipperGotchiActionKind action,
    size_t index) {
    size_t count = flippergotchi_action_parameter_count(app, action);
    if(count == 0) return 0;
    if(index >= count) return count - 1U;
    return index;
}

static void flippergotchi_format_duration_ms(char* out, size_t out_size, uint32_t duration_ms) {
    if(!out || out_size == 0) return;

    if(duration_ms % 1000U == 0U) {
        snprintf(out, out_size, "%lus", (unsigned long)(duration_ms / 1000U));
    } else {
        snprintf(out, out_size, "%lums", (unsigned long)duration_ms);
    }
}

static void flippergotchi_build_parameter_line(
    const FlipperGotchiApp* app,
    FlipperGotchiActionKind action,
    size_t index,
    char* out,
    size_t out_size) {
    if(!out || out_size == 0) return;

    FlipperGotchiUiParamKind kind = flippergotchi_action_parameter_kind(app, action, index);
    char marker = (app && index == app->selected_param_index) ? '>' : ' ';

    if(kind == FlipperGotchiUiParamChannel) {
        uint8_t override_channel =
            (app && action < FlipperGotchiActionKindCount) ? app->channel_override_by_action[action] :
                                                             0U;
        if(override_channel >= 1 && override_channel <= 14) {
            snprintf(out, out_size, "%c Ch: %u", marker, override_channel);
        } else {
            snprintf(
                out,
                out_size,
                "%c Ch: %s %u",
                marker,
                flippergotchi_action_channel_base_label(action),
                flippergotchi_action_preview_channel(app, action));
        }
        return;
    }

    if(kind == FlipperGotchiUiParamDuration) {
        uint32_t default_ms = flippergotchi_action_default_duration_ms(app, action);
        uint32_t effective_ms = flippergotchi_action_effective_duration_ms(app, action);
        char duration_text[16];
        flippergotchi_format_duration_ms(duration_text, sizeof(duration_text), effective_ms);
        snprintf(
            out,
            out_size,
            "%c Time: %s%s",
            marker,
            duration_text,
            (app && action < FlipperGotchiActionKindCount &&
             app->dwell_override_ms[action] == 0 && effective_ms == default_ms) ?
                " def" :
                "");
        return;
    }

    if(kind == FlipperGotchiUiParamPrimarySsid) {
        const char* ssid =
            (app && app->active_targets_config.primary.ssid[0] != '\0') ?
                app->active_targets_config.primary.ssid :
                "unset";
        snprintf(
            out,
            out_size,
            "%c SSID1: %.*s",
            marker,
            30,
            ssid);
        return;
    }

    if(kind == FlipperGotchiUiParamPrimaryBssid) {
        snprintf(
            out,
            out_size,
            "%c BSSID1: %s",
            marker,
            (app && app->active_targets_config.primary.bssid[0] != '\0') ?
                app->active_targets_config.primary.bssid :
                "unset");
        return;
    }

    if(kind == FlipperGotchiUiParamSecondarySsid) {
        const char* ssid =
            (app && app->active_targets_config.secondary.ssid[0] != '\0') ?
                app->active_targets_config.secondary.ssid :
                "unset";
        snprintf(
            out,
            out_size,
            "%c SSID2: %.*s",
            marker,
            30,
            ssid);
        return;
    }

    if(kind == FlipperGotchiUiParamSecondaryBssid) {
        snprintf(
            out,
            out_size,
            "%c BSSID2: %s",
            marker,
            (app && app->active_targets_config.secondary.bssid[0] != '\0') ?
                app->active_targets_config.secondary.bssid :
                "unset");
        return;
    }

    if(kind == FlipperGotchiUiParamSecondaryClientMac) {
        snprintf(
            out,
            out_size,
            "%c CLI2: %s",
            marker,
            (app && app->active_targets_config.secondary.client_mac[0] != '\0') ?
                app->active_targets_config.secondary.client_mac :
                "unset");
        return;
    }

    if(kind == FlipperGotchiUiParamTargetIp) {
        snprintf(
            out,
            out_size,
            "%c IP: %s",
            marker,
            (app && app->speed_test_config.target_ip[0] != '\0') ? app->speed_test_config.target_ip :
                                                                   "unset");
        return;
    }

    if(kind == FlipperGotchiUiParamUdpPort) {
        snprintf(
            out,
            out_size,
            "%c UDP: %u",
            marker,
            (unsigned int)(app ? app->speed_test_config.udp_port : 0U));
        return;
    }

    if(kind == FlipperGotchiUiParamTcpPort) {
        snprintf(
            out,
            out_size,
            "%c TCPP: %u",
            marker,
            (unsigned int)(app ? app->speed_test_config.tcp_port : 0U));
        return;
    }

    if(kind == FlipperGotchiUiParamTcpEnabled) {
        snprintf(
            out,
            out_size,
            "%c TCP: %s",
            marker,
            (app && app->speed_test_config.tcp_enabled) ? "on" : "off");
        return;
    }

    if(kind == FlipperGotchiUiParamLabArmScope) {
        uint32_t mask = flippergotchi_lab_selectable_scope_mask(
            app ? app->lab_config.arm_scope_index : 0U);
        snprintf(out, out_size, "%c Scope: %s", marker, flippergotchi_lab_scope_name(mask));
        return;
    }
    if(kind == FlipperGotchiUiParamLabStaPeerIp) {
        snprintf(
            out,
            out_size,
            "%c PeerIP: %s",
            marker,
            (app && app->lab_config.sta_peer_ip[0] != '\0') ? app->lab_config.sta_peer_ip : "none");
        return;
    }
    if(kind == FlipperGotchiUiParamLabEchoPort) {
        snprintf(
            out,
            out_size,
            "%c Port: %u",
            marker,
            (unsigned int)(app ? app->lab_config.echo_port : FLIPPERGOTCHI_LAB_DEFAULT_PORT));
        return;
    }
    if(kind == FlipperGotchiUiParamLabStaProto) {
        snprintf(
            out,
            out_size,
            "%c Proto: %s",
            marker,
            (app && app->lab_config.sta_use_tcp) ? "tcp" : "udp");
        return;
    }
    if(kind == FlipperGotchiUiParamLabStaCount) {
        snprintf(
            out,
            out_size,
            "%c Count: %u",
            marker,
            (unsigned int)(app ? app->lab_config.sta_echo_count : 3U));
        return;
    }
    if(kind == FlipperGotchiUiParamLabBleAuth) {
        snprintf(
            out,
            out_size,
            "%c Auth: %s",
            marker,
            (app && app->lab_config.ble_auth_mitm) ? "mitm" : "enc");
        return;
    }
    if(kind == FlipperGotchiUiParamLabBlePasskey) {
        snprintf(
            out,
            out_size,
            "%c PIN: %s",
            marker,
            (app && app->lab_ble_passkey[0] != '\0') ? "set(6d)" : "auto");
        return;
    }
    if(kind == FlipperGotchiUiParamLabBlePeerMac) {
        snprintf(
            out,
            out_size,
            "%c Peer: %s",
            marker,
            (app && app->lab_config.ble_peer_mac[0] != '\0') ? app->lab_config.ble_peer_mac :
                                                               "unset");
        return;
    }
    if(kind == FlipperGotchiUiParamLabBleAddrType) {
        snprintf(
            out,
            out_size,
            "%c Addr: %s",
            marker,
            (app && app->lab_config.ble_addr_type != 0U) ? "random" : "public");
        return;
    }
    if(kind == FlipperGotchiUiParamLabEspNowEnabled) {
        snprintf(
            out,
            out_size,
            "%c Gate: %s",
            marker,
            (app && app->lab_config.espnow_enabled) ? "ENABLED" : "off");
        return;
    }
    if(kind == FlipperGotchiUiParamLabEspNowMode) {
        snprintf(
            out,
            out_size,
            "%c Mode: %s",
            marker,
            (app && app->lab_config.espnow_listen) ? "listen" : "ping");
        return;
    }
    if(kind == FlipperGotchiUiParamLabEspNowPeerMac) {
        snprintf(
            out,
            out_size,
            "%c Peer: %s",
            marker,
            (app && app->lab_config.espnow_peer_mac[0] != '\0') ? app->lab_config.espnow_peer_mac :
                                                                  "unset");
        return;
    }
    if(kind == FlipperGotchiUiParamLabEspNowKey) {
        snprintf(
            out,
            out_size,
            "%c Key: %s",
            marker,
            (app && app->lab_espnow_key[0] != '\0') ? "set(ram)" : "unset");
        return;
    }
    if(kind == FlipperGotchiUiParamLabEspNowCount) {
        snprintf(
            out,
            out_size,
            "%c Count: %u",
            marker,
            (unsigned int)(app ? app->lab_config.espnow_count : 5U));
        return;
    }

    snprintf(out, out_size, "%c No editable params", marker);
}

static void flippergotchi_model_apply_parameter_preview(
    FlipperGotchiApp* app,
    FlipperGotchiViewModel* model) {
    if(!app || !model) return;

    model->params_visible = app->params_visible;
    model->selected_param_index = (uint8_t)app->selected_param_index;
    model->param_count = (uint8_t)flippergotchi_action_parameter_count(app, app->selected_action);
    model->active_channel = flippergotchi_action_preview_channel(app, app->selected_action);
    model->dwell_ms = flippergotchi_action_effective_duration_ms(app, app->selected_action);

    for(size_t i = 0; i < FLIPPERGOTCHI_PARAM_LINE_COUNT; i++) {
        model->param_lines[i][0] = '\0';
    }

    size_t count = model->param_count;
    if(count == 0) {
        snprintf(model->param_lines[0], sizeof(model->param_lines[0]), "> No editable params");
        return;
    }

    size_t selected = flippergotchi_action_parameter_index_clamp(
        app, app->selected_action, app->selected_param_index);
    size_t start = 0;
    if(selected >= FLIPPERGOTCHI_PARAM_LINE_COUNT) {
        start = selected + 1U - FLIPPERGOTCHI_PARAM_LINE_COUNT;
    }

    for(size_t row = 0; row < FLIPPERGOTCHI_PARAM_LINE_COUNT && start + row < count; row++) {
        flippergotchi_build_parameter_line(
            app,
            app->selected_action,
            start + row,
            model->param_lines[row],
            sizeof(model->param_lines[row]));
    }
}

static FlipperGotchiUiParamKind flippergotchi_selected_parameter_kind(const FlipperGotchiApp* app) {
    if(!app) return FlipperGotchiUiParamNone;
    return flippergotchi_action_parameter_kind(app, app->selected_action, app->selected_param_index);
}

static void flippergotchi_router_speed_test_config_refresh_valid(
    FlipperGotchiRouterSpeedTestConfig* config) {
    if(!config) return;
    config->valid = config->target_ip[0] != '\0' && config->udp_port > 0U;
}

static void flippergotchi_active_targets_config_refresh(FlipperGotchiApp* app) {
    if(!app) return;
    flippergotchi_active_targets_config_load(app->storage, &app->active_targets_config);
}

static void flippergotchi_active_target_param_ready(void* context) {
    FlipperGotchiApp* app = context;
    if(!app) return;

    if(app->active_target_edit_kind == FlipperGotchiUiParamPrimarySsid) {
        strlcpy(
            app->active_targets_config.primary.ssid,
            app->active_target_ssid_buf,
            sizeof(app->active_targets_config.primary.ssid));
    } else if(app->active_target_edit_kind == FlipperGotchiUiParamPrimaryBssid) {
        strlcpy(
            app->active_targets_config.primary.bssid,
            app->active_target_bssid_buf,
            sizeof(app->active_targets_config.primary.bssid));
    } else if(app->active_target_edit_kind == FlipperGotchiUiParamSecondarySsid) {
        strlcpy(
            app->active_targets_config.secondary.ssid,
            app->active_target_ssid_buf,
            sizeof(app->active_targets_config.secondary.ssid));
    } else if(app->active_target_edit_kind == FlipperGotchiUiParamSecondaryBssid) {
        strlcpy(
            app->active_targets_config.secondary.bssid,
            app->active_target_bssid_buf,
            sizeof(app->active_targets_config.secondary.bssid));
    } else if(app->active_target_edit_kind == FlipperGotchiUiParamSecondaryClientMac) {
        strlcpy(
            app->active_targets_config.secondary.client_mac,
            app->active_target_client_mac_buf,
            sizeof(app->active_targets_config.secondary.client_mac));
    }

    bool ok = flippergotchi_active_targets_config_save(app->storage, &app->active_targets_config);
    app->profile_edit_stage = FlipperGotchiProfileEditNone;
    app->params_visible = true;
    flippergotchi_refresh_selection_model(
        app, FlipperGotchiRunStateIdle, ok ? "Target param saved" : "Target save failed");
    view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdMain);
}

static void flippergotchi_open_active_target_param_editor(
    FlipperGotchiApp* app,
    FlipperGotchiUiParamKind kind) {
    if(!app) return;

    text_input_reset(app->text_input);
    text_input_set_minimum_length(app->text_input, 1);
    text_input_set_validator(app->text_input, flippergotchi_profile_text_validator, app);
    app->profile_edit_stage = FlipperGotchiProfileEditActiveTargetField;
    app->active_target_edit_kind = kind;

    if(kind == FlipperGotchiUiParamPrimarySsid) {
        strlcpy(
            app->active_target_ssid_buf,
            app->active_targets_config.primary.ssid,
            sizeof(app->active_target_ssid_buf));
        text_input_set_header_text(app->text_input, "Primary SSID");
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_active_target_param_ready,
            app,
            app->active_target_ssid_buf,
            sizeof(app->active_target_ssid_buf),
            true);
    } else if(kind == FlipperGotchiUiParamPrimaryBssid) {
        strlcpy(
            app->active_target_bssid_buf,
            app->active_targets_config.primary.bssid,
            sizeof(app->active_target_bssid_buf));
        text_input_set_header_text(app->text_input, "Primary BSSID");
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_active_target_param_ready,
            app,
            app->active_target_bssid_buf,
            sizeof(app->active_target_bssid_buf),
            true);
    } else if(kind == FlipperGotchiUiParamSecondarySsid) {
        strlcpy(
            app->active_target_ssid_buf,
            app->active_targets_config.secondary.ssid,
            sizeof(app->active_target_ssid_buf));
        text_input_set_header_text(app->text_input, "Lab SSID");
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_active_target_param_ready,
            app,
            app->active_target_ssid_buf,
            sizeof(app->active_target_ssid_buf),
            true);
    } else if(kind == FlipperGotchiUiParamSecondaryBssid) {
        strlcpy(
            app->active_target_bssid_buf,
            app->active_targets_config.secondary.bssid,
            sizeof(app->active_target_bssid_buf));
        text_input_set_header_text(app->text_input, "Lab BSSID");
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_active_target_param_ready,
            app,
            app->active_target_bssid_buf,
            sizeof(app->active_target_bssid_buf),
            true);
    } else if(kind == FlipperGotchiUiParamSecondaryClientMac) {
        strlcpy(
            app->active_target_client_mac_buf,
            app->active_targets_config.secondary.client_mac,
            sizeof(app->active_target_client_mac_buf));
        text_input_set_header_text(app->text_input, "Lab Client MAC");
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_active_target_param_ready,
            app,
            app->active_target_client_mac_buf,
            sizeof(app->active_target_client_mac_buf),
            true);
    } else {
        return;
    }

    view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdTextInput);
}

static void flippergotchi_router_speed_param_ready(void* context) {
    FlipperGotchiApp* app = context;
    if(!app) return;

    if(app->profile_edit_stage == FlipperGotchiProfileEditRouterSpeedTargetIp) {
        strlcpy(
            app->speed_test_config.target_ip,
            app->router_speed_target_ip_buf,
            sizeof(app->speed_test_config.target_ip));
    } else if(app->profile_edit_stage == FlipperGotchiProfileEditRouterSpeedUdpPort) {
        app->speed_test_config.udp_port =
            (uint16_t)strtoul(app->router_speed_udp_port_buf, NULL, 10);
    } else if(app->profile_edit_stage == FlipperGotchiProfileEditRouterSpeedTcpPort) {
        app->speed_test_config.tcp_port =
            (uint16_t)strtoul(app->router_speed_tcp_port_buf, NULL, 10);
    }

    flippergotchi_router_speed_test_config_refresh_valid(&app->speed_test_config);
    bool ok = flippergotchi_router_speed_test_config_save(app->storage, &app->speed_test_config);
    app->profile_edit_stage = FlipperGotchiProfileEditNone;
    app->params_visible = true;
    flippergotchi_refresh_selection_model(
        app, FlipperGotchiRunStateIdle, ok ? "RSpeed param saved" : "RSpeed save failed");
    view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdMain);
}

static void flippergotchi_open_router_speed_param_editor(
    FlipperGotchiApp* app,
    FlipperGotchiUiParamKind kind) {
    if(!app) return;

    text_input_reset(app->text_input);
    text_input_set_minimum_length(app->text_input, 1);
    text_input_set_validator(app->text_input, flippergotchi_profile_text_validator, app);

    if(kind == FlipperGotchiUiParamTargetIp) {
        app->profile_edit_stage = FlipperGotchiProfileEditRouterSpeedTargetIp;
        strlcpy(
            app->router_speed_target_ip_buf,
            app->speed_test_config.target_ip,
            sizeof(app->router_speed_target_ip_buf));
        text_input_set_header_text(app->text_input, "RSpeed Target IP");
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_router_speed_param_ready,
            app,
            app->router_speed_target_ip_buf,
            sizeof(app->router_speed_target_ip_buf),
            true);
    } else if(kind == FlipperGotchiUiParamUdpPort) {
        app->profile_edit_stage = FlipperGotchiProfileEditRouterSpeedUdpPort;
        snprintf(
            app->router_speed_udp_port_buf,
            sizeof(app->router_speed_udp_port_buf),
            "%u",
            (unsigned int)app->speed_test_config.udp_port);
        text_input_set_header_text(app->text_input, "RSpeed UDP Port");
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_router_speed_param_ready,
            app,
            app->router_speed_udp_port_buf,
            sizeof(app->router_speed_udp_port_buf),
            true);
    } else if(kind == FlipperGotchiUiParamTcpPort) {
        app->profile_edit_stage = FlipperGotchiProfileEditRouterSpeedTcpPort;
        snprintf(
            app->router_speed_tcp_port_buf,
            sizeof(app->router_speed_tcp_port_buf),
            "%u",
            (unsigned int)app->speed_test_config.tcp_port);
        text_input_set_header_text(app->text_input, "RSpeed TCP Port");
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_router_speed_param_ready,
            app,
            app->router_speed_tcp_port_buf,
            sizeof(app->router_speed_tcp_port_buf),
            true);
    } else {
        return;
    }

    view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdTextInput);
}

static void flippergotchi_lab_param_ready(void* context) {
    FlipperGotchiApp* app = context;
    if(!app) return;

    bool save_sd = true;
    if(app->lab_edit_kind == FlipperGotchiUiParamLabStaPeerIp) {
        strlcpy(
            app->lab_config.sta_peer_ip,
            app->lab_text_buf,
            sizeof(app->lab_config.sta_peer_ip));
    } else if(app->lab_edit_kind == FlipperGotchiUiParamLabEchoPort) {
        unsigned long v = strtoul(app->lab_text_buf, NULL, 10);
        if(v >= 1024UL && v <= 65535UL) {
            app->lab_config.echo_port = (uint16_t)v;
        }
    } else if(app->lab_edit_kind == FlipperGotchiUiParamLabBlePeerMac) {
        strlcpy(
            app->lab_config.ble_peer_mac,
            app->lab_text_buf,
            sizeof(app->lab_config.ble_peer_mac));
    } else if(app->lab_edit_kind == FlipperGotchiUiParamLabEspNowPeerMac) {
        strlcpy(
            app->lab_config.espnow_peer_mac,
            app->lab_text_buf,
            sizeof(app->lab_config.espnow_peer_mac));
    } else if(app->lab_edit_kind == FlipperGotchiUiParamLabBlePasskey) {
        strlcpy(app->lab_ble_passkey, app->lab_text_buf, sizeof(app->lab_ble_passkey));
        save_sd = false; /* Keep ephemeral PIN in RAM only. */
    } else if(app->lab_edit_kind == FlipperGotchiUiParamLabEspNowKey) {
        strlcpy(app->lab_espnow_key, app->lab_text_buf, sizeof(app->lab_espnow_key));
        save_sd = false; /* Keep auth key in RAM only (never persist secret). */
    }

    bool ok = save_sd ? flippergotchi_lab_config_save(app->storage, &app->lab_config) : true;
    memset(app->lab_text_buf, 0, sizeof(app->lab_text_buf));
    app->profile_edit_stage = FlipperGotchiProfileEditNone;
    app->params_visible = true;
    flippergotchi_refresh_selection_model(
        app, FlipperGotchiRunStateIdle, ok ? "Lab param saved" : "Lab save failed");
    view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdMain);
}

static void flippergotchi_open_lab_param_editor(
    FlipperGotchiApp* app,
    FlipperGotchiUiParamKind kind) {
    if(!app) return;

    text_input_reset(app->text_input);
    text_input_set_validator(app->text_input, flippergotchi_profile_text_validator, app);
    app->profile_edit_stage = FlipperGotchiProfileEditLabField;
    app->lab_edit_kind = kind;
    memset(app->lab_text_buf, 0, sizeof(app->lab_text_buf));

    if(kind == FlipperGotchiUiParamLabStaPeerIp) {
        text_input_set_minimum_length(app->text_input, 0);
        strlcpy(app->lab_text_buf, app->lab_config.sta_peer_ip, sizeof(app->lab_text_buf));
        text_input_set_header_text(app->text_input, "Echo Peer IPv4");
    } else if(kind == FlipperGotchiUiParamLabEchoPort) {
        text_input_set_minimum_length(app->text_input, 4);
        snprintf(
            app->lab_text_buf, sizeof(app->lab_text_buf), "%u", (unsigned int)app->lab_config.echo_port);
        text_input_set_header_text(app->text_input, "Echo Port (1024-65535)");
    } else if(kind == FlipperGotchiUiParamLabBlePeerMac) {
        text_input_set_minimum_length(app->text_input, 17);
        strlcpy(app->lab_text_buf, app->lab_config.ble_peer_mac, sizeof(app->lab_text_buf));
        text_input_set_header_text(app->text_input, "BLE Peer MAC");
    } else if(kind == FlipperGotchiUiParamLabBlePasskey) {
        text_input_set_minimum_length(app->text_input, 0);
        strlcpy(app->lab_text_buf, app->lab_ble_passkey, sizeof(app->lab_text_buf));
        text_input_set_header_text(app->text_input, "BLE 6-digit PIN (RAM)");
    } else if(kind == FlipperGotchiUiParamLabEspNowPeerMac) {
        text_input_set_minimum_length(app->text_input, 17);
        strlcpy(app->lab_text_buf, app->lab_config.espnow_peer_mac, sizeof(app->lab_text_buf));
        text_input_set_header_text(app->text_input, "ESP-NOW Peer MAC");
    } else if(kind == FlipperGotchiUiParamLabEspNowKey) {
        text_input_set_minimum_length(app->text_input, 8);
        strlcpy(app->lab_text_buf, app->lab_espnow_key, sizeof(app->lab_text_buf));
        text_input_set_header_text(app->text_input, "ESP-NOW Key (RAM)");
    } else {
        return;
    }

    text_input_set_result_callback(
        app->text_input,
        flippergotchi_lab_param_ready,
        app,
        app->lab_text_buf,
        sizeof(app->lab_text_buf),
        true);
    view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdTextInput);
}

static void flippergotchi_host_stream_send_locked(FlipperGotchiApp* app, const char* line) {
    if(!app || !app->host_stream || !line || line[0] == '\0') {
        return;
    }

    flippergotchi_host_stream_send_line_wait(
        app->host_stream, line, FLIPPERGOTCHI_HOST_STREAM_MIRROR_TIMEOUT_MS);
}

/* Write a formatted JSON line to a storage log and mirror it to the host stream.
 * Used by telemetry, window, and module-metadata writers. */
static void flippergotchi_write_json_and_stream(
    FlipperGotchiApp* app,
    FlipperGotchiStorageLog* log,
    char* buf,
    size_t buf_size,
    const char* fmt,
    ...) {
    if(!app || !app->json_mutex || !log || !flippergotchi_storage_log_is_open(log)) return;

    furi_mutex_acquire(app->json_mutex, FuriWaitForever);

    va_list args;
    va_start(args, fmt);
    int len = vsnprintf(buf, buf_size, fmt, args);
    va_end(args);

    if(len > 0) {
        size_t to_write = (size_t)len;
        if(to_write >= buf_size) to_write = buf_size - 1;
        flippergotchi_storage_log_write(log, (const uint8_t*)buf, to_write);
        flippergotchi_host_stream_send_locked(app, buf);
    }

    furi_mutex_release(app->json_mutex);
}

/* Explicit radio-cleanup event. The privileged-agent lesson is that teardown
 * must be observable: a stop is not "done" until the radio worker path and the
 * expected idle/disconnect state are recorded. */
static void flippergotchi_write_radio_state_locked(
    FlipperGotchiApp* app,
    const char* event,
    const char* reason,
    bool stop_command_sent,
    bool router_teardown_by_worker,
    const char* disconnect_command) {
    if(!app || !flippergotchi_storage_log_is_open(app->action_log)) return;
    const FlipperGotchiActionDescriptor* descriptor =
        flippergotchi_action_descriptor(app->running_action);
    const char* transport =
        descriptor ? flippergotchi_action_transport_name(descriptor->transport_kind) : "unknown";
    char line[384];
    const char* phase = strcmp(event, "startup-recovery") == 0 ? "startup" : "cleanup";
    flippergotchi_write_json_and_stream(
        app,
        app->action_log,
        line,
        sizeof(line),
        "{\"type\":\"radio_state\",\"phase\":\"%s\",\"event\":\"%s\","
        "\"reason\":\"%s\",\"transport_kind\":\"%s\","
        "\"stop_command_sent\":%s,\"router_teardown_by_worker\":%s,"
        "\"disconnect_command\":\"%s\",\"tick\":%lu}\n",
        phase,
        event,
        reason,
        transport,
        bool_str(stop_command_sent),
        bool_str(router_teardown_by_worker),
        disconnect_command ? disconnect_command : "",
        (unsigned long)furi_get_tick());
}

static const char* flippergotchi_idle_default_status(const FlipperGotchiApp* app) {
    if(!app) {
        return "";
    }

    if(app->outer_menu_visible) {
        return "Select mode, OK open";
    }

    if(app->params_visible) {
        if(flippergotchi_action_parameter_count(app, app->selected_action) == 0) {
            return "No editable params";
        }
        return flippergotchi_parameter_kind_is_text(flippergotchi_selected_parameter_kind(app)) ?
                   "Params: OK edit text" :
                   "Params: U/D sel L/R edit";
    }

    return flippergotchi_action_name(app->selected_action);
}

static void flippergotchi_model_apply_selection(
    FlipperGotchiApp* app,
    FlipperGotchiViewModel* model,
    const char* profile_preview,
    const char* status_override) {
    if(!app || !model) {
        return;
    }

    model->selected_outer_mode = app->selected_outer_mode;
    model->outer_menu_visible = app->outer_menu_visible;
    model->selected_action = app->selected_action;
    model->running_action = app->running_action;
        strlcpy(model->mode, flippergotchi_selected_outer_mode_name(app), sizeof(model->mode));
        strlcpy(model->module, flippergotchi_selected_short_name(app), sizeof(model->module));
        strlcpy(model->strategy, flippergotchi_selected_strategy(app), sizeof(model->strategy));
        strlcpy(
            model->status,
            status_override ? status_override : flippergotchi_idle_default_status(app),
            sizeof(model->status));
    if(profile_preview) {
        strlcpy(model->profile, profile_preview, sizeof(model->profile));
    }
}

static void flippergotchi_refresh_selection_model(
    FlipperGotchiApp* app,
    FlipperGotchiRunState state,
    const char* status_override) {
    char profile_preview[FLIPPERGOTCHI_PROFILE_PREVIEW_SIZE];
    flippergotchi_profile_preview(app->wifi_profiles, profile_preview, sizeof(profile_preview));

    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->state = state;
            flippergotchi_model_apply_selection(app, model, profile_preview, status_override);
            flippergotchi_model_apply_parameter_preview(app, model);
        },
        true);
}

static void flippergotchi_model_set_status(
    FlipperGotchiApp* app,
    FlipperGotchiRunState state,
    const char* status) {
    char profile_preview[FLIPPERGOTCHI_PROFILE_PREVIEW_SIZE];
    flippergotchi_profile_preview(app->wifi_profiles, profile_preview, sizeof(profile_preview));

    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->state = state;
            flippergotchi_model_apply_selection(app, model, profile_preview, status);
        strlcpy(
            model->raw_label,
            flippergotchi_path_label(flippergotchi_storage_log_path(app->raw_log)),
            sizeof(model->raw_label));
        strlcpy(
            model->json_label,
            flippergotchi_path_label(flippergotchi_storage_log_path(app->telemetry_log)),
            sizeof(model->json_label));
        },
        true);
}

static void flippergotchi_model_reset_counts(FlipperGotchiApp* app) {
    char profile_preview[FLIPPERGOTCHI_PROFILE_PREVIEW_SIZE];
    flippergotchi_profile_preview(app->wifi_profiles, profile_preview, sizeof(profile_preview));

    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->rx_bytes = 0;
            model->rx_chunks = 0;
            model->telemetry_events = 0;
            model->unique_bssids = 0;
            model->windows = 0;
            model->last_score_x100 = 0;
            model->cycle_count = 0;
            model->dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
            model->active_channel = flippergotchi_channel_scheduler_current(&app->scheduler);
            model->beacons = 0;
            model->probes = 0;
            model->mgmt_frames = 0;
            model->ctrl_frames = 0;
            model->data_frames = 0;
            model->eapol_frames = 0;
            model->unique_transmitters = 0;
            model->unique_receivers = 0;
            model->window_rssi_valid = false;
            model->window_rssi_mean = 0;
            model->window_rssi_min = 0;
            model->window_rssi_max = 0;
            model->link_rssi_valid = false;
            model->link_rssi = 0;
            model->ping_valid = false;
            model->ping_rtt_ms = 0;
            model->ping_loss_pct = 0;
            model->throughput_valid = false;
            model->throughput_mbps_x100 = 0;
            flippergotchi_model_apply_selection(app, model, profile_preview, NULL);
            flippergotchi_model_apply_parameter_preview(app, model);
            model->last_rx[0] = '\0';
            model->lab_view_active = false;
            model->lab_line1[0] = '\0';
            model->lab_line2[0] = '\0';
            model->lab_line3[0] = '\0';
        },
        true);
}

static void flippergotchi_copy_printable_tail(
    char* dest,
    size_t dest_size,
    const uint8_t* data,
    size_t len) {
    if(dest_size == 0) return;

    char temp[FLIPPERGOTCHI_PREVIEW_SIZE];
    size_t temp_len = 0;

    for(size_t i = 0; i < len; i++) {
        char c = (char)data[i];
        if(c == '\r' || c == '\n') {
            c = ' ';
        } else if(c < ' ' || c > '~') {
            c = '.';
        }

        if(temp_len + 1 < sizeof(temp)) {
            temp[temp_len++] = c;
        } else {
            memmove(temp, temp + 1, sizeof(temp) - 2);
            temp[sizeof(temp) - 2] = c;
            temp_len = sizeof(temp) - 1;
        }
    }

    temp[temp_len] = '\0';
    snprintf(dest, dest_size, "%s", temp);
}

static const char*
    flippergotchi_telemetry_kind_name(FlipperGotchiTelemetryKind kind) {
    switch(kind) {
    case FlipperGotchiTelemetryKindBeacon:
        return "beacon";
    case FlipperGotchiTelemetryKindScanAp:
        return "scan_ap";
    case FlipperGotchiTelemetryKindActiveScanAp:
        return "active_scan_ap";
    case FlipperGotchiTelemetryKindPacketSummary:
        return "packet_summary";
    case FlipperGotchiTelemetryKindCsiSummary:
        return "csi_summary";
    case FlipperGotchiTelemetryKindLinkRssi:
        return "link_rssi";
    case FlipperGotchiTelemetryKindLinkPing:
        return "link_ping";
    case FlipperGotchiTelemetryKindSpeedTest:
        return "speed_test";
    case FlipperGotchiTelemetryKindWifiStatus:
        return "wifi_status";
    case FlipperGotchiTelemetryKindWifiEvent:
        return "wifi_event";
    case FlipperGotchiTelemetryKindCapabilities:
        return "fgcap";
    case FlipperGotchiTelemetryKindBleSummary:
        return "ble_summary";
    case FlipperGotchiTelemetryKindCellSummary:
        return "cell_summary";
    case FlipperGotchiTelemetryKindSdrTxSummary:
        return "sdr_tx_summary";
    case FlipperGotchiTelemetryKindR9SchedSummary:
        return "r9_sched_summary";
    default:
        return "unknown";
    }
}

static bool flippergotchi_telemetry_is_ap_event(const FlipperGotchiTelemetry* telemetry) {
    if(!telemetry) return false;
    switch(telemetry->kind) {
    case FlipperGotchiTelemetryKindBeacon:
    case FlipperGotchiTelemetryKindScanAp:
    case FlipperGotchiTelemetryKindActiveScanAp:
        return true;
    default:
        return false;
    }
}

static const char* flippergotchi_telemetry_rssi_kind(const FlipperGotchiTelemetry* telemetry) {
    if(!telemetry) return "none";

    switch(telemetry->kind) {
    case FlipperGotchiTelemetryKindLinkRssi:
    case FlipperGotchiTelemetryKindLinkPing:
    case FlipperGotchiTelemetryKindSpeedTest:
        return "link";
    case FlipperGotchiTelemetryKindBeacon:
    case FlipperGotchiTelemetryKindScanAp:
    case FlipperGotchiTelemetryKindActiveScanAp:
    case FlipperGotchiTelemetryKindPacketSummary:
    case FlipperGotchiTelemetryKindCsiSummary:
        return "observed";
    default:
        return "none";
    }
}

static char flippergotchi_ascii_lower(char c) {
    if(c >= 'A' && c <= 'Z') return c + ('a' - 'A');
    return c;
}

static bool flippergotchi_contains_case_insensitive(const char* text, const char* needle) {
    if(!text || !needle || needle[0] == '\0') return false;

    for(size_t i = 0; text[i] != '\0'; i++) {
        size_t j = 0;
        while(needle[j] != '\0' && text[i + j] != '\0' &&
              flippergotchi_ascii_lower(text[i + j]) ==
                  flippergotchi_ascii_lower(needle[j])) {
            j++;
        }
        if(needle[j] == '\0') return true;
    }

    return false;
}

static bool flippergotchi_should_mirror_start_debug_line(const char* line) {
    static const char* const markers[] = {
        "FGCAP ", "CSI_DEBUG", "CSI_STATUS", "CSI_ROUTER STATUS:",
        "WIFI_STATUS ", "WIFI_EVENT ", "RSSI_LINK ",
        "Starting passive CSI capture", "Starting router CSI capture",
    };
    if(!line || line[0] == '\0') return false;
    for(size_t i = 0; i < COUNT_OF(markers); i++) {
        if(flippergotchi_contains_case_insensitive(line, markers[i])) return true;
    }
    return false;
}

static void flippergotchi_router_link_state_reset_locked(FlipperGotchiApp* app) {
    app->router_join_ip[0] = '\0';
    app->router_join_gateway[0] = '\0';
    app->router_join_ip_seen = false;
    app->router_join_gateway_seen = false;
    app->router_session_ready = false;
    app->router_connect_failed = false;
    app->router_connect_detail[0] = '\0';
    app->router_link_ping_seen = false;
    app->router_link_ping_ok = false;
    app->latest_link_rssi_seen = false;
    app->latest_link_rssi = 0;
    app->latest_ping_seen = false;
    app->latest_ping_rtt_ms = 0;
    app->latest_ping_loss_pct = 0;
    app->latest_speed_test_seen = false;
    app->latest_speed_test_mbps_x100 = 0;
}

static void flippergotchi_copy_compact_token(
    char* dest,
    size_t dest_size,
    const char* start) {
    if(!dest || dest_size == 0) return;

    dest[0] = '\0';
    if(!start) return;

    while(*start == ' ' || *start == '\t') {
        start++;
    }

    size_t len = 0;
    while(start[len] != '\0' && start[len] != ' ' && start[len] != '\t' && start[len] != '\r' &&
          start[len] != '\n') {
        len++;
    }

    if(len >= dest_size) len = dest_size - 1;
    memcpy(dest, start, len);
    dest[len] = '\0';
}

static void flippergotchi_router_link_observe_raw_line_locked(
    FlipperGotchiApp* app,
    const char* line) {
    if(!app || !line || line[0] == '\0') return;

    const char* ip_start = strstr(line, "IP address:");
    if(ip_start) {
        ip_start += strlen("IP address:");
        flippergotchi_copy_compact_token(
            app->router_join_ip, sizeof(app->router_join_ip), ip_start);
        app->router_join_ip_seen = app->router_join_ip[0] != '\0';
    }

    const char* gateway_start = strstr(line, "Gateway:");
    if(gateway_start) {
        gateway_start += strlen("Gateway:");
        flippergotchi_copy_compact_token(
            app->router_join_gateway, sizeof(app->router_join_gateway), gateway_start);
        app->router_join_gateway_seen = app->router_join_gateway[0] != '\0';
    }

    if(flippergotchi_contains_case_insensitive(line, "connect_failed") ||
       flippergotchi_contains_case_insensitive(line, "connection failed") ||
       flippergotchi_contains_case_insensitive(line, "unable to connect")) {
        app->router_connect_failed = true;
        snprintf(
            app->router_connect_detail,
            sizeof(app->router_connect_detail),
            "%.*s",
            (int)(sizeof(app->router_connect_detail) - 1),
            line);
    }

    if(app->router_join_ip_seen && app->router_join_gateway_seen) {
        app->router_session_ready = true;
    }
}

static void flippergotchi_router_link_observe_telemetry_locked(
    FlipperGotchiApp* app,
    const FlipperGotchiTelemetry* telemetry) {
    if(!app || !telemetry || !telemetry->valid) return;

    if((telemetry->kind == FlipperGotchiTelemetryKindWifiStatus ||
        telemetry->kind == FlipperGotchiTelemetryKindLinkRssi) &&
       telemetry->ip[0] != '\0') {
        strlcpy(app->router_join_ip, telemetry->ip, sizeof(app->router_join_ip));
        app->router_join_ip_seen = true;
    }

    if(telemetry->kind == FlipperGotchiTelemetryKindWifiStatus && telemetry->gateway[0] != '\0') {
        strlcpy(app->router_join_gateway, telemetry->gateway, sizeof(app->router_join_gateway));
        app->router_join_gateway_seen = true;
    }

    if(telemetry->kind == FlipperGotchiTelemetryKindWifiStatus && telemetry->session_active) {
        app->router_session_ready = app->router_join_ip_seen || app->router_join_gateway_seen;
    }

    if(telemetry->kind == FlipperGotchiTelemetryKindWifiEvent &&
       (flippergotchi_equals_case_insensitive(telemetry->status, "CONNECT_FAILED") ||
        flippergotchi_equals_case_insensitive(telemetry->status, "RECONNECT_FAILED"))) {
        app->router_connect_failed = true;
        if(telemetry->detail[0] != '\0') {
        strlcpy(app->router_connect_detail, telemetry->detail, sizeof(app->router_connect_detail));
        }
    }

    if(telemetry->kind == FlipperGotchiTelemetryKindLinkPing) {
        app->router_link_ping_seen = true;
        app->router_link_ping_ok =
            telemetry->loss_pct < 100 &&
            !flippergotchi_equals_case_insensitive(telemetry->target_ip, "none") &&
            !flippergotchi_equals_case_insensitive(telemetry->target_ip, "invalid");
        app->latest_ping_seen = true;
        app->latest_ping_rtt_ms = telemetry->rtt_ms;
        app->latest_ping_loss_pct = telemetry->loss_pct;
    }

    if(telemetry->kind == FlipperGotchiTelemetryKindLinkRssi) {
        app->latest_link_rssi_seen = true;
        app->latest_link_rssi = telemetry->rssi;
    }

    if(telemetry->kind == FlipperGotchiTelemetryKindSpeedTest) {
        app->latest_speed_test_seen = telemetry->throughput_mbps_x100 > 0;
        app->latest_speed_test_mbps_x100 = telemetry->throughput_mbps_x100;
    }
}

static bool flippergotchi_router_link_ready_locked(
    const FlipperGotchiApp* app,
    bool require_gateway) {
    if(!app) return false;
    if(require_gateway) {
        return app->router_join_ip_seen && app->router_join_gateway_seen;
    }
    return app->router_join_ip_seen || app->router_session_ready;
}

static bool flippergotchi_wait_for_router_link_ready(
    FlipperGotchiApp* app,
    uint32_t timeout_ms,
    bool require_gateway) {
    uint32_t waited = 0;
    while(waited < timeout_ms) {
        if(app->stop_requested) return false;

        bool ready = false;
        bool failed = false;
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        ready = flippergotchi_router_link_ready_locked(app, require_gateway);
        failed = app->router_connect_failed;
        furi_mutex_release(app->io_mutex);

        if(ready) return true;
        if(failed) return false;

        uint32_t step = MIN(100UL, timeout_ms - waited);
        furi_delay_ms(step);
        waited += step;
    }

    return false;
}

static bool flippergotchi_wait_for_link_ping_result(FlipperGotchiApp* app, uint32_t timeout_ms) {
    uint32_t waited = 0;
    while(waited < timeout_ms) {
        if(app->stop_requested) return false;

        bool seen = false;
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        seen = app->router_link_ping_seen;
        furi_mutex_release(app->io_mutex);

        if(seen) return true;

        uint32_t step = MIN(100UL, timeout_ms - waited);
        furi_delay_ms(step);
        waited += step;
    }

    return false;
}

static void flippergotchi_log_router_link_snapshot(
    FlipperGotchiApp* app,
    const char* prefix) {
    bool ip_seen = false;
    bool gateway_seen = false;
    bool failed = false;
    char detail[FLIPPERGOTCHI_TELEMETRY_DETAIL_SIZE];

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    ip_seen = app->router_join_ip_seen;
    gateway_seen = app->router_join_gateway_seen;
    failed = app->router_connect_failed;
        strlcpy(detail, app->router_connect_detail, sizeof(detail));
    furi_mutex_release(app->io_mutex);

    flippergotchi_write_start_debug(
        app,
        "%s ip=%d gateway=%d failed=%d detail=%s\n",
        prefix ? prefix : "worker: router link snapshot",
        ip_seen ? 1 : 0,
        gateway_seen ? 1 : 0,
        failed ? 1 : 0,
        detail[0] != '\0' ? detail : "-");
}

static uint32_t flippergotchi_hash_bssid_salted(const char* bssid, uint32_t salt) {
    /* Internal dedup uses salt=0. Export pseudonyms use a per-session salt so
       the same MAC cannot be linked across sessions by its `ap_xxxxxxxx` tag. */
    uint32_t hash = 2166136261UL ^ salt;
    for(size_t i = 0; bssid && bssid[i] != '\0'; i++) {
        char c = flippergotchi_ascii_lower(bssid[i]);
        if(c == ':') continue;
        hash ^= (uint8_t)c;
        hash *= 16777619UL;
    }
    hash ^= salt;
    return hash ? hash : 1UL;
}

static uint32_t flippergotchi_hash_bssid(const char* bssid) {
    return flippergotchi_hash_bssid_salted(bssid, 0U);
}

static bool flippergotchi_hash_set_contains(
    const uint32_t* hashes,
    size_t count,
    uint32_t hash) {
    if(hash == 0) return false;
    for(size_t i = 0; i < count; i++) {
        if(hashes[i] == hash) return true;
    }
    return false;
}

static void flippergotchi_sniff_target_reset_locked(FlipperGotchiApp* app) {
    app->sniff_target_monitor_active = false;
    app->sniff_target_seen = false;
    app->sniff_target_rssi = 0;
    app->sniff_target_channel = 0;
    app->sniff_target_bssid[0] = '\0';
    app->sniff_target_ssid[0] = '\0';
}

static void flippergotchi_sniff_target_arm_locked(
    FlipperGotchiApp* app,
    const FlipperGotchiTargetedBeaconSnifferPlan* plan) {
    flippergotchi_sniff_target_reset_locked(app);
    if(!plan) return;

    app->sniff_target_monitor_active = true;
    app->sniff_target_channel = plan->channel;
        strlcpy(app->sniff_target_bssid, plan->bssid, sizeof(app->sniff_target_bssid));
        strlcpy(app->sniff_target_ssid, plan->ssid, sizeof(app->sniff_target_ssid));
}

static void flippergotchi_sniff_target_observe_locked(
    FlipperGotchiApp* app,
    const FlipperGotchiTelemetry* telemetry) {
    if(!app->sniff_target_monitor_active || !telemetry || !telemetry->valid) return;
    if(telemetry->kind != FlipperGotchiTelemetryKindBeacon &&
       telemetry->kind != FlipperGotchiTelemetryKindScanAp) {
        return;
    }

    if(app->sniff_target_channel > 0 && telemetry->channel > 0 &&
       telemetry->channel != app->sniff_target_channel) {
        return;
    }
    if(app->sniff_target_bssid[0] != '\0' &&
       !flippergotchi_equals_case_insensitive(
           app->sniff_target_bssid, telemetry->bssid)) {
        return;
    }
    if(app->sniff_target_ssid[0] != '\0' &&
       !flippergotchi_equals_case_insensitive(
           app->sniff_target_ssid, telemetry->ssid)) {
        return;
    }

    if(!app->sniff_target_seen) {
        flippergotchi_write_start_debug(
            app,
            "sniff: observed target ssid=%s bssid=%s ch=%d rssi=%d\n",
            telemetry->ssid,
            telemetry->bssid,
            telemetry->channel,
            telemetry->rssi);
    }
    app->sniff_target_seen = true;
    app->sniff_target_rssi = telemetry->rssi;
    if(telemetry->channel > 0) {
        app->sniff_target_channel = (uint8_t)telemetry->channel;
    }
}

static void flippergotchi_window_reset_locked(FlipperGotchiApp* app) {
    memset(&app->window, 0, sizeof(app->window));
}

static void flippergotchi_window_start_locked(
    FlipperGotchiApp* app,
    uint8_t channel,
    uint32_t dwell_ms,
    uint32_t cycle_count) {
    flippergotchi_window_reset_locked(app);
    app->has_completed_window = false;
    app->window.active = true;
    app->window.start_tick = furi_get_tick();
    app->window.cycle_count = cycle_count;
    app->window.channel = channel;
    app->window.dwell_ms = dwell_ms;
    app->window.rssi_min = 0;
    app->window.rssi_max = 0;
}

static bool flippergotchi_window_remember_bssid_locked(
    FlipperGotchiWindowStats* window,
    const char* bssid) {
    if(!window || !bssid || bssid[0] == '\0') return false;

    uint32_t hash = flippergotchi_hash_bssid(bssid);
    if(flippergotchi_hash_set_contains(window->bssid_hashes, window->bssid_hash_count, hash)) {
        return false;
    }

    if(window->bssid_hash_count < COUNT_OF(window->bssid_hashes)) {
        window->bssid_hashes[window->bssid_hash_count++] = hash;
    }

    window->aps_seen++;
    window->new_in_window++;
    return true;
}

static void flippergotchi_window_observe_locked(
    FlipperGotchiApp* app,
    const FlipperGotchiTelemetry* telemetry,
    bool globally_new_ap) {
    if(!app->window.active || !telemetry || !telemetry->valid) return;
    if(telemetry->channel > 0 && telemetry->channel != app->window.channel) return;

    bool window_new_ap =
        flippergotchi_window_remember_bssid_locked(&app->window, telemetry->bssid);
    if(window_new_ap && globally_new_ap) {
        app->window.new_aps++;
        app->window.new_in_session++;
    } else {
        app->window.known_repeat++;
    }

    if(telemetry->kind == FlipperGotchiTelemetryKindBeacon) {
        app->window.beacons++;
    }

    app->window.rssi_sum += telemetry->rssi;
    app->window.rssi_count++;
    if(app->window.rssi_count == 1 || telemetry->rssi < app->window.rssi_min) {
        app->window.rssi_min = telemetry->rssi;
    }
    if(app->window.rssi_count == 1 || telemetry->rssi > app->window.rssi_max) {
        app->window.rssi_max = telemetry->rssi;
    }
}

static void flippergotchi_window_observe_line_hint_locked(
    FlipperGotchiApp* app,
    const char* line) {
    if(!app->window.active || !line) return;

    if(flippergotchi_contains_case_insensitive(line, "mgmt")) {
        app->window.mgmt_frames++;
    }
    if(flippergotchi_contains_case_insensitive(line, "ctrl")) {
        app->window.ctrl_frames++;
    }
    if(flippergotchi_contains_case_insensitive(line, "probe")) {
        app->window.probes++;
    }
    if(flippergotchi_contains_case_insensitive(line, "data")) {
        app->window.data_frames++;
    }
    if(
        flippergotchi_contains_case_insensitive(line, "received eapol") ||
        flippergotchi_contains_case_insensitive(line, "eapol msg")) {
        app->window.eapol++;
    }
}

static void flippergotchi_window_observe_packet_summary_locked(
    FlipperGotchiApp* app,
    const FlipperGotchiTelemetry* telemetry) {
    if(!app || !telemetry || !telemetry->valid || !app->window.active) return;
    if(telemetry->kind != FlipperGotchiTelemetryKindPacketSummary) return;
    if(telemetry->channel > 0 && telemetry->channel != app->window.channel) return;

    app->window.mgmt_frames = (uint16_t)MIN(telemetry->mgmt_frames, 65535UL);
    app->window.ctrl_frames = (uint16_t)MIN(telemetry->ctrl_frames, 65535UL);
    app->window.data_frames = (uint16_t)MIN(telemetry->data_frames, 65535UL);
    app->window.eapol = (uint16_t)MIN(telemetry->eapol_frames, 65535UL);
    app->window.fcs_fail_reported = (uint16_t)MIN(telemetry->fcs_fail_reported, 65535UL);
    app->window.unique_transmitter_count =
        (uint16_t)MIN(telemetry->unique_transmitter_count, 65535UL);
    app->window.unique_receiver_count =
        (uint16_t)MIN(telemetry->unique_receiver_count, 65535UL);
}

static bool flippergotchi_remember_bssid_locked(FlipperGotchiApp* app, const char* bssid) {
    if(!bssid || bssid[0] == '\0') return false;

    uint32_t hash = flippergotchi_hash_bssid(bssid);
    if(flippergotchi_hash_set_contains(app->seen_bssid_hashes, app->seen_bssid_hash_count, hash)) {
        return false;
    }

    if(app->seen_bssid_hash_count >= COUNT_OF(app->seen_bssid_hashes)) return false;

    app->seen_bssid_hashes[app->seen_bssid_hash_count++] = hash;

    app->unique_bssids++;
    return true;
}

static void flippergotchi_raw_frame_state_reset_locked(FlipperGotchiApp* app) {
    app->raw_frame_begin_match = 0;
    app->raw_frame_close_match = 0;
    app->raw_frame_capture_active = false;
    app->raw_frame_artifact_seen = false;
    app->raw_frame_truncated = false;
}

static bool flippergotchi_open_session_logs_locked(FlipperGotchiApp* app) {
    static const char* const folders[] = {
        FLIPPERGOTCHI_LOG_FOLDER,
        FLIPPERGOTCHI_TELEMETRY_FOLDER,
        FLIPPERGOTCHI_MODULES_FOLDER,
        FLIPPERGOTCHI_WINDOWS_FOLDER,
        FLIPPERGOTCHI_RAW_FRAMES_FOLDER,
    };
    static const char* const prefixes[] = {
        FLIPPERGOTCHI_RAW_PREFIX,
        FLIPPERGOTCHI_TELEMETRY_PREFIX,
        FLIPPERGOTCHI_MODULE_PREFIX,
        FLIPPERGOTCHI_WINDOWS_PREFIX,
        FLIPPERGOTCHI_RAW_FRAME_PREFIX,
    };
    static const char* const extensions[] = {"log", "jsonl", "jsonl", "jsonl", "pcap"};

    uint32_t index = flippergotchi_storage_log_next_session_index(app->raw_log);
    while(index < FLIPPERGOTCHI_MAX_LOG_INDEX) {
        bool collision = false;
        for(size_t i = 0; i < sizeof(folders) / sizeof(folders[0]); i++) {
            if(flippergotchi_storage_log_exists_at(
                   app->raw_log, folders[i], prefixes[i], extensions[i], index)) {
                collision = true;
                break;
            }
        }
        if(!collision) break;
        index++;
    }
    if(index >= FLIPPERGOTCHI_MAX_LOG_INDEX) return false;

    bool opened =
        flippergotchi_storage_log_open_at(
            app->raw_log, folders[0], prefixes[0], extensions[0], index) &&
        flippergotchi_storage_log_open_at(
            app->telemetry_log, folders[1], prefixes[1], extensions[1], index) &&
        flippergotchi_storage_log_open_at(
            app->action_log, folders[2], prefixes[2], extensions[2], index);
    if(opened && flippergotchi_action_writes_windows(app->running_action)) {
        opened =
            flippergotchi_storage_log_open_at(
                app->windows_log, folders[3], prefixes[3], extensions[3], index);
    }
    if(!opened) return false;

    app->log_session_index = index;
    /* Best effort: if this write fails the next run simply rescans once. */
    flippergotchi_storage_log_set_next_session_index(app->raw_log, index + 1);
    return true;
}

static bool flippergotchi_raw_frame_log_open_locked(FlipperGotchiApp* app) {
    if(flippergotchi_storage_log_is_open(app->raw_frame_log)) {
        return true;
    }

    bool opened = flippergotchi_storage_log_open_at(
        app->raw_frame_log,
        FLIPPERGOTCHI_RAW_FRAMES_FOLDER,
        FLIPPERGOTCHI_RAW_FRAME_PREFIX,
        "pcap",
        app->log_session_index);
    if(opened) {
        flippergotchi_write_start_debug(
            app,
            "raw-frame: opened %s\n",
            flippergotchi_storage_log_path(app->raw_frame_log));
    }
    return opened;
}

static void flippergotchi_raw_frame_write_locked(
    FlipperGotchiApp* app,
    const uint8_t* data,
    size_t len) {
    if(!app || !data || len == 0) return;
    if(!flippergotchi_raw_frame_log_open_locked(app)) return;

    if(app->raw_frame_truncated) return;

    size_t written_so_far = flippergotchi_storage_log_bytes_written(app->raw_frame_log);
    size_t remaining = 0;
    if(written_so_far < FLIPPERGOTCHI_RAW_FRAME_MAX_BYTES) {
        remaining = FLIPPERGOTCHI_RAW_FRAME_MAX_BYTES - written_so_far;
    }

    if(remaining == 0) {
        app->raw_frame_truncated = true;
        flippergotchi_write_start_debug(
            app,
            "raw-frame: cap reached at %lu bytes\n",
            (unsigned long)written_so_far);
        return;
    }

    size_t to_write = MIN(len, remaining);
    flippergotchi_storage_log_write(app->raw_frame_log, data, to_write);

    if(to_write < len) {
        app->raw_frame_truncated = true;
        flippergotchi_write_start_debug(
            app,
            "raw-frame: truncated at %lu bytes\n",
            (unsigned long)flippergotchi_storage_log_bytes_written(app->raw_frame_log));
    }
}

static void flippergotchi_raw_frame_flush_locked(
    FlipperGotchiApp* app,
    uint8_t* pending,
    size_t* pending_len) {
    if(!app || !pending || !pending_len || *pending_len == 0) return;
    flippergotchi_raw_frame_write_locked(app, pending, *pending_len);
    *pending_len = 0;
}

static void flippergotchi_raw_frame_append_pending_locked(
    FlipperGotchiApp* app,
    uint8_t* pending,
    size_t* pending_len,
    const uint8_t* data,
    size_t len) {
    if(!app || !pending || !pending_len || !data || len == 0) return;

    for(size_t i = 0; i < len; i++) {
        if(*pending_len >= FLIPPERGOTCHI_UART_RX_CHUNK_MAX) {
            flippergotchi_raw_frame_flush_locked(app, pending, pending_len);
        }
        pending[*pending_len] = data[i];
        (*pending_len)++;
        if(*pending_len == FLIPPERGOTCHI_UART_RX_CHUNK_MAX) {
            flippergotchi_raw_frame_flush_locked(app, pending, pending_len);
        }
    }
}

static size_t flippergotchi_process_raw_frames_locked(
    FlipperGotchiApp* app,
    const uint8_t* data,
    size_t len,
    uint8_t* filtered_out) {
    static const uint8_t begin_marker[] = FLIPPERGOTCHI_RAW_FRAME_BEGIN;
    static const uint8_t close_marker[] = FLIPPERGOTCHI_RAW_FRAME_CLOSE;
    const size_t begin_len = sizeof(begin_marker) - 1;
    const size_t close_len = sizeof(close_marker) - 1;
    size_t filtered_len = 0;
    uint8_t pending_raw[FLIPPERGOTCHI_UART_RX_CHUNK_MAX];
    size_t pending_raw_len = 0;

    for(size_t i = 0; i < len; i++) {
        uint8_t byte = data[i];

        if(!app->raw_frame_capture_active) {
            if(byte == begin_marker[app->raw_frame_begin_match]) {
                app->raw_frame_begin_match++;
                if(app->raw_frame_begin_match == begin_len) {
                    app->raw_frame_begin_match = 0;
                    app->raw_frame_close_match = 0;
                    app->raw_frame_capture_active = true;
                    app->raw_frame_artifact_seen = true;
                    flippergotchi_raw_frame_log_open_locked(app);
                    flippergotchi_write_start_debug(app, "raw-frame: begin marker seen\n");
                }
                continue;
            }

            if(app->raw_frame_begin_match > 0) {
                for(size_t j = 0; j < app->raw_frame_begin_match; j++) {
                    if(filtered_out) filtered_out[filtered_len] = begin_marker[j];
                    filtered_len++;
                }
                app->raw_frame_begin_match = 0;
            }

            if(byte == begin_marker[0]) {
                app->raw_frame_begin_match = 1U;
                continue;
            }

            if(filtered_out) filtered_out[filtered_len] = byte;
            filtered_len++;
            continue;
        }

        if(byte == close_marker[app->raw_frame_close_match]) {
            app->raw_frame_close_match++;
            if(app->raw_frame_close_match == close_len) {
                app->raw_frame_capture_active = false;
                app->raw_frame_close_match = 0;
                flippergotchi_write_start_debug(app, "raw-frame: close marker seen\n");
            }
            continue;
        }

        if(app->raw_frame_close_match > 0) {
            flippergotchi_raw_frame_append_pending_locked(
                app,
                pending_raw,
                &pending_raw_len,
                close_marker,
                app->raw_frame_close_match);
            app->raw_frame_close_match = 0;
            if(byte == close_marker[0]) {
                app->raw_frame_close_match = 1;
                continue;
            }
        }

        flippergotchi_raw_frame_append_pending_locked(
            app, pending_raw, &pending_raw_len, &byte, 1);
    }

    flippergotchi_raw_frame_flush_locked(app, pending_raw, &pending_raw_len);
    return filtered_len;
}

static void flippergotchi_write_telemetry_locked(
    FlipperGotchiApp* app,
    const FlipperGotchiTelemetry* telemetry) {
    if(!flippergotchi_storage_log_is_open(app->telemetry_log)) return;

    bool pseudo = app->walk.active && app->walk.privacy_pseudonymous;
    if(pseudo && telemetry->bssid[0] != '\0') {
        /* Session-scoped pseudonym: enough to count revisits and build RF
           fingerprints, not a redistribution of a real MAC identifier. */
        snprintf(
            app->escaped_bssid,
            sizeof(app->escaped_bssid),
            "ap_%08x",
            (unsigned)flippergotchi_hash_bssid_salted(
                telemetry->bssid, app->walk.pseudonym_salt));
        app->escaped_ssid[0] = '\0';
    } else {
        flippergotchi_json_escape(app->escaped_bssid, sizeof(app->escaped_bssid), telemetry->bssid);
        flippergotchi_json_escape(app->escaped_ssid, sizeof(app->escaped_ssid), telemetry->ssid);
    }
    flippergotchi_json_escape(
        app->escaped_source, sizeof(app->escaped_source), telemetry->csi_source);
    flippergotchi_json_escape(app->escaped_status, sizeof(app->escaped_status), telemetry->status);
    flippergotchi_json_escape(app->escaped_detail, sizeof(app->escaped_detail), telemetry->detail);
    flippergotchi_json_escape(app->escaped_ip, sizeof(app->escaped_ip), telemetry->ip);
    flippergotchi_json_escape(
        app->escaped_gateway, sizeof(app->escaped_gateway), telemetry->gateway);
    if(pseudo) {
        /* Summary-first: raw detail/IP fields can echo parsed identifiers. */
        app->escaped_detail[0] = '\0';
        app->escaped_ip[0] = '\0';
        app->escaped_gateway[0] = '\0';
    }

    flippergotchi_write_json_and_stream(
        app,
        app->telemetry_log,
        app->telemetry_json,
        sizeof(app->telemetry_json),
        "{\"type\":\"event\",\"record_type\":\"%s\",\"kind\":\"%s\",\"outer_mode\":\"%s\","
        "\"transport_kind\":\"%s\",\"output_kind\":\"%s\",\"risk_level\":\"%s\","
        "\"api_version\":%u,\"session_id\":\"%s\",\"privacy_mode\":\"%s\","
        "\"walk_reference\":%s,\"tick\":%lu,\"cycle\":%lu,"
        "\"action\":\"%s\",\"strategy\":\"%s\",\"stage\":\"%s\",\"policy_reason\":\"%s\","
        "\"active_channel\":%u,"
        "\"reported_channel\":%d,\"channel\":%d,\"channel_mismatch\":%s,"
        "\"rssi\":%d,\"bssid\":\"%s\",\"ssid\":\"%s\",\"dwell_ms\":%lu,"
        "\"csi_len\":%d,\"csi_amp_mean_x100\":%d,\"csi_amp_std_x100\":%d,"
        "\"noise_floor\":%d,\"first_word_invalid\":%s,\"csi_source\":\"%s\","
        "\"rssi_kind\":\"%s\",\"status\":\"%s\",\"detail\":\"%s\",\"ip\":\"%s\",\"gateway\":\"%s\","
        "\"target_ip\":\"%s\",\"target_port\":%u,\"result\":\"%s\","
        "\"mgmt_frames\":%lu,\"ctrl_frames\":%lu,\"data_frames\":%lu,\"eapol_frames\":%lu,"
        "\"fcs_fail_reported\":%lu,\"unique_transmitter_count\":%lu,"
        "\"unique_receiver_count\":%lu,\"duration_ms\":%lu,\"throughput_mbps_x100\":%lu,"
        "\"bytes\":%lu,\"rtt_ms\":%u,\"loss_pct\":%u,"
        "\"session_active\":%s,\"capability_csi\":%s,\"capability_wifi_session\":%s,"
        "\"capability_link_rssi\":%s,\"capability_raw_csi\":%s,\"capability_ble\":%s,"
        "\"ble_adv_count\":%lu,\"ble_unique_count\":%lu,"
        "\"ble_rssi_min\":%d,\"ble_rssi_max\":%d,\"ble_rssi_mean\":%d,"
        "\"cell_rat\":\"%s\",\"cell_freq_mhz\":%lu,\"cell_detected\":%s,"
        "\"cell_pci\":%d,\"cell_subframe\":%d,\"cell_papr_x10\":%d,"
        "\"cell_corr_x1000\":%d,\"cell_bursts\":%lu}\n",
        flippergotchi_telemetry_kind_name(telemetry->kind),
        flippergotchi_telemetry_kind_name(telemetry->kind),
        flippergotchi_outer_mode_name(
            flippergotchi_action_outer_mode(app->running_action)),
        flippergotchi_action_transport_name(
            flippergotchi_action_descriptor(app->running_action)->transport_kind),
        flippergotchi_action_output_name(
            flippergotchi_action_descriptor(app->running_action)->output_kind),
        flippergotchi_action_risk_name(
            flippergotchi_action_descriptor(app->running_action)->risk_level),
        app->capabilities.api_version,
        app->session_id,
        pseudo ? "pseudonymous" : "raw",
        bool_str(app->walk.active && app->walk_reference_active),
        (unsigned long)furi_get_tick(),
        (unsigned long)app->cycle_count,
        flippergotchi_running_name(app),
        app->active_strategy,
        app->active_mode,
        app->active_policy_reason,
        app->active_channel,
        telemetry->channel,
        telemetry->channel,
        (app->active_channel > 0 && telemetry->channel > 0 &&
         app->active_channel != (uint8_t)telemetry->channel) ?
            "true" :
            "false",
        telemetry->rssi,
        app->escaped_bssid,
        app->escaped_ssid,
        (unsigned long)app->dwell_ms,
        telemetry->csi_len,
        telemetry->csi_amp_mean_x100,
        telemetry->csi_amp_std_x100,
        telemetry->noise_floor,
        bool_str(telemetry->csi_first_word_invalid),
        app->escaped_source,
        flippergotchi_telemetry_rssi_kind(telemetry),
        app->escaped_status,
        app->escaped_detail,
        app->escaped_ip,
        app->escaped_gateway,
        pseudo ? "" : telemetry->target_ip,
        telemetry->target_port,
        telemetry->result,
        (unsigned long)telemetry->mgmt_frames,
        (unsigned long)telemetry->ctrl_frames,
        (unsigned long)telemetry->data_frames,
        (unsigned long)telemetry->eapol_frames,
        (unsigned long)telemetry->fcs_fail_reported,
        (unsigned long)telemetry->unique_transmitter_count,
        (unsigned long)telemetry->unique_receiver_count,
        (unsigned long)telemetry->duration_ms,
        (unsigned long)telemetry->throughput_mbps_x100,
        (unsigned long)telemetry->bytes,
        telemetry->rtt_ms,
        telemetry->loss_pct,
        bool_str(telemetry->session_active),
        bool_str(telemetry->capability_csi),
        bool_str(telemetry->capability_wifi_session),
        bool_str(telemetry->capability_link_rssi),
        bool_str(telemetry->capability_raw_csi),
        bool_str(telemetry->capability_ble),
        (unsigned long)telemetry->ble_adv_count,
        (unsigned long)telemetry->ble_unique_count,
        telemetry->ble_rssi_min,
        telemetry->ble_rssi_max,
        telemetry->ble_rssi_mean,
        telemetry->cell_rat,
        (unsigned long)telemetry->cell_freq_mhz,
        bool_str(telemetry->cell_detected),
        telemetry->cell_pci,
        telemetry->cell_subframe,
        telemetry->cell_papr_x10,
        telemetry->cell_corr_x1000,
        (unsigned long)telemetry->cell_bursts);
}

static void flippergotchi_window_finish_locked(FlipperGotchiApp* app, const char* reason) {
    if(!app->window.active) return;

    /* Snapshot before the standard window writer zeroes `app->window`; the
       Walk Survey trace row is written later in the cycle. */
    app->completed_window = app->window;
    app->has_completed_window = true;

    FlipperGotchiDwellWindow window = {
        .channel = app->window.channel,
        .dwell_ms = app->window.dwell_ms,
        .aps_seen = app->window.aps_seen,
        .new_aps = app->window.new_aps,
        .new_in_window = app->window.new_in_window,
        .new_in_session = app->window.new_in_session,
        .known_repeat = app->window.known_repeat,
        .beacons = app->window.beacons,
        .probes = app->window.probes,
        .mgmt_frames = app->window.mgmt_frames,
        .ctrl_frames = app->window.ctrl_frames,
        .data_frames = app->window.data_frames,
        .eapol = app->window.eapol,
        .fcs_fail_reported = app->window.fcs_fail_reported,
        .unique_transmitter_count = app->window.unique_transmitter_count,
        .unique_receiver_count = app->window.unique_receiver_count,
        .rssi_mean = 0,
    };

    if(app->window.rssi_count > 0) {
        window.rssi_mean = app->window.rssi_sum / app->window.rssi_count;
    }

    uint32_t score_x100 = flippergotchi_channel_scheduler_record_window(&app->scheduler, &window);
    FlipperGotchiScoreBreakdown score =
        flippergotchi_channel_scheduler_score_breakdown(&app->scheduler, window.channel);
    app->windows++;
    app->last_score_x100 = score_x100;

    if(flippergotchi_storage_log_is_open(app->windows_log)) {
        uint32_t dwell_s = window.dwell_ms / 1000U;
        if(dwell_s == 0) dwell_s = 1;

        flippergotchi_write_json_and_stream(
            app,
            app->windows_log,
            app->window_json,
            sizeof(app->window_json),
            "{\"type\":\"window\",\"outer_mode\":\"%s\",\"transport_kind\":\"%s\","
            "\"session_id\":\"%s\","
            "\"tick\":%lu,\"cycle\":%lu,\"action\":\"%s\","
            "\"strategy\":\"%s\",\"mode\":\"sniff\","
            "\"ch\":%u,\"active_channel\":%u,\"dwell_s\":%lu,\"aps_seen\":%u,"
            "\"new_aps\":%u,\"new_in_window\":%u,\"new_in_session\":%u,\"known_repeat\":%u,"
            "\"beacons\":%u,\"probes\":%u,\"mgmt_frames\":%u,\"ctrl_frames\":%u,"
            "\"data_frames\":%u,\"eapol\":%u,\"fcs_fail_reported\":%u,"
            "\"unique_transmitter_count\":%u,\"unique_receiver_count\":%u,"
            "\"rssi_mean\":%d,\"rssi_min\":%d,\"rssi_max\":%d,"
            "\"score_yield_x100\":%lu,\"score_novelty_x100\":%lu,"
            "\"score_rssi_x100\":%lu,\"score_explore_x100\":%lu,"
            "\"score_coverage_x100\":%lu,\"penalty_recent_x100\":%lu,"
            "\"penalty_repeat_x100\":%lu,"
            "\"score\":%lu.%02lu,\"score_x100\":%lu,\"reason\":\"%s\","
            "\"choice_reason\":\"%s\",\"policy_reason\":\"%s\"}\n",
            flippergotchi_outer_mode_name(
                flippergotchi_action_outer_mode(app->running_action)),
            flippergotchi_action_transport_name(
                flippergotchi_action_descriptor(app->running_action)->transport_kind),
            app->session_id,
            (unsigned long)furi_get_tick(),
            (unsigned long)app->window.cycle_count,
            flippergotchi_running_name(app),
            app->active_strategy,
            window.channel,
            window.channel,
            (unsigned long)dwell_s,
            window.aps_seen,
            window.new_aps,
            window.new_in_window,
            window.new_in_session,
            window.known_repeat,
            window.beacons,
            window.probes,
            window.mgmt_frames,
            window.ctrl_frames,
            window.data_frames,
            window.eapol,
            window.fcs_fail_reported,
            window.unique_transmitter_count,
            window.unique_receiver_count,
            window.rssi_mean,
            app->window.rssi_min,
            app->window.rssi_max,
            (unsigned long)score.yield_x100,
            (unsigned long)score.novelty_x100,
            (unsigned long)score.rssi_x100,
            (unsigned long)score.exploration_x100,
            (unsigned long)score.coverage_x100,
            (unsigned long)score.recent_penalty_x100,
            (unsigned long)score.repeat_penalty_x100,
            (unsigned long)(score_x100 / 100U),
            (unsigned long)(score_x100 % 100U),
            (unsigned long)score_x100,
            reason ? reason : "complete",
            flippergotchi_channel_scheduler_choice_reason(&app->scheduler),
            app->active_policy_reason);
    }

    flippergotchi_window_reset_locked(app);
}

static void flippergotchi_process_line_locked(FlipperGotchiApp* app, const char* line) {
    flippergotchi_window_observe_line_hint_locked(app, line);
    flippergotchi_router_link_observe_raw_line_locked(app, line);

    if(flippergotchi_should_mirror_start_debug_line(line)) {
        flippergotchi_write_start_debug(app, "rx: %s\n", line);
    }

    /* Phase 2 bridge replies are not Marauder telemetry. Parse them before the
       telemetry gate: FGCAP/FGSDR lines are deliberately not telemetry frames,
       so an early return there would drop the SDR capability entirely. */
    SdrSessionCapability sdr_cap;
    if(sdr_session_parse_fgcap(line, &sdr_cap)) {
        sdr_cap.freq_mhz = app->sdr_capabilities.freq_mhz;
        sdr_cap.rate_msps = app->sdr_capabilities.rate_msps;
        sdr_cap.fft_bins = app->sdr_capabilities.fft_bins;
        sdr_cap.avg = app->sdr_capabilities.avg;
        app->sdr_capabilities = sdr_cap;
        flippergotchi_capability_state_update_sdr(&app->capabilities, sdr_cap.sdr);
        flippergotchi_capability_state_update_ble(&app->capabilities, sdr_cap.ble);
    } else if(sdr_session_parse_config(line, &sdr_cap)) {
        SdrSessionCapability merged = app->sdr_capabilities;
        merged.freq_mhz = sdr_cap.freq_mhz;
        merged.rate_msps = sdr_cap.rate_msps;
        merged.fft_bins = sdr_cap.fft_bins;
        merged.avg = sdr_cap.avg;
        app->sdr_capabilities = merged;
    }

    if(flippergotchi_lab_parse_line(line, &app->lab_state, &app->capabilities)) {
        app->telemetry_events++;
    }

    FlipperGotchiTelemetry telemetry;
    if(!flippergotchi_telemetry_parse_line(line, &telemetry)) {
        /* A line carrying a structured marker that failed to parse is a real
           parser error, not ordinary console chatter. */
        if(flippergotchi_telemetry_line_is_candidate(line)) {
            app->parser_errors++;
        }
        return;
    }

    if(telemetry.kind == FlipperGotchiTelemetryKindCapabilities) {
        flippergotchi_capability_state_update_from_telemetry(&app->capabilities, &telemetry);
    }

    if(telemetry.kind == FlipperGotchiTelemetryKindPacketSummary) {
        flippergotchi_window_observe_packet_summary_locked(app, &telemetry);
    }
    flippergotchi_router_link_observe_telemetry_locked(app, &telemetry);

    if(flippergotchi_telemetry_is_ap_event(&telemetry)) {
        flippergotchi_channel_scheduler_observe(&app->scheduler, &telemetry);
        bool globally_new_ap = flippergotchi_remember_bssid_locked(app, telemetry.bssid);
        flippergotchi_window_observe_locked(app, &telemetry, globally_new_ap);
        flippergotchi_sniff_target_observe_locked(app, &telemetry);
    }
    app->telemetry_events++;
    flippergotchi_write_telemetry_locked(app, &telemetry);
}

static void flippergotchi_process_rx_lines_locked(
    FlipperGotchiApp* app,
    const uint8_t* data,
    size_t len) {
    for(size_t i = 0; i < len; i++) {
        unsigned char byte = data[i];
        char c = (char)byte;

        if(c == '\r') continue;

        if(c == '\n') {
            if(app->line_len > 0) {
                app->line_buf[app->line_len] = '\0';
                flippergotchi_process_line_locked(app, app->line_buf);
                app->line_len = 0;
            }
        } else if((byte < 0x20 && c != '\t') || byte > 0x7E) {
            // Keep raw logs byte-exact, but drop control/binary noise from the
            // parser path so corrupted console echoes do not hide structured
            // records like FGCAP or WIFI_STATUS.
            continue;
        } else if(app->line_len + 1 < sizeof(app->line_buf)) {
            app->line_buf[app->line_len++] = c;
        } else {
            app->line_len = 0;
        }
    }
}

static void flippergotchi_uart_rx_callback(const uint8_t* data, size_t len, void* context) {
    FlipperGotchiApp* app = context;
    bool wrote_raw = false;
    uint8_t filtered_rx[FLIPPERGOTCHI_UART_RX_CHUNK_MAX];
    size_t filtered_len = 0;
    uint32_t telemetry_events = 0;
    uint32_t unique_bssids = 0;
    uint32_t windows = 0;
    uint32_t last_score_x100 = 0;
    uint32_t cycle_count = 0;
    uint32_t dwell_ms = 0;
    uint8_t active_channel = 0;
    FlipperGotchiActionKind running_action = FlipperGotchiActionKindAutoAgent;
    FlipperGotchiOuterMode selected_outer_mode = FlipperGotchiOuterModeAuto;
    bool outer_menu_visible = false;
    uint16_t beacons = 0;
    uint16_t probes = 0;
    uint16_t mgmt_frames = 0;
    uint16_t ctrl_frames = 0;
    uint16_t data_frames = 0;
    uint16_t eapol_frames = 0;
    uint16_t unique_transmitters = 0;
    uint16_t unique_receivers = 0;
    bool window_rssi_valid = false;
    int16_t window_rssi_mean = 0;
    int16_t window_rssi_min = 0;
    int16_t window_rssi_max = 0;
    bool link_rssi_valid = false;
    int16_t link_rssi = 0;
    bool ping_valid = false;
    uint16_t ping_rtt_ms = 0;
    uint16_t ping_loss_pct = 0;
    bool throughput_valid = false;
    uint32_t throughput_mbps_x100 = 0;
    bool lab_view_active = false;
    char lab_line1[40] = "";
    char lab_line2[40] = "";
    char lab_line3[40] = "";
    char active_mode[FLIPPERGOTCHI_MODE_SIZE];
    char active_strategy[FLIPPERGOTCHI_STRATEGY_SIZE];
    char running_label[FLIPPERGOTCHI_MODE_SIZE];
    char profile_preview[FLIPPERGOTCHI_PROFILE_PREVIEW_SIZE];

    if(len > sizeof(filtered_rx)) {
        len = sizeof(filtered_rx);
    }

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    if(app->running && flippergotchi_storage_log_is_open(app->raw_log)) {
        flippergotchi_storage_log_write(app->raw_log, data, len);
        wrote_raw = true;
    }
    if(app->running) {
        filtered_len =
            flippergotchi_process_raw_frames_locked(app, data, len, filtered_rx);
        if(filtered_len > 0) {
            flippergotchi_process_rx_lines_locked(app, filtered_rx, filtered_len);
        }
    }
    telemetry_events = app->telemetry_events;
    unique_bssids = app->unique_bssids;
    windows = app->windows;
    last_score_x100 = app->last_score_x100;
    cycle_count = app->cycle_count;
    dwell_ms = app->dwell_ms;
    active_channel = app->active_channel;
    running_action = app->running_action;
    selected_outer_mode = app->selected_outer_mode;
    outer_menu_visible = app->outer_menu_visible;
    beacons = app->window.beacons;
    probes = app->window.probes;
    mgmt_frames = app->window.mgmt_frames;
    ctrl_frames = app->window.ctrl_frames;
    data_frames = app->window.data_frames;
    eapol_frames = app->window.eapol;
    unique_transmitters = app->window.unique_transmitter_count;
    unique_receivers = app->window.unique_receiver_count;
    if(app->window.rssi_count > 0) {
        window_rssi_valid = true;
        window_rssi_mean = (int16_t)(app->window.rssi_sum / (int32_t)app->window.rssi_count);
        window_rssi_min = app->window.rssi_min;
        window_rssi_max = app->window.rssi_max;
    }
    link_rssi_valid = app->latest_link_rssi_seen;
    link_rssi = (int16_t)app->latest_link_rssi;
    ping_valid = app->latest_ping_seen;
    ping_rtt_ms = app->latest_ping_rtt_ms;
    ping_loss_pct = app->latest_ping_loss_pct;
    throughput_valid = app->latest_speed_test_seen;
    throughput_mbps_x100 = app->latest_speed_test_mbps_x100;
    lab_view_active = flippergotchi_action_uses_lab_view(running_action);
    if(lab_view_active) {
        flippergotchi_format_lab_lines_locked(app, lab_line1, lab_line2, lab_line3);
    }
        strlcpy(active_mode, app->active_mode, sizeof(active_mode));
        strlcpy(active_strategy, app->active_strategy, sizeof(active_strategy));
        strlcpy(running_label, flippergotchi_running_short_name(app), sizeof(running_label));
    flippergotchi_profile_preview(app->wifi_profiles, profile_preview, sizeof(profile_preview));
    furi_mutex_release(app->io_mutex);

    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->rx_bytes += len;
            model->rx_chunks++;
            model->telemetry_events = telemetry_events;
            model->unique_bssids = unique_bssids;
            model->windows = windows;
            model->last_score_x100 = last_score_x100;
            model->cycle_count = cycle_count;
            model->dwell_ms = dwell_ms;
            model->active_channel = active_channel;
            model->running_action = running_action;
            model->selected_outer_mode = selected_outer_mode;
            model->outer_menu_visible = outer_menu_visible;
            model->beacons = beacons;
            model->probes = probes;
            model->mgmt_frames = mgmt_frames;
            model->ctrl_frames = ctrl_frames;
            model->data_frames = data_frames;
            model->eapol_frames = eapol_frames;
            model->unique_transmitters = unique_transmitters;
            model->unique_receivers = unique_receivers;
            model->window_rssi_valid = window_rssi_valid;
            model->window_rssi_mean = window_rssi_mean;
            model->window_rssi_min = window_rssi_min;
            model->window_rssi_max = window_rssi_max;
            model->link_rssi_valid = link_rssi_valid;
            model->link_rssi = link_rssi;
            model->ping_valid = ping_valid;
            model->ping_rtt_ms = ping_rtt_ms;
            model->ping_loss_pct = ping_loss_pct;
            model->throughput_valid = throughput_valid;
            model->throughput_mbps_x100 = throughput_mbps_x100;
            model->lab_view_active = lab_view_active;
            if(lab_view_active) {
                strlcpy(model->lab_line1, lab_line1, sizeof(model->lab_line1));
                strlcpy(model->lab_line2, lab_line2, sizeof(model->lab_line2));
                strlcpy(model->lab_line3, lab_line3, sizeof(model->lab_line3));
            }
        strlcpy(model->mode, active_mode, sizeof(model->mode));
        strlcpy(model->module, running_label, sizeof(model->module));
        strlcpy(model->strategy, active_strategy, sizeof(model->strategy));
        strlcpy(model->profile, profile_preview, sizeof(model->profile));
            flippergotchi_copy_printable_tail(
                model->last_rx,
                sizeof(model->last_rx),
                filtered_len > 0 ? filtered_rx : data,
                filtered_len > 0 ? filtered_len : len);
            if(!wrote_raw && model->state == FlipperGotchiRunStateRunning) {
                snprintf(model->status, sizeof(model->status), "RX only, log closed");
            }
        },
        true);
}

static bool flippergotchi_tx_line(FlipperGotchiApp* app, const char* line) {
    bool sent = false;

    if(line && !flippergotchi_lab_command_is_admitted(line)) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_log_tx_locked(app, "TX_BLOCKED", line);
        furi_mutex_release(app->io_mutex);
        flippergotchi_write_start_debug(app, "tx: blocked non-admitted command in release\n");
        return false;
    }

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    flippergotchi_log_tx_locked(app, "TX", line ? line : "");
    if(app->uart && line) {
        sent = flippergotchi_uart_link_tx_line(app->uart, line);
    }
    flippergotchi_log_tx_locked(app, sent ? "TX_OK" : "TX_FAIL", line ? line : "");
    furi_mutex_release(app->io_mutex);

    return sent;
}

static void flippergotchi_reset_sensing_capabilities(FlipperGotchiApp* app) {
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    flippergotchi_capability_state_reset(&app->capabilities);
    furi_mutex_release(app->io_mutex);
}

static bool flippergotchi_wait_for_capabilities(FlipperGotchiApp* app, uint32_t timeout_ms) {
    uint32_t waited = 0;
    while(waited < timeout_ms && !app->stop_requested) {
        bool seen = false;
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        seen = app->capabilities.seen;
        furi_mutex_release(app->io_mutex);
        if(seen) return true;

        furi_delay_ms(50);
        waited += 50;
    }

    return false;
}

static bool flippergotchi_contains_quote(const char* text) {
    if(!text) return false;
    return strchr(text, '"') != NULL;
}

/* Redact -p, pass=, key=, pmk=, lmk=, passkey= in a command string for logging. */
static void flippergotchi_redact_command(const char* line, char* out, size_t out_size) {
    flippergotchi_lab_redact_command(line, out, out_size);
}

static void flippergotchi_log_tx_locked(
    FlipperGotchiApp* app,
    const char* prefix,
    const char* line) {
    if(!app || !prefix || !line) return;
    if(!flippergotchi_storage_log_is_open(app->raw_log)) return;

    char redacted[FLIPPERGOTCHI_WIFI_COMMAND_SIZE];
    char entry[FLIPPERGOTCHI_WIFI_COMMAND_SIZE + 32];
    flippergotchi_redact_command(line, redacted, sizeof(redacted));

    int len = snprintf(entry, sizeof(entry), "%s %s\r\n", prefix, redacted);
    if(len <= 0) return;

    size_t to_write = (size_t)len;
    if(to_write >= sizeof(entry)) to_write = sizeof(entry) - 1;
    flippergotchi_storage_log_write(app->raw_log, (const uint8_t*)entry, to_write);
}

static void flippergotchi_set_stage(
    FlipperGotchiApp* app,
    const char* mode,
    uint8_t channel,
    uint32_t dwell_ms,
    uint32_t cycle_count,
    const char* status) {
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->active_channel = channel;
    app->dwell_ms = dwell_ms;
    app->cycle_count = cycle_count;
        strlcpy(app->active_mode, mode ? mode : "", sizeof(app->active_mode));
    furi_mutex_release(app->io_mutex);

    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->active_channel = channel;
            model->dwell_ms = dwell_ms;
            model->cycle_count = cycle_count;
        strlcpy(model->mode, mode ? mode : "", sizeof(model->mode));
        strlcpy(model->status, status ? status : "", sizeof(model->status));
        },
        true);
}

static void flippergotchi_write_module_metadata_locked(FlipperGotchiApp* app, const char* phase) {
    if(!flippergotchi_storage_log_is_open(app->action_log)) return;

    const FlipperGotchiActionDescriptor* descriptor =
        flippergotchi_action_descriptor(app->running_action);
    flippergotchi_write_json_and_stream(
        app,
        app->action_log,
        app->module_json,
        sizeof(app->module_json),
        "{\"type\":\"action\",\"outer_mode\":\"%s\",\"mission\":\"%s\",\"transport_kind\":\"%s\","
        "\"output_kind\":\"%s\",\"risk_level\":\"%s\",\"session_id\":\"%s\","
        "\"phase\":\"%s\",\"tick\":%lu,\"cycle\":%lu,"
        "\"action\":\"%s\",\"strategy\":\"%s\",\"manual_allowed\":%s,"
        "\"runnable\":%s,\"requires_profile\":%s,"
        "\"requires_router_session\":%s,\"requires_allowlist\":%s,\"auto_eligible\":%s,\"allowlist_ok\":%s,"
        "\"policy_reason\":\"%s\","
        "\"decision_value_x100\":%ld,\"decision_runner_up_x100\":%ld,"
        "\"decision_candidate_count\":%u,\"decision_channel\":%u,"
        "\"decision_runner_up_action\":\"%s\","
        "\"raw_frame_bytes\":%lu,\"raw_frame_truncated\":%s,"
        "\"raw_log\":\"%s\",\"raw_frame_log\":\"%s\",\"telemetry_log\":\"%s\",\"windows_log\":\"%s\"}\n",
        flippergotchi_outer_mode_name(flippergotchi_action_outer_mode(descriptor->kind)),
        flippergotchi_mission_name(app->mission.mission),
        flippergotchi_action_transport_name(descriptor->transport_kind),
        flippergotchi_action_output_name(descriptor->output_kind),
        flippergotchi_action_risk_name(descriptor->risk_level),
        app->session_id,
        phase ? phase : "",
        (unsigned long)furi_get_tick(),
        (unsigned long)app->cycle_count,
        flippergotchi_running_name(app),
        app->active_strategy,
        bool_str(descriptor->manual_allowed),
        bool_str(descriptor->runnable),
        bool_str(descriptor->requires_profile),
        bool_str(descriptor->requires_router_session),
        bool_str(descriptor->requires_allowlist),
        bool_str(descriptor->auto_eligible),
        bool_str(app->action_config.allowlist_ok),
        app->active_policy_reason,
        (long)app->decision_value_x100,
        (long)app->decision_runner_up_x100,
        (unsigned int)app->decision_candidate_count,
        (unsigned int)app->decision_channel,
        app->decision_runner_up_action,
        (unsigned long)flippergotchi_storage_log_bytes_written(app->raw_frame_log),
        bool_str(app->raw_frame_truncated),
        flippergotchi_storage_log_is_open(app->raw_log) ?
            flippergotchi_storage_log_path(app->raw_log) :
            "",
        flippergotchi_storage_log_is_open(app->raw_frame_log) ?
            flippergotchi_storage_log_path(app->raw_frame_log) :
            "",
        flippergotchi_storage_log_is_open(app->telemetry_log) ?
            flippergotchi_storage_log_path(app->telemetry_log) :
            "",
        flippergotchi_storage_log_is_open(app->windows_log) ?
            flippergotchi_storage_log_path(app->windows_log) :
            "");
}

/**
 * Walk Survey event record (Issue #1 schema v2).
 *
 * Emitted into the module JSONL alongside action/outcome records. It carries
 * session provenance, sequence numbers, arm/crossover information, per-record
 * counter deltas and device-health state. Existing analysers that only know
 * action/outcome records keep working because the `type:"action"` shape is kept.
 */
static uint64_t flippergotchi_walk_sd_bytes_locked(const FlipperGotchiApp* app) {
    if(!app) return 0;
    return (uint64_t)flippergotchi_storage_log_bytes_written(app->action_log) +
           (uint64_t)flippergotchi_storage_log_bytes_written(app->telemetry_log) +
           (uint64_t)flippergotchi_storage_log_bytes_written(app->windows_log) +
           (uint64_t)flippergotchi_storage_log_bytes_written(app->raw_log) +
           (uint64_t)flippergotchi_storage_log_bytes_written(app->raw_frame_log);
}

static void flippergotchi_write_walk_event_locked(
    FlipperGotchiApp* app,
    const char* event,
    const char* detail) {
    if(!app->walk.active || !flippergotchi_storage_log_is_open(app->action_log)) return;

    uint64_t sd_total = 0;
    uint64_t sd_free = 0;
    storage_common_fs_info(app->storage, EXT_PATH("apps_data"), &sd_total, &sd_free);

    FlipperGotchiUartStats uart_stats;
    flippergotchi_uart_link_get_stats(app->uart, &uart_stats);

    DateTime now;
    furi_hal_rtc_get_datetime(&now);
    char utc[32] = "";
    app->walk.utc_valid = now.year >= 2020U && now.year <= 2100U;
    if(app->walk.utc_valid) {
        snprintf(
            utc,
            sizeof(utc),
            "%04u-%02u-%02uT%02u:%02u:%02uZ",
            (unsigned)now.year,
            (unsigned)now.month,
            (unsigned)now.day,
            (unsigned)now.hour,
            (unsigned)now.minute,
            (unsigned)now.second);
        strlcpy(app->walk.start_utc, utc, sizeof(app->walk.start_utc));
    }

    uint64_t sd_written = flippergotchi_walk_sd_bytes_locked(app);
    uint32_t seq = flippergotchi_walk_next_seq(&app->walk);
    uint32_t elapsed_ms = (uint32_t)flippergotchi_mission_elapsed_ms(&app->mission, furi_get_tick());

    app->walk.battery_min_pct = MIN(app->walk.battery_min_pct, (uint32_t)furi_hal_power_get_pct());
    app->walk.sd_free_min_bytes = MIN(app->walk.sd_free_min_bytes, sd_free);

    flippergotchi_write_json_and_stream(
        app,
        app->action_log,
        app->module_json,
        sizeof(app->module_json),
        "{\"type\":\"action\",\"phase\":\"walk\",\"walk_event\":\"%s\","
        "\"schema_version\":%u,\"seq\":%lu,\"session_id\":\"%s\","
        "\"boot_id\":%u,\"build_id\":\"%s\",\"config_hash\":\"%s\","
        "\"utc_valid\":%s,\"utc_time\":\"%s\",\"receive_only\":%s,"
        "\"privacy_mode\":\"%s\",\"pseudonym_scheme\":\"%s\",\"scan_band\":\"2.4GHz\","
        "\"duration_limit_ms\":%lu,\"tick\":%lu,\"cycle\":%lu,"
        "\"elapsed_ms\":%lu,\"walk_segment\":%u,\"segment_overlap_x100\":%lu,"
        "\"segment_evidence\":%s,\"walk_marks\":%lu,\"walk_references\":%lu,"
        "\"arm\":\"%s\",\"pair_id\":\"%s\",\"arm_order\":\"%s\",\"warmup\":%s,"
        "\"bssid_table_count\":%lu,\"bssid_table_saturated\":%s,"
        "\"battery_pct\":%u,\"battery_min_pct\":%u,\"charging\":%s,\"otg_enabled\":%s,"
        "\"sd_total_bytes\":%llu,\"sd_free_bytes\":%llu,"
        "\"heap_free_bytes\":%lu,\"heap_max_block_bytes\":%lu,"
        "\"sd_bytes_written\":%llu,\"sd_bytes_delta\":%llu,"
        "\"rx_bytes\":%lu,\"rx_consumed\":%lu,\"rx_callbacks\":%lu,"
        "\"rx_max_chunk\":%lu,\"rx_queue_peak\":%lu,\"parser_errors\":%lu,"
        "\"rx_bytes_delta\":%lu,\"rx_consumed_delta\":%lu,\"rx_dropped_delta\":%lu,"
        "\"rx_callbacks_delta\":%lu,\"parser_errors_delta\":%lu,"
        "\"uart_dropped\":%lu,\"invalid_samples\":%lu,"
        "\"completion_reason\":\"%s\",\"detail\":\"%s\"}\n",
        event ? event : "",
        (unsigned)FLIPPERGOTCHI_WALK_SCHEMA_VERSION,
        (unsigned long)seq,
        app->session_id,
        (unsigned)app->walk.boot_id,
        app->walk.build_id,
        app->walk.config_hash,
        bool_str(app->walk.utc_valid),
        app->walk.utc_valid ? utc : "",
        bool_str(app->walk.receive_only),
        app->walk.privacy_pseudonymous ? "pseudonymous" : "raw",
        app->walk.privacy_pseudonymous ? "session-fnv1a-salt-v1" : "none",
        (unsigned long)app->walk.duration_limit_ms,
        (unsigned long)furi_get_tick(),
        (unsigned long)app->cycle_count,
        (unsigned long)elapsed_ms,
        (unsigned int)app->walk.segments,
        (unsigned long)app->walk.last_overlap_x100,
        bool_str(app->walk.segment_evidence),
        (unsigned long)app->walk.marks,
        (unsigned long)app->walk.references,
        flippergotchi_walk_arm_name(app->walk.arm),
        app->walk.pair_id,
        app->walk.arm_order,
        bool_str(app->walk.warmup),
        (unsigned long)app->seen_bssid_hash_count,
        bool_str(app->seen_bssid_hash_count >= COUNT_OF(app->seen_bssid_hashes)),
        (unsigned int)furi_hal_power_get_pct(),
        (unsigned int)app->walk.battery_min_pct,
        bool_str(furi_hal_power_is_charging()),
        bool_str(furi_hal_power_is_otg_enabled()),
        (unsigned long long)sd_total,
        (unsigned long long)sd_free,
        (unsigned long)memmgr_get_free_heap(),
        (unsigned long)memmgr_heap_get_max_free_block(),
        (unsigned long long)sd_written,
        (unsigned long long)(sd_written > app->walk.last_sd_written ?
                                 sd_written - app->walk.last_sd_written :
                                 0),
        (unsigned long)uart_stats.rx_bytes,
        (unsigned long)uart_stats.rx_consumed_bytes,
        (unsigned long)uart_stats.rx_callbacks,
        (unsigned long)uart_stats.rx_max_chunk,
        (unsigned long)uart_stats.rx_queue_high_watermark,
        (unsigned long)app->parser_errors,
        (unsigned long)(uart_stats.rx_bytes > app->walk.last_rx_bytes ?
                            uart_stats.rx_bytes - app->walk.last_rx_bytes :
                            0),
        (unsigned long)(uart_stats.rx_consumed_bytes > app->walk.last_rx_consumed ?
                            uart_stats.rx_consumed_bytes - app->walk.last_rx_consumed :
                            0),
        (unsigned long)(uart_stats.rx_dropped > app->walk.last_rx_dropped ?
                            uart_stats.rx_dropped - app->walk.last_rx_dropped :
                            0),
        (unsigned long)(uart_stats.rx_callbacks > app->walk.last_rx_callbacks ?
                            uart_stats.rx_callbacks - app->walk.last_rx_callbacks :
                            0),
        (unsigned long)(app->parser_errors > app->walk.last_parser_errors ?
                            app->parser_errors - app->walk.last_parser_errors :
                            0),
        (unsigned long)uart_stats.rx_dropped,
        (unsigned long)app->walk.invalid_samples,
        app->walk.stop_reason,
        detail ? detail : "");

    app->walk.last_rx_bytes = uart_stats.rx_bytes;
    app->walk.last_rx_consumed = uart_stats.rx_consumed_bytes;
    app->walk.last_rx_dropped = uart_stats.rx_dropped;
    app->walk.last_rx_callbacks = uart_stats.rx_callbacks;
    app->walk.last_parser_errors = app->parser_errors;
    app->walk.last_sd_written = sd_written;
}

/**
 * Manual Up presses and scripted launch marks both land here so every MARK has
 * identical provenance and sequence numbering.
 */
static void flippergotchi_write_walk_mark_locked(FlipperGotchiApp* app, const char* source) {
    if(!app || !app->walk.active) return;
    app->walk.marks++;
    char detail[64];
    snprintf(
        detail,
        sizeof(detail),
        "mark #%lu segment %u arm %s source=%s",
        (unsigned long)app->walk.marks,
        (unsigned)app->walk.segments,
        flippergotchi_walk_arm_name(app->walk.arm),
        source ? source : "unknown");
    flippergotchi_write_walk_event_locked(app, "mark", detail);
}

/**
 * Per-window record: one traceable row for a decision/dwell, including planned
 * vs actual dwell, observed channel, outcome, bounded frame summaries and the
 * link deltas for that window. Joins to the existing action/outcome rows by
 * (session_id, cycle, tick).
 */
static void flippergotchi_write_walk_window_locked(
    FlipperGotchiApp* app,
    FlipperGotchiActionKind action,
    const FlipperGotchiActionOutcome* outcome,
    const char* reason,
    bool reference,
    uint32_t actual_dwell_ms) {
    if(!app->walk.active || !flippergotchi_storage_log_is_open(app->action_log)) return;

    FlipperGotchiUartStats uart_stats;
    flippergotchi_uart_link_get_stats(app->uart, &uart_stats);
    uint64_t sd_written = flippergotchi_walk_sd_bytes_locked(app);
    uint32_t seq = flippergotchi_walk_next_seq(&app->walk);
    /* The standard window writer resets `app->window` before we get here, so
       use the snapshot taken when that window was finished. */
    const FlipperGotchiWindowStats* stats =
        app->has_completed_window ? &app->completed_window : &app->window;
    int32_t rssi_mean = stats->rssi_count > 0 ?
                            (int32_t)(stats->rssi_sum / (int32_t)stats->rssi_count) :
                            0;
    uint32_t rssi_missing =
        stats->rssi_count > 0 ?
            (uint32_t)MAX(0, (int32_t)stats->aps_seen - (int32_t)stats->rssi_count) :
            (uint32_t)stats->aps_seen;

    flippergotchi_write_json_and_stream(
        app,
        app->action_log,
        app->module_json,
        sizeof(app->module_json),
        "{\"type\":\"walk_window\",\"schema_version\":%u,\"seq\":%lu,"
        "\"session_id\":\"%s\",\"tick\":%lu,\"cycle\":%lu,"
        "\"segment\":%u,\"arm\":\"%s\",\"pair_id\":\"%s\",\"warmup\":%s,"
        "\"reference\":%s,\"action\":\"%s\",\"channel\":%u,\"observed_channel\":%u,"
        "\"requested_dwell_ms\":%lu,\"actual_dwell_ms\":%lu,"
        "\"elapsed_ms\":%lu,\"candidate_count\":%u,"
        "\"decision_value_x100\":%ld,\"runner_up_x100\":%ld,\"runner_up_action\":\"%s\","
        "\"policy_reason\":\"%s\",\"execution\":\"%s\",\"observation\":\"%s\","
        "\"aps_seen\":%u,\"new_in_window\":%u,\"new_in_session\":%u,\"known_repeat\":%u,"
        "\"mgmt_frames\":%u,\"ctrl_frames\":%u,\"data_frames\":%u,\"eapol\":%u,"
        "\"unique_transmitter_count\":%u,\"unique_receiver_count\":%u,"
        "\"rssi_mean\":%ld,\"rssi_min\":%d,\"rssi_max\":%d,\"rssi_count\":%u,"
        "\"rssi_missing\":%lu,\"bssid_sketch_count\":%lu,\"bssid_sketch_saturated\":%s,"
        "\"rx_bytes_delta\":%lu,\"rx_consumed_delta\":%lu,\"rx_dropped_delta\":%lu,"
        "\"rx_callbacks_delta\":%lu,\"rx_queue_peak\":%lu,\"parser_errors_delta\":%lu,"
        "\"sd_bytes_delta\":%llu,\"raw_truncated\":%s}\n",
        (unsigned)FLIPPERGOTCHI_WALK_SCHEMA_VERSION,
        (unsigned long)seq,
        app->session_id,
        (unsigned long)furi_get_tick(),
        (unsigned long)app->cycle_count,
        (unsigned int)app->walk.segments,
        flippergotchi_walk_arm_name(app->walk.arm),
        app->walk.pair_id,
        bool_str(app->walk.warmup),
        bool_str(reference),
        action < FlipperGotchiActionKindCount ? flippergotchi_action_short_name(action) : "",
        (unsigned int)app->survey_channel_used,
        (unsigned int)(app->active_channel > 0 ? app->active_channel : app->survey_channel_used),
        (unsigned long)app->dwell_ms,
        (unsigned long)actual_dwell_ms,
        (unsigned long)flippergotchi_mission_elapsed_ms(&app->mission, furi_get_tick()),
        (unsigned int)app->decision_candidate_count,
        (long)app->decision_value_x100,
        (long)app->decision_runner_up_x100,
        app->decision_runner_up_action,
        reason ? reason : "",
        flippergotchi_execution_outcome_name(outcome->execution),
        flippergotchi_observation_outcome_name(outcome->observation),
        (unsigned int)stats->aps_seen,
        (unsigned int)stats->new_in_window,
        (unsigned int)stats->new_in_session,
        (unsigned int)stats->known_repeat,
        (unsigned int)stats->mgmt_frames,
        (unsigned int)stats->ctrl_frames,
        (unsigned int)stats->data_frames,
        (unsigned int)stats->eapol,
        (unsigned int)stats->unique_transmitter_count,
        (unsigned int)stats->unique_receiver_count,
        (long)rssi_mean,
        (int)stats->rssi_min,
        (int)stats->rssi_max,
        (unsigned int)stats->rssi_count,
        (unsigned long)rssi_missing,
        (unsigned long)stats->bssid_hash_count,
        bool_str(stats->bssid_hash_count >= COUNT_OF(stats->bssid_hashes)),
        (unsigned long)(uart_stats.rx_bytes > app->rx_snapshot ?
                            uart_stats.rx_bytes - app->rx_snapshot :
                            0),
        (unsigned long)(uart_stats.rx_consumed_bytes > app->rx_consumed_snapshot ?
                            uart_stats.rx_consumed_bytes - app->rx_consumed_snapshot :
                            0),
        (unsigned long)(uart_stats.rx_dropped > app->dropped_snapshot ?
                            uart_stats.rx_dropped - app->dropped_snapshot :
                            0),
        (unsigned long)(uart_stats.rx_callbacks > app->rx_callbacks_snapshot ?
                            uart_stats.rx_callbacks - app->rx_callbacks_snapshot :
                            0),
        (unsigned long)uart_stats.rx_queue_high_watermark,
        (unsigned long)(app->parser_errors > app->parser_snapshot ?
                            app->parser_errors - app->parser_snapshot :
                            0),
        (unsigned long long)(sd_written > app->sd_written_snapshot ?
                                 sd_written - app->sd_written_snapshot :
                                 0),
        bool_str(app->raw_frame_truncated));
}

static bool flippergotchi_wait_or_stop(FlipperGotchiApp* app, uint32_t delay_ms) {
    uint32_t waited = 0;

    while(waited < delay_ms) {
        if(app->stop_requested) return true;

        uint32_t step = MIN(100UL, delay_ms - waited);
        furi_delay_ms(step);
        waited += step;
    }

    return app->stop_requested;
}

static uint32_t flippergotchi_duration_seconds(uint32_t dwell_ms) {
    return MAX(1UL, (dwell_ms + 999UL) / 1000UL);
}

static int32_t flippergotchi_router_or_csi_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    const FlipperGotchiActionDescriptor* descriptor = flippergotchi_action_descriptor(action);
    uint32_t cycle_count = 0;
    uint32_t dwell_ms = flippergotchi_action_effective_duration_ms(app, action);
    uint8_t passive_channel = flippergotchi_action_preview_channel(app, action);
    char command[FLIPPERGOTCHI_WIFI_COMMAND_SIZE];
    uint32_t sample_divisor =
        action == FlipperGotchiActionKindPassiveCsiRaw || action == FlipperGotchiActionKindRouterCsiRaw ?
            FLIPPERGOTCHI_SENSING_ROUTER_RAW_SAMPLE :
            FLIPPERGOTCHI_SENSING_ROUTER_SUMMARY_SAMPLE;
    uint32_t ping_hz =
        action == FlipperGotchiActionKindRouterCsiRaw ?
            FLIPPERGOTCHI_SENSING_ROUTER_RAW_PING_HZ :
            FLIPPERGOTCHI_SENSING_ROUTER_SUMMARY_PING_HZ;

    if(action == FlipperGotchiActionKindPassiveCsiSummary) {
        sample_divisor = FLIPPERGOTCHI_SENSING_PASSIVE_SUMMARY_SAMPLE;
    } else if(action == FlipperGotchiActionKindPassiveCsiRaw) {
        sample_divisor = FLIPPERGOTCHI_SENSING_PASSIVE_RAW_SAMPLE;
    }

    flippergotchi_write_start_debug(
        app, "worker: action=%s enter\n", flippergotchi_action_short_name(action));

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    furi_mutex_release(app->io_mutex);

    flippergotchi_reset_sensing_capabilities(app);
    flippergotchi_set_stage(app, "fgcap", passive_channel, dwell_ms, cycle_count, "Capability probe");
    flippergotchi_tx_line(app, "fgcap");
    flippergotchi_wait_for_capabilities(app, 400);
    flippergotchi_write_start_debug(
        app,
        "worker: fgcap seen=%d api=%u wifi=%d link=%d csi=%d raw=%d\n",
        app->capabilities.seen ? 1 : 0,
        app->capabilities.api_version,
        app->capabilities.wifi_session ? 1 : 0,
        app->capabilities.link_rssi ? 1 : 0,
        app->capabilities.csi ? 1 : 0,
        app->capabilities.raw_csi ? 1 : 0);

    if(action == FlipperGotchiActionKindPassiveCsiSummary ||
       action == FlipperGotchiActionKindPassiveCsiRaw) {
        char channel_command[24];
        snprintf(channel_command, sizeof(channel_command), "channel -s %u", passive_channel);
        flippergotchi_set_stage(
            app, "csi-chan", passive_channel, dwell_ms, cycle_count, "Setting passive CSI channel");
        flippergotchi_write_start_debug(
            app, "worker: tx passive channel=%u\n", passive_channel);
        flippergotchi_tx_line(app, channel_command);
        if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
            flippergotchi_write_start_debug(app, "worker: stop during passive channel settle\n");
            return 0;
        }

        snprintf(
            command,
            sizeof(command),
            "csi -start -src passive -fmt %s -sample %lu -duration %lu",
            descriptor->output_kind == FlipperGotchiActionOutputCsiRaw ? "raw" : "summary",
            (unsigned long)sample_divisor,
            (unsigned long)flippergotchi_duration_seconds(dwell_ms));
        flippergotchi_set_stage(
            app,
            descriptor->output_kind == FlipperGotchiActionOutputCsiRaw ?
                "csi-passive-raw" :
                "csi-passive-summary",
            passive_channel,
            dwell_ms,
            cycle_count,
            command);
        flippergotchi_write_start_debug(app, "worker: tx passive csi start\n");
        flippergotchi_tx_line(app, command);
        bool stop_waiting = flippergotchi_wait_or_stop(app, dwell_ms);
        flippergotchi_write_start_debug(app, "worker: tx passive csi status\n");
        flippergotchi_tx_line(app, "csi -status");
        flippergotchi_wait_or_stop(app, 200);
        flippergotchi_write_start_debug(app, "worker: tx passive csi stop\n");
        flippergotchi_tx_line(app, "csi -stop");
        flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);
        flippergotchi_model_set_status(
            app,
            FlipperGotchiRunStateRunning,
            stop_waiting ? "Passive CSI stopped" : "Passive CSI done, OK close");
        return 0;
    }

    const FlipperGotchiWiFiProfile* profile = flippergotchi_wifi_profiles_selected(app->wifi_profiles);
    if(!profile) {
        flippergotchi_write_start_debug(app, "worker: no selected profile after fgcap\n");
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Add/select a WiFi profile");
        return 0;
    }
    if(flippergotchi_contains_quote(profile->ssid) || flippergotchi_contains_quote(profile->password)) {
        flippergotchi_write_start_debug(app, "worker: profile contains quote\n");
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateError, "Quotes not supported in profile");
        return 0;
    }

    bool use_v2 = flippergotchi_router_session_can_use_wifi_api(&app->capabilities);
    bool legacy_fallback = false;
    const bool router_speed_test = (action == FlipperGotchiActionKindRouterSpeedTest);
    FlipperGotchiCapabilityState legacy_capabilities = {0};
    flippergotchi_write_start_debug(
        app,
        "worker: profile=%s use_v2=%d router_speed_test=%d\n",
        profile->ssid,
        use_v2 ? 1 : 0,
        router_speed_test ? 1 : 0);

    bool connect_ok = false;
    const FlipperGotchiCapabilityState* connect_capabilities =
        use_v2 ? &app->capabilities : &legacy_capabilities;
    connect_ok = flippergotchi_router_session_build_connect_command(
        command, sizeof(command), connect_capabilities, profile);

    if(!connect_ok) {
        flippergotchi_write_start_debug(app, "worker: connect command build failed\n");
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Profile command too long");
        return 0;
    }

    const char* status_command = use_v2 ? "wifi -status" :
                                          flippergotchi_router_session_status_command(
                                              &legacy_capabilities);
    const char* disconnect_command = use_v2 ? "wifi -disconnect" :
                                              flippergotchi_router_session_disconnect_command(
                                                  &legacy_capabilities);
    const uint32_t connect_wait_ms = 10000U;
    const uint32_t speed_connect_wait_ms = 15000U;
    const uint32_t legacy_connect_wait_ms = 30000U;

    flippergotchi_set_stage(
        app,
        use_v2 ? "wifi-connect" : "join-legacy",
        0,
        dwell_ms,
        cycle_count,
        use_v2 ? "Connecting router session" : "Legacy router join");
    flippergotchi_write_start_debug(app, "worker: tx connect\n");
    flippergotchi_tx_line(app, command);

    if(router_speed_test && use_v2) {
        bool ready = flippergotchi_wait_for_router_link_ready(app, speed_connect_wait_ms, true);
        if(!ready) {
            flippergotchi_log_router_link_snapshot(app, "worker: wifi-connect not ready");
            flippergotchi_write_start_debug(
                app, "worker: falling back to legacy join for router speed test\n");

            if(!flippergotchi_router_session_build_connect_command(
                   command, sizeof(command), &legacy_capabilities, profile)) {
                flippergotchi_tx_line(app, disconnect_command);
                flippergotchi_model_set_status(
                    app, FlipperGotchiRunStateError, "Profile command too long");
                return 0;
            }

            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            flippergotchi_router_link_state_reset_locked(app);
            furi_mutex_release(app->io_mutex);

            disconnect_command =
                flippergotchi_router_session_disconnect_command(&legacy_capabilities);
            flippergotchi_set_stage(
                app, "join-legacy", 0, dwell_ms, cycle_count, "Legacy router join fallback");
            flippergotchi_write_start_debug(app, "worker: tx connect fallback\n");
            flippergotchi_tx_line(app, command);
            ready = flippergotchi_wait_for_router_link_ready(app, legacy_connect_wait_ms, true);
        }

        if(!ready) {
            flippergotchi_log_router_link_snapshot(app, "worker: router join not ready");
            flippergotchi_tx_line(app, disconnect_command);
            flippergotchi_model_set_status(
                app, FlipperGotchiRunStateError, "Router join timed out");
            return 0;
        }
    } else if(!use_v2) {
        bool ready = flippergotchi_wait_for_router_link_ready(app, legacy_connect_wait_ms, true);
        if(!ready) {
            flippergotchi_log_router_link_snapshot(app, "worker: legacy router join not ready");
            flippergotchi_tx_line(app, disconnect_command);
            flippergotchi_model_set_status(
                app, FlipperGotchiRunStateError, "Router join timed out");
            return 0;
        }
    } else if(flippergotchi_wait_or_stop(app, connect_wait_ms)) {
        flippergotchi_write_start_debug(app, "worker: stop during connect wait\n");
        flippergotchi_tx_line(app, disconnect_command);
        return 0;
    }

    if(use_v2 && !router_speed_test && !app->stop_requested) {
        bool ready = false;
        bool failed = false;
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        ready = flippergotchi_router_link_ready_locked(app, false);
        failed = app->router_connect_failed;
        furi_mutex_release(app->io_mutex);

        if(!ready && !failed) {
            ready = flippergotchi_wait_for_router_link_ready(app, 3000, false);
            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            failed = app->router_connect_failed;
            furi_mutex_release(app->io_mutex);
        }

        if(!ready && failed) {
            /* CONNECT_FAILED is definitive for this attempt. Retry once before
             * declaring the owned link down. */
            flippergotchi_write_start_debug(app, "worker: wifi-connect failed, retry once\n");
            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            flippergotchi_router_link_state_reset_locked(app);
            furi_mutex_release(app->io_mutex);
            flippergotchi_wait_or_stop(app, 200);
            flippergotchi_tx_line(app, command);
            ready = flippergotchi_wait_for_router_link_ready(app, connect_wait_ms, false);
            if(!ready) {
                flippergotchi_write_start_debug(app, "worker: wifi-connect retry failed\n");
                if(!flippergotchi_router_session_build_connect_command(
                       command, sizeof(command), &legacy_capabilities, profile)) {
                    flippergotchi_tx_line(app, disconnect_command);
                    flippergotchi_model_set_status(
                        app, FlipperGotchiRunStateError, "Router connect failed");
                    return 0;
                }

                /* The legacy join path accepts some APs that reject the v2
                 * session API. Try it once, then use its teardown command. */
                flippergotchi_write_start_debug(
                    app, "worker: falling back to legacy join after wifi-connect failure\n");
                furi_mutex_acquire(app->io_mutex, FuriWaitForever);
                flippergotchi_router_link_state_reset_locked(app);
                furi_mutex_release(app->io_mutex);
                disconnect_command =
                    flippergotchi_router_session_disconnect_command(&legacy_capabilities);
                furi_mutex_acquire(app->io_mutex, FuriWaitForever);
                app->router_legacy_fallback_active = true;
                furi_mutex_release(app->io_mutex);
                flippergotchi_tx_line(app, command);
                ready = flippergotchi_wait_for_router_link_ready(
                    app, legacy_connect_wait_ms, false);
                if(!ready) {
                    flippergotchi_write_start_debug(app, "worker: legacy join fallback failed\n");
                    flippergotchi_tx_line(app, disconnect_command);
                    flippergotchi_model_set_status(
                        app, FlipperGotchiRunStateError, "Router connect failed");
                    return 0;
                }
                legacy_fallback = true;
            }
        } else if(!ready) {
            flippergotchi_write_start_debug(app, "worker: wifi-connect no link after grace\n");
            flippergotchi_tx_line(app, disconnect_command);
            flippergotchi_model_set_status(
                app, FlipperGotchiRunStateError, "Router connect timed out");
            return 0;
        }
    }

    if(use_v2 && !legacy_fallback && !router_speed_test) {
        if(flippergotchi_router_session_build_maintain_command(
               command,
               sizeof(command),
               ping_hz,
               FLIPPERGOTCHI_SENSING_LINK_RSSI_HZ)) {
            flippergotchi_write_start_debug(app, "worker: tx maintain\n");
            flippergotchi_tx_line(app, command);
        }
        flippergotchi_write_start_debug(app, "worker: tx status\n");
        flippergotchi_tx_line(app, status_command);
        if(flippergotchi_wait_or_stop(app, 300)) {
            flippergotchi_write_start_debug(app, "worker: stop during status wait\n");
            flippergotchi_tx_line(app, disconnect_command);
            return 0;
        }
    }

    if(action == FlipperGotchiActionKindRouterLinkCheck) {
        flippergotchi_write_start_debug(app, "worker: router link monitor wait\n");
        flippergotchi_set_stage(app, "router-link", 0, dwell_ms, cycle_count, "Monitoring router link");
        bool stop_waiting = flippergotchi_wait_or_stop(app, dwell_ms);
        flippergotchi_tx_line(app, disconnect_command);
        flippergotchi_model_set_status(
            app,
            FlipperGotchiRunStateRunning,
            stop_waiting ? "Router link stopped" : "Router link done, OK close");
        return 0;
    }

    if(action == FlipperGotchiActionKindRouterSpeedTest) {
        if(!app->speed_test_config.valid) {
            flippergotchi_router_speed_test_config_load(app->storage, &app->speed_test_config);
        }
        bool has_throughput_target = app->speed_test_config.valid;

        if(!flippergotchi_router_session_build_ping_command(
               command, sizeof(command), "gw", 10)) {
            flippergotchi_tx_line(app, disconnect_command);
            flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Ping command too long");
            return 0;
        }

        flippergotchi_set_stage(
            app, "router-ping", 0, 5000, cycle_count, "Ping local gateway 10 times");
        flippergotchi_tx_line(app, command);
        if(flippergotchi_wait_or_stop(app, 5000)) {
            flippergotchi_tx_line(app, disconnect_command);
            flippergotchi_model_set_status(app, FlipperGotchiRunStateRunning, "Router speed stopped");
            return 0;
        }

        flippergotchi_wait_for_link_ping_result(app, 1500);
        bool ping_seen = false;
        bool ping_ok = false;
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        ping_seen = app->router_link_ping_seen;
        ping_ok = app->router_link_ping_ok;
        furi_mutex_release(app->io_mutex);
        if(!ping_seen || !ping_ok) {
            flippergotchi_write_start_debug(
                app,
                "worker: ping result unusable seen=%d ok=%d\n",
                ping_seen ? 1 : 0,
                ping_ok ? 1 : 0);
            flippergotchi_tx_line(app, disconnect_command);
            flippergotchi_model_set_status(
                app, FlipperGotchiRunStateRunning, "Router ping failed");
            return 0;
        }

        if(!has_throughput_target) {
            flippergotchi_write_start_debug(
                app, "worker: no throughput target, gateway ping-only mode\n");
            flippergotchi_tx_line(app, disconnect_command);
            flippergotchi_model_set_status(
                app, FlipperGotchiRunStateRunning, "Router ping done, OK close");
            return 0;
        }

        if(!flippergotchi_router_session_build_throughput_command(
               command,
               sizeof(command),
               "udp",
               app->speed_test_config.target_ip,
               app->speed_test_config.udp_port,
               app->speed_test_config.duration_ms)) {
            flippergotchi_tx_line(app, disconnect_command);
            flippergotchi_model_set_status(
                app, FlipperGotchiRunStateError, "UDP throughput command too long");
            return 0;
        }

        flippergotchi_set_stage(
            app,
            "router-udp",
            0,
            app->speed_test_config.duration_ms,
            cycle_count,
            "UDP local throughput test");
        flippergotchi_tx_line(app, command);
        if(flippergotchi_wait_or_stop(app, app->speed_test_config.duration_ms + 1500U)) {
            flippergotchi_tx_line(app, disconnect_command);
            flippergotchi_model_set_status(
                app, FlipperGotchiRunStateRunning, "Router speed stopped");
            return 0;
        }

        if(app->speed_test_config.tcp_enabled && app->speed_test_config.tcp_port > 0) {
            if(!flippergotchi_router_session_build_throughput_command(
                   command,
                   sizeof(command),
                   "tcp",
                   app->speed_test_config.target_ip,
                   app->speed_test_config.tcp_port,
                   app->speed_test_config.duration_ms)) {
                flippergotchi_tx_line(app, disconnect_command);
                flippergotchi_model_set_status(
                    app, FlipperGotchiRunStateError, "TCP throughput command too long");
                return 0;
            }

            flippergotchi_set_stage(
                app,
                "router-tcp",
                0,
                app->speed_test_config.duration_ms,
                cycle_count,
                "TCP local throughput test");
            flippergotchi_tx_line(app, command);
            if(flippergotchi_wait_or_stop(app, app->speed_test_config.duration_ms + 1500U)) {
                flippergotchi_tx_line(app, disconnect_command);
                flippergotchi_model_set_status(
                    app, FlipperGotchiRunStateRunning, "Router speed stopped");
                return 0;
            }
        }

        flippergotchi_tx_line(app, disconnect_command);
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateRunning, "Router speed test done, OK close");
        return 0;
    }

    snprintf(
        command,
        sizeof(command),
        "csi -start -src router -fmt %s -sample %lu -ping %lu -duration %lu",
        descriptor->output_kind == FlipperGotchiActionOutputCsiRaw ? "raw" : "summary",
        (unsigned long)sample_divisor,
        (unsigned long)ping_hz,
        (unsigned long)flippergotchi_duration_seconds(dwell_ms));
    flippergotchi_set_stage(
        app,
        descriptor->output_kind == FlipperGotchiActionOutputCsiRaw ?
            "csi-router-raw" :
            "csi-router-summary",
        0,
        dwell_ms,
        cycle_count,
        command);
    flippergotchi_write_start_debug(app, "worker: tx router csi start\n");
    flippergotchi_tx_line(app, command);
    bool stop_waiting = flippergotchi_wait_or_stop(app, dwell_ms);
    flippergotchi_tx_line(app, "csi -status");
    flippergotchi_wait_or_stop(app, 200);
    flippergotchi_tx_line(app, "csi -stop");
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);
    flippergotchi_tx_line(
        app, flippergotchi_router_session_disconnect_command(&app->capabilities));

    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "Router CSI stopped" : "Router CSI done, OK close");
    return 0;
}

static bool flippergotchi_manual_scheduler_bootstrap(
    FlipperGotchiApp* app,
    FlipperGotchiActionKind action,
    uint32_t cycle_count) {
    uint32_t bootstrap_ms =
        FLIPPERGOTCHI_AP_SCAN_DWELL_MS > 0 ? FLIPPERGOTCHI_AP_SCAN_DWELL_MS : 5000;

    flippergotchi_set_stage(
        app,
        "bootstrap-scan",
        0,
        bootstrap_ms,
        cycle_count,
        "Bootstrap AP Scan for scheduler candidates");
    flippergotchi_write_start_debug(
        app,
        "worker: action=%s bootstrap scheduler with %s\n",
        flippergotchi_action_short_name(action),
        FLIPPERGOTCHI_AP_SCAN_COMMAND);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_AP_SCAN_COMMAND);
    bool stop_waiting = flippergotchi_wait_or_stop(app, bootstrap_ms);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);

    if(stop_waiting) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateRunning, "Bootstrap stopped");
        return false;
    }

    /* Let buffered scan telemetry land before choosing the first manual dwell channel. */
    if(flippergotchi_wait_or_stop(app, 250)) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateRunning, "Bootstrap stopped");
        return false;
    }

    bool have_channel = false;
    uint8_t selected_channel = 0;
    uint32_t selected_dwell_ms = 0;

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    selected_channel = flippergotchi_channel_scheduler_next(&app->scheduler);
    selected_dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
    if(selected_channel > 0) {
        app->active_channel = selected_channel;
        app->dwell_ms = (app->dwell_override_ms[action] > 0U) ?
                            app->dwell_override_ms[action] :
                            selected_dwell_ms;
        have_channel = true;
    }
    furi_mutex_release(app->io_mutex);

    flippergotchi_write_start_debug(
        app,
        "worker: action=%s bootstrap selected channel=%u dwell_ms=%lu have_channel=%d\n",
        flippergotchi_action_short_name(action),
        selected_channel,
        (unsigned long)selected_dwell_ms,
        have_channel ? 1 : 0);

    if(!have_channel) {
        selected_channel = FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;
        selected_dwell_ms = flippergotchi_action_effective_duration_ms(app, action);

        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->active_channel = selected_channel;
        app->dwell_ms = selected_dwell_ms;
        furi_mutex_release(app->io_mutex);

        flippergotchi_write_start_debug(
            app,
            "worker: action=%s bootstrap fallback channel=%u dwell_ms=%lu\n",
            flippergotchi_action_short_name(action),
            selected_channel,
            (unsigned long)selected_dwell_ms);
        return true;
    }

    return have_channel;
}

static bool flippergotchi_action_uses_lab_view(FlipperGotchiActionKind action) {
    return action == FlipperGotchiActionKindLabTxStatus ||
           action == FlipperGotchiActionKindLabTxArm ||
           action == FlipperGotchiActionKindLabTxDisarm ||
           action == FlipperGotchiActionKindWifiLabSta ||
           action == FlipperGotchiActionKindWifiLabSoftAp ||
           action == FlipperGotchiActionKindBleLabAdv ||
           action == FlipperGotchiActionKindBleLabGattServer ||
           action == FlipperGotchiActionKindBleLabGattClient ||
           action == FlipperGotchiActionKindEspNowPeer;
}

static void flippergotchi_format_lab_lines_locked(
    const FlipperGotchiApp* app,
    char l1[40],
    char l2[40],
    char l3[40]) {
    l1[0] = '\0';
    l2[0] = '\0';
    l3[0] = '\0';
    if(!app) return;

    const FlipperGotchiLabState* st = &app->lab_state;
    const FlipperGotchiLabOpResult* op = &st->last_op;
    FlipperGotchiActionKind act = app->running_action;

    int8_t wq = op->wifi_pwr_valid ? op->wifi_pwr_qdbm : st->wifi_actual_qdbm;
    int w_whole = wq / 4;
    int w_frac = ((wq < 0 ? -wq : wq) % 4) * 25;
    int8_t bp = op->ble_pwr_valid ? op->ble_pwr_dbm : st->ble_actual_dbm;

    if(act == FlipperGotchiActionKindLabTxStatus || act == FlipperGotchiActionKindLabTxArm ||
       act == FlipperGotchiActionKindLabTxDisarm) {
        if(!st->fgcap_seen && !st->uinfo_seen && !st->tx_status_seen) {
            snprintf(l1, 40, "Backend: no response");
            snprintf(l2, 40, "TX: fail-closed");
            snprintf(l3, 40, "Check S3 UART wiring");
            return;
        }
        snprintf(
            l1,
            40,
            "%s %s %lus",
            flippergotchi_lab_profile_name(st->profile),
            st->tx_armed ? "ARM" : "DIS",
            (unsigned long)(st->tx_remaining_ms / 1000U));
        snprintf(
            l2,
            40,
            "W:%d.%02ddBm B:%ddBm cal:%u",
            w_whole,
            w_frac,
            (int)bp,
            st->sdr_calibrated ? 1U : 0U);
        snprintf(
            l3,
            40,
            "sc:%s G:%c AP:%c EN:%c",
            st->tx_scope_name[0] ? st->tx_scope_name : "none",
            st->gatt_enabled ? 'Y' : 'N',
            st->wifi_ap_enabled ? 'Y' : 'N',
            st->espnow_enabled ? 'Y' : 'N');
        return;
    }

    if(act == FlipperGotchiActionKindBleLabGattServer && !op->valid) {
        if(st->gatt_passkey_seen) {
            snprintf(l1, 40, "BLE PIN: %s (MITM)", st->gatt_passkey);
        } else {
            snprintf(
                l1,
                40,
                "GATT Srv (%s) wait",
                app->lab_config.ble_auth_mitm ? "mitm" : "enc");
        }
        snprintf(l2, 40, "BLE:%ddBm sc:%s", (int)bp, st->tx_scope_name);
        snprintf(l3, 40, "OK/Back: STOP now");
        return;
    }

    if(!op->valid) {
        snprintf(
            l1,
            40,
            "%s %s",
            flippergotchi_lab_profile_name(st->profile),
            st->tx_armed ? "ARMED" : "DISARMED");
        snprintf(l2, 40, "W:%d.%02ddBm B:%ddBm", w_whole, w_frac, (int)bp);
        snprintf(l3, 40, "Owner:%s OK:STOP", st->rf_owner);
        return;
    }

    if(act == FlipperGotchiActionKindWifiLabSoftAp) {
        snprintf(
            l1,
            40,
            "STA:%lu ch:%u W:%d.%02d",
            (unsigned long)op->clients_connected,
            (unsigned int)op->channel,
            w_whole,
            w_frac);
        snprintf(
            l2,
            40,
            "RX:%lu/%luB TX:%lu/%luB",
            (unsigned long)op->rx_pkts,
            (unsigned long)op->rx_bytes,
            (unsigned long)op->tx_pkts,
            (unsigned long)op->tx_bytes);
        snprintf(
            l3,
            40,
            "CRC:%s %.14s %.14s",
            op->integrity_ok ? "OK" : "NO",
            op->stop_reason[0] ? op->stop_reason : op->step,
            op->rf_owner[0] ? op->rf_owner : st->rf_owner);
    } else if(act == FlipperGotchiActionKindWifiLabSta) {
        snprintf(
            l1,
            40,
            "Conn:%c IP:%c R:%d W:%d.%02d",
            op->connected ? 'Y' : 'N',
            op->ip_acquired ? 'Y' : 'N',
            (int)op->rssi,
            w_whole,
            w_frac);
        snprintf(
            l2,
            40,
            "RX:%lu/%luB TX:%lu/%luB",
            (unsigned long)op->rx_pkts,
            (unsigned long)op->rx_bytes,
            (unsigned long)op->tx_pkts,
            (unsigned long)op->tx_bytes);
        snprintf(
            l3,
            40,
            "CRC:%s %.14s %.14s",
            op->integrity_ok ? "OK" : "NO",
            op->stop_reason[0] ? op->stop_reason : op->step,
            op->rf_owner[0] ? op->rf_owner : st->rf_owner);
    } else if(act == FlipperGotchiActionKindBleLabGattServer) {
        snprintf(
            l1,
            40,
            "C:%c Auth:%c Rej:%lu",
            op->connected ? 'Y' : 'N',
            op->authenticated ? 'Y' : 'N',
            (unsigned long)op->unauth_rejects);
        snprintf(
            l2,
            40,
            "W:%lu R:%lu N:%lu B:%ddBm",
            (unsigned long)op->writes,
            (unsigned long)op->reads,
            (unsigned long)op->notifies,
            (int)bp);
        snprintf(
            l3,
            40,
            "CRC:%s %.14s %.14s",
            op->integrity_ok ? "OK" : "NO",
            op->stop_reason[0] ? op->stop_reason : op->step,
            op->rf_owner[0] ? op->rf_owner : st->rf_owner);
    } else if(act == FlipperGotchiActionKindBleLabGattClient) {
        snprintf(
            l1,
            40,
            "C:%c Auth:%c Echo:%c",
            op->connected ? 'Y' : 'N',
            op->authenticated ? 'Y' : 'N',
            op->echo_match ? 'Y' : 'N');
        snprintf(
            l2,
            40,
            "W:%c R:%c N:%c B:%ddBm",
            op->wrote ? 'Y' : 'N',
            op->read_ok ? 'Y' : 'N',
            op->notify_ok ? 'Y' : 'N',
            (int)bp);
        snprintf(
            l3,
            40,
            "CRC:%s %.14s %.14s",
            op->integrity_ok ? "OK" : "NO",
            op->stop_reason[0] ? op->stop_reason : op->step,
            op->rf_owner[0] ? op->rf_owner : st->rf_owner);
    } else if(act == FlipperGotchiActionKindBleLabAdv) {
        snprintf(l1, 40, "Adv:%s B:%ddBm", op->ok ? "OK" : "FAIL", (int)bp);
        snprintf(
            l2,
            40,
            "Stop:%s",
            op->stop_reason[0] ? op->stop_reason : op->step);
        snprintf(
            l3,
            40,
            "Own:%.14s Arm:%u G:%c",
            op->rf_owner[0] ? op->rf_owner : st->rf_owner,
            op->tx_armed ? 1U : 0U,
            op->guard_ok ? 'Y' : 'N');
    } else if(act == FlipperGotchiActionKindEspNowPeer) {
        snprintf(
            l1,
            40,
            "Peer:%c Enc:%c W:%d.%02d",
            op->peer_bound ? 'Y' : 'N',
            op->encrypted ? 'Y' : 'N',
            w_whole,
            w_frac);
        snprintf(
            l2,
            40,
            "TX:%lu RX:%lu ACK:%lu",
            (unsigned long)op->sent,
            (unsigned long)op->rx_pkts,
            (unsigned long)op->acks_ok);
        snprintf(
            l3,
            40,
            "CRC:%s AE:%lu %.14s",
            op->integrity_ok ? "OK" : "NO",
            (unsigned long)op->auth_err,
            op->stop_reason[0] ? op->stop_reason : op->step);
    }
}

static void flippergotchi_update_lab_view(FlipperGotchiApp* app, const char* status_override) {
    char l1[40], l2[40], l3[40];
    bool active = false;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    active = flippergotchi_action_uses_lab_view(app->running_action);
    flippergotchi_format_lab_lines_locked(app, l1, l2, l3);
    furi_mutex_release(app->io_mutex);

    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->lab_view_active = active;
            strlcpy(model->lab_line1, l1, sizeof(model->lab_line1));
            strlcpy(model->lab_line2, l2, sizeof(model->lab_line2));
            strlcpy(model->lab_line3, l3, sizeof(model->lab_line3));
            if(status_override) {
                strlcpy(model->status, status_override, sizeof(model->status));
            }
        },
        true);
}

static void flippergotchi_write_lab_result_locked(
    FlipperGotchiApp* app,
    const char* event,
    const char* detail) {
    if(!app || !flippergotchi_storage_log_is_open(app->action_log)) return;
    const FlipperGotchiLabState* st = &app->lab_state;
    const FlipperGotchiLabOpResult* op = &st->last_op;
    char esc_detail[96];
    char esc_stop[32];
    char esc_owner[24];
    char esc_step[32];
    flippergotchi_json_escape(esc_detail, sizeof(esc_detail), detail ? detail : "");
    flippergotchi_json_escape(esc_stop, sizeof(esc_stop), op->stop_reason);
    flippergotchi_json_escape(
        esc_owner, sizeof(esc_owner), op->rf_owner[0] ? op->rf_owner : st->rf_owner);
    flippergotchi_json_escape(esc_step, sizeof(esc_step), op->step);

    /* Sanitized structured outcome: NEVER logs SSID, passphrase, MAC, key, or passkey. */
    flippergotchi_write_json_and_stream(
        app,
        app->action_log,
        app->module_json,
        sizeof(app->module_json),
        "{\"type\":\"lab_result\",\"fap_profile\":\"%s\",\"backend_profile\":\"%s\","
        "\"fw_version\":\"%s\",\"event\":\"%s\",\"action\":\"%s\",\"op\":\"%s\","
        "\"ok\":%s,\"connected\":%s,\"clients_connected\":%lu,\"authenticated\":%s,"
        "\"unauth_rejects\":%lu,\"rx_pkts\":%lu,\"tx_pkts\":%lu,"
        "\"rx_bytes\":%lu,\"tx_bytes\":%lu,\"reads\":%lu,\"writes\":%lu,\"notifies\":%lu,"
        "\"crc_err\":%lu,\"auth_err\":%lu,\"integrity_ok\":%s,\"echo_match\":%s,"
        "\"wifi_pwr_qdbm\":%d,\"ble_pwr_dbm\":%d,\"sdr_calibrated\":%s,"
        "\"tx_armed\":%s,\"tx_scope\":\"%s\",\"rf_owner\":\"%s\","
        "\"stop_reason\":\"%s\",\"step\":\"%s\",\"guard_ok\":%s,\"err\":%ld,"
        "\"detail\":\"%s\",\"tick\":%lu}\n",
        flippergotchi_build_profile_name(),
        flippergotchi_lab_profile_name(st->profile),
        st->fw_version,
        event ? event : "result",
        flippergotchi_action_short_name(app->running_action),
        op->op,
        bool_str(op->ok),
        bool_str(op->connected),
        (unsigned long)op->clients_connected,
        bool_str(op->authenticated),
        (unsigned long)op->unauth_rejects,
        (unsigned long)op->rx_pkts,
        (unsigned long)op->tx_pkts,
        (unsigned long)op->rx_bytes,
        (unsigned long)op->tx_bytes,
        (unsigned long)op->reads,
        (unsigned long)op->writes,
        (unsigned long)op->notifies,
        (unsigned long)op->crc_err,
        (unsigned long)op->auth_err,
        bool_str(op->integrity_ok),
        bool_str(op->echo_match),
        (int)(op->wifi_pwr_valid ? op->wifi_pwr_qdbm : st->wifi_actual_qdbm),
        (int)(op->ble_pwr_valid ? op->ble_pwr_dbm : st->ble_actual_dbm),
        bool_str(st->sdr_calibrated),
        bool_str(st->tx_armed),
        st->tx_scope_name,
        esc_owner,
        esc_stop,
        esc_step,
        bool_str(op->guard_ok),
        (long)op->err,
        esc_detail,
        (unsigned long)furi_get_tick());
}

static bool flippergotchi_lab_probe_backend(FlipperGotchiApp* app, uint32_t timeout_ms) {
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    flippergotchi_capability_state_reset(&app->capabilities);
    flippergotchi_lab_state_reset(&app->lab_state);
    furi_mutex_release(app->io_mutex);

    /* Read-only probe sequence; never sends stopscan (which would disarm an active lease). */
    flippergotchi_tx_line(app, "");
    furi_delay_ms(60);
    flippergotchi_tx_line(app, "fgcap");
    furi_delay_ms(80);
    flippergotchi_tx_line(app, "UINFO");
    furi_delay_ms(80);
    flippergotchi_tx_line(app, "UTX_STATUS");
    furi_delay_ms(80);
    flippergotchi_tx_line(app, "UTX_POWER");

    uint32_t waited = 0;
    while(waited < timeout_ms && !app->stop_requested) {
        bool ready = false;
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        ready = (app->lab_state.fgcap_seen || app->lab_state.uinfo_seen) &&
                app->lab_state.tx_status_seen && app->lab_state.power_seen;
        furi_mutex_release(app->io_mutex);
        if(ready) break;
        furi_delay_ms(50);
        waited += 50;
    }

    bool any_seen = false;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    any_seen = app->lab_state.fgcap_seen || app->lab_state.uinfo_seen ||
               app->lab_state.tx_status_seen || app->capabilities.seen;
    furi_mutex_release(app->io_mutex);

    flippergotchi_update_lab_view(app, NULL);
    return any_seen;
}

static int32_t flippergotchi_active_scan_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    uint32_t cycle_count = 0;
    uint32_t dwell_ms = flippergotchi_action_effective_duration_ms(app, action);
    uint8_t channel = flippergotchi_action_preview_channel(app, action);
    char command[FLIPPERGOTCHI_WIFI_COMMAND_SIZE];

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    furi_mutex_release(app->io_mutex);

    /* Fail-closed backend capability negotiation before any active probe TX. */
    flippergotchi_set_stage(app, "lab-probe", channel, dwell_ms, cycle_count, "Probing backend");
    flippergotchi_lab_probe_backend(app, 1200);

    bool is_s3_unified = false;
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    bool rx_only = false;
#endif
    char deny_reason[48] = "";
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    is_s3_unified = (app->lab_state.profile != FlipperGotchiBackendProfileUnknown);
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    rx_only = app->lab_state.rx_only ||
              (app->lab_state.profile == FlipperGotchiBackendProfileRxOnly);
#endif
    bool admitted = flippergotchi_lab_check_backend_admission(
        action, &app->capabilities, &app->lab_state, 0U, deny_reason, sizeof(deny_reason));
    furi_mutex_release(app->io_mutex);

#if FLIPPERGOTCHI_PUBLIC_RELEASE
    if(!admitted) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_lab_result_locked(app, "denied", deny_reason);
        furi_mutex_release(app->io_mutex);
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, deny_reason);
        return 0;
    }
#else
    if(rx_only || (is_s3_unified && !admitted)) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_lab_result_locked(app, "denied", deny_reason);
        furi_mutex_release(app->io_mutex);
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, deny_reason);
        return 0;
    }
#endif

    if(action == FlipperGotchiActionKindDirectedActiveScan) {
        FlipperGotchiTargetedBeaconSnifferPlan plan;
        char reason[FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE];
        if(!flippergotchi_targeted_beacon_sniffer_build_plan(
               &app->active_targets_config, &plan, true, 0, reason, sizeof(reason))) {
            flippergotchi_model_set_status(app, FlipperGotchiRunStateError, reason);
            return 0;
        }
        if(flippergotchi_contains_quote(plan.ssid)) {
            flippergotchi_model_set_status(
                app, FlipperGotchiRunStateError, "Quotes not supported in target SSID");
            return 0;
        }
        channel = plan.channel;
        snprintf(
            command,
            sizeof(command),
            "%s -ssid \"%s\" -channel %u -duration %lu",
            flippergotchi_action_command(action),
            plan.ssid,
            channel,
            (unsigned long)dwell_ms);
    } else if(is_s3_unified) {
        uint8_t scan_ch = app->channel_override_by_action[action];
        if(!flippergotchi_lab_build_wifi_active_cmd(command, sizeof(command), scan_ch)) {
            flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Invalid scan channel");
            return 0;
        }
    } else {
        snprintf(
            command,
            sizeof(command),
            "%s -channel %u -duration %lu",
            flippergotchi_action_command(action),
            channel,
            (unsigned long)dwell_ms);
    }

    flippergotchi_set_stage(
        app,
        action == FlipperGotchiActionKindDirectedActiveScan ? "directed-active-scan" :
                                                              "active-scan",
        channel,
        dwell_ms,
        cycle_count,
        command);
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    flippergotchi_lab_op_result_reset(&app->lab_state.last_op);
    furi_mutex_release(app->io_mutex);
    flippergotchi_tx_line(app, command);
    bool stop_waiting = flippergotchi_wait_or_stop(app, dwell_ms + 1000U);
    if(is_s3_unified) {
        if(stop_waiting) flippergotchi_tx_line(app, "STOP");
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_lab_result_locked(app, "complete", stop_waiting ? "stopped" : "done");
        furi_mutex_release(app->io_mutex);
    } else {
        flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);
    }

    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "Active scan stopped" : "Active scan done, OK close");
    return 0;
}

static int32_t flippergotchi_targeted_beacon_sniffer_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    FlipperGotchiTargetedBeaconSnifferPlan plan;
    char reason[FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE];
    uint8_t fallback_channel = flippergotchi_action_preview_channel(app, action);

    /* Prefer the configured owned/target AP; with none staged, degrade to a plain
       channel-locked beacon dwell on the preview channel (same passive transport). */
    bool have_plan = flippergotchi_targeted_beacon_sniffer_build_plan(
        &app->active_targets_config, &plan, true, fallback_channel, reason, sizeof(reason));
    if(!have_plan) {
        have_plan = flippergotchi_targeted_beacon_sniffer_build_plan(
            &app->active_targets_config, &plan, false, fallback_channel, reason, sizeof(reason));
    }
    if(!have_plan) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, reason);
        return 0;
    }

    plan.dwell_ms = flippergotchi_action_effective_duration_ms(app, action);

    uint32_t cycle_count = 0;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    flippergotchi_sniff_target_arm_locked(app, &plan);
    furi_mutex_release(app->io_mutex);

    flippergotchi_targeted_beacon_sniffer_write_log(
        app->action_log,
        &plan,
        "armed",
        cycle_count,
        furi_get_tick(),
        0,
        plan.bssid[0] != '\0' || plan.ssid[0] != '\0' ? "configured target staged" :
                                                        "passive channel sniff staged");

    flippergotchi_set_stage(
        app, "target-chan", plan.channel, plan.dwell_ms, cycle_count, "Setting target channel");
    flippergotchi_tx_line(app, plan.channel_command);
    if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
        flippergotchi_targeted_beacon_sniffer_write_log(
            app->action_log,
            &plan,
            "stopped",
            cycle_count,
            furi_get_tick(),
            0,
            "stop before sniff");
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_sniff_target_reset_locked(app);
        furi_mutex_release(app->io_mutex);
        return 0;
    }

    flippergotchi_set_stage(
        app,
        "target-sniff",
        plan.channel,
        plan.dwell_ms,
        cycle_count,
        plan.bssid[0] != '\0' || plan.ssid[0] != '\0' ? "Sniffing configured target beacons" :
                                                        "Sniffing passive AP beacons");
    flippergotchi_targeted_beacon_sniffer_write_log(
        app->action_log,
        &plan,
        "start",
        cycle_count,
        furi_get_tick(),
        0,
        plan.sniff_command);
    flippergotchi_tx_line(app, plan.sniff_command);

    bool stop_waiting = flippergotchi_wait_or_stop(app, plan.dwell_ms);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);

    bool seen = false;
    int seen_rssi = 0;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    seen = app->sniff_target_seen;
    seen_rssi = app->sniff_target_rssi;
    flippergotchi_sniff_target_reset_locked(app);
    furi_mutex_release(app->io_mutex);

    flippergotchi_targeted_beacon_sniffer_write_log(
        app->action_log,
        &plan,
        stop_waiting ? "stopped" : (seen ? "observed" : "missed"),
        cycle_count,
        furi_get_tick(),
        seen_rssi,
        stop_waiting ? "operator stop" : (seen ? "target observed" : "target not observed"));

    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "Targeted sniff stopped" :
                       (seen ? "Targeted sniff observed target" : "Targeted sniff missed target"));
    return 0;
}

#if !FLIPPERGOTCHI_PUBLIC_RELEASE
static int32_t flippergotchi_eapol_manual_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;

    /* Phase 5: a deliberate manual EAPOL capture is the operator's explicit
     * authorisation gesture for the autonomous Protocol-Lab loop. It does not
     * persist (the loaded config defaults to false), so it must be repeated each
     * session — there is no silent, permanent enable. */
    app->active_targets_config.protocol_lab_authorized = true;
    FlipperGotchiEapolCapturePlan plan;
    char reason[FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE];
    uint8_t fallback_channel = flippergotchi_action_preview_channel(app, action);

    if(!flippergotchi_eapol_manual_build_plan(
           &app->active_targets_config, &plan, fallback_channel, reason, sizeof(reason))) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, reason);
        return 0;
    }

    plan.dwell_ms = flippergotchi_action_effective_duration_ms(app, action);

    uint32_t cycle_count = 0;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    app->active_channel = plan.channel;
    app->dwell_ms = plan.dwell_ms;
    furi_mutex_release(app->io_mutex);

    flippergotchi_eapol_capture_write_log(
        app->action_log,
        &plan,
        "EAPOL Capture Manual",
        "armed",
        cycle_count,
        furi_get_tick(),
        0,
        plan.bssid[0] != '\0' ? "targeted manual reconnect capture staged" :
                                "manual reconnect capture staged");

    flippergotchi_set_stage(
        app, "eapol-chan", plan.channel, plan.dwell_ms, cycle_count, "Setting EAPOL channel");
    flippergotchi_tx_line(app, plan.channel_command);
    if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
        flippergotchi_eapol_capture_write_log(
            app->action_log,
            &plan,
            "EAPOL Capture Manual",
            "stopped",
            cycle_count,
            furi_get_tick(),
            0,
            "stop before manual EAPOL capture");
        return 0;
    }

    if(plan.clear_ap_command[0] != '\0') {
        flippergotchi_set_stage(
            app,
            "eapol-targets",
            plan.channel,
            plan.dwell_ms,
            cycle_count,
            "Clearing and selecting target AP");
        flippergotchi_tx_line(app, plan.clear_ap_command);
        if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
            flippergotchi_eapol_capture_write_log(
                app->action_log,
                &plan,
                "EAPOL Capture Manual",
                "stopped",
                cycle_count,
                furi_get_tick(),
                0,
                "stop before AP target clear");
            return 0;
        }
    }

    if(plan.clear_sta_command[0] != '\0') {
        flippergotchi_tx_line(app, plan.clear_sta_command);
        if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
            flippergotchi_eapol_capture_write_log(
                app->action_log,
                &plan,
                "EAPOL Capture Manual",
                "stopped",
                cycle_count,
                furi_get_tick(),
                0,
                "stop before station target clear");
            return 0;
        }
    }

    if(plan.add_ap_command[0] != '\0') {
        flippergotchi_tx_line(app, plan.add_ap_command);
        if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
            flippergotchi_eapol_capture_write_log(
                app->action_log,
                &plan,
                "EAPOL Capture Manual",
                "stopped",
                cycle_count,
                furi_get_tick(),
                0,
                "stop before AP target add");
            return 0;
        }
    }

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    flippergotchi_window_start_locked(app, plan.channel, plan.dwell_ms, cycle_count);
    furi_mutex_release(app->io_mutex);

    flippergotchi_set_stage(
        app,
        "eapol-manual",
        plan.channel,
        plan.dwell_ms,
        cycle_count,
        "Reconnect own client now");
    flippergotchi_eapol_capture_write_log(
        app->action_log,
        &plan,
        "EAPOL Capture Manual",
        "start",
        cycle_count,
        furi_get_tick(),
        0,
        plan.capture_command);
    flippergotchi_model_set_status(
        app, FlipperGotchiRunStateRunning, "Reconnect own client now");
    flippergotchi_tx_line(app, plan.capture_command);

    bool stop_waiting = flippergotchi_wait_or_stop(app, plan.dwell_ms);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);

    int observed_eapol = 0;
    bool raw_frame_seen = false;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    observed_eapol = app->window.eapol;
    app->last_eapol_observed = (uint16_t)observed_eapol;
    raw_frame_seen = app->raw_frame_artifact_seen;
    flippergotchi_window_finish_locked(app, stop_waiting ? "stop" : "module-complete");
    furi_mutex_release(app->io_mutex);

    char note[96];
    snprintf(
        note,
        sizeof(note),
        "raw_frame=%s",
        raw_frame_seen ? "yes" : "no");
    flippergotchi_eapol_capture_write_log(
        app->action_log,
        &plan,
        "EAPOL Capture Manual",
        stop_waiting ? "stopped" : (observed_eapol > 0 ? "observed" : "missed"),
        cycle_count,
        furi_get_tick(),
        observed_eapol,
        note);

    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "EAPOL manual stopped" :
                       (observed_eapol > 0 ? "EAPOL observed, OK close" :
                                             "No EAPOL yet, retry reconnect"));
    return 0;
}

static int32_t flippergotchi_eapol_deauth_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    FlipperGotchiEapolCapturePlan plan;
    char reason[FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE];

    if(!flippergotchi_eapol_deauth_build_plan(
           &app->active_targets_config, &plan, reason, sizeof(reason))) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, reason);
        return 0;
    }

    plan.dwell_ms = flippergotchi_action_effective_duration_ms(app, action);

    uint32_t cycle_count = 0;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    app->active_channel = plan.channel;
    app->dwell_ms = plan.dwell_ms;
    furi_mutex_release(app->io_mutex);

    flippergotchi_eapol_capture_write_log(
        app->action_log,
        &plan,
        "EAPOL Capture Deauth Lab",
        "armed",
        cycle_count,
        furi_get_tick(),
        0,
        "deauth-assisted EAPOL capture staged");

    flippergotchi_set_stage(
        app, "eapol-lab-chan", plan.channel, plan.dwell_ms, cycle_count, "Setting lab channel");
    flippergotchi_tx_line(app, plan.channel_command);
    if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
        flippergotchi_eapol_capture_write_log(
            app->action_log,
            &plan,
            "EAPOL Capture Deauth Lab",
            "stopped",
            cycle_count,
            furi_get_tick(),
            0,
            "stop before deauth lab capture");
        return 0;
    }

    flippergotchi_tx_line(app, plan.clear_ap_command);
    if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) return 0;
    flippergotchi_tx_line(app, plan.clear_sta_command);
    if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) return 0;
    flippergotchi_tx_line(app, plan.add_ap_command);
    if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) return 0;
    flippergotchi_tx_line(app, plan.add_sta_command);
    if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) return 0;

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    flippergotchi_window_start_locked(app, plan.channel, plan.dwell_ms, cycle_count);
    furi_mutex_release(app->io_mutex);

    flippergotchi_set_stage(
        app,
        "eapol-lab",
        plan.channel,
        plan.dwell_ms,
        cycle_count,
        "Capturing deauth-assisted EAPOL");
    flippergotchi_eapol_capture_write_log(
        app->action_log,
        &plan,
        "EAPOL Capture Deauth Lab",
        "start",
        cycle_count,
        furi_get_tick(),
        0,
        plan.capture_command);
    flippergotchi_tx_line(app, plan.capture_command);

    bool stop_waiting = flippergotchi_wait_or_stop(app, plan.dwell_ms);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);

    int observed_eapol = 0;
    bool raw_frame_seen = false;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    observed_eapol = app->window.eapol;
    app->last_eapol_observed = (uint16_t)observed_eapol;
    raw_frame_seen = app->raw_frame_artifact_seen;
    flippergotchi_window_finish_locked(app, stop_waiting ? "stop" : "module-complete");
    furi_mutex_release(app->io_mutex);

    char note[96];
    snprintf(note, sizeof(note), "raw_frame=%s", raw_frame_seen ? "yes" : "no");
    flippergotchi_eapol_capture_write_log(
        app->action_log,
        &plan,
        "EAPOL Capture Deauth Lab",
        stop_waiting ? "stopped" : (observed_eapol > 0 ? "observed" : "missed"),
        cycle_count,
        furi_get_tick(),
        observed_eapol,
        note);

    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "EAPOL lab stopped" :
                       (observed_eapol > 0 ? "EAPOL lab observed, OK close" :
                                             "No EAPOL yet, retry lab"));
    return 0;
}

static int32_t flippergotchi_active_trial_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    FlipperGotchiActiveTrialPlan plan;
    char reason[FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE];

    if(!flippergotchi_active_trials_build_plan(
           &app->active_targets_config, &plan, reason, sizeof(reason))) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, reason);
        return 0;
    }

    plan.trial_ms = flippergotchi_action_effective_duration_ms(app, action);

    uint32_t cycle_count = 0;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    furi_mutex_release(app->io_mutex);

    flippergotchi_active_trials_write_log(
        app->action_log, &plan, "armed", cycle_count, furi_get_tick(), "operator started");

    flippergotchi_set_stage(
        app, "trial-chan", plan.channel, plan.trial_ms, cycle_count, "Setting lab channel");
    flippergotchi_tx_line(app, plan.channel_command);
    if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
        flippergotchi_active_trials_write_log(
            app->action_log,
            &plan,
            "stopped",
            cycle_count,
            furi_get_tick(),
            "stop before trial");
        return 0;
    }

    flippergotchi_set_stage(
        app, "active-trial", plan.channel, plan.trial_ms, cycle_count, "Active lab trial");
    flippergotchi_active_trials_write_log(
        app->action_log,
        &plan,
        "start",
        cycle_count,
        furi_get_tick(),
        "bounded lab AP trial");
    flippergotchi_tx_line(app, plan.trial_command);

    bool stop_waiting = flippergotchi_wait_or_stop(app, plan.trial_ms);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);
    flippergotchi_active_trials_write_log(
        app->action_log,
        &plan,
        stop_waiting ? "stopped" : "complete",
        cycle_count,
        furi_get_tick(),
        stop_waiting ? "operator stop" : "time limit reached");

    flippergotchi_model_set_status(
        app, FlipperGotchiRunStateRunning, stop_waiting ? "Trial stopped" : "Trial done, OK close");
    return 0;
}
#endif /* !FLIPPERGOTCHI_PUBLIC_RELEASE */

static int32_t flippergotchi_module_command_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    const char* command = flippergotchi_action_command(action);

    if(!command || command[0] == '\0') {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "No UART command configured");
        return 0;
    }

    uint32_t cycle_count = 0;
    uint32_t dwell_ms = flippergotchi_action_effective_duration_ms(app, action);
    uint8_t channel = 0;
    uint8_t fixed_channel =
        (flippergotchi_action_supports_channel_param(action) &&
         app->channel_override_by_action[action] >= 1 &&
         app->channel_override_by_action[action] <= 14) ?
            app->channel_override_by_action[action] :
            0U;
    bool use_scheduler_channel = flippergotchi_action_uses_scheduler(action) && fixed_channel == 0U;

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    if(use_scheduler_channel) {
        channel = flippergotchi_channel_scheduler_current(&app->scheduler);
        if(app->dwell_override_ms[action] == 0U) {
            dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
        }
    }
    furi_mutex_release(app->io_mutex);

    if(fixed_channel != 0U) {
        channel = fixed_channel;
        char channel_command[24];
        snprintf(channel_command, sizeof(channel_command), "channel -s %u", channel);
        flippergotchi_set_stage(app, "channel", channel, dwell_ms, cycle_count, "Setting channel");
        flippergotchi_tx_line(app, channel_command);
        if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
            return 0;
        }
    } else if(use_scheduler_channel) {
        if(channel == 0) {
            if(!flippergotchi_manual_scheduler_bootstrap(app, action, cycle_count)) {
                if(!app->stop_requested) {
                    flippergotchi_model_set_status(
                        app, FlipperGotchiRunStateError, "No channels after bootstrap");
                }
                return 0;
            }

            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            channel = flippergotchi_channel_scheduler_current(&app->scheduler);
            if(app->dwell_override_ms[action] == 0U) {
                dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
            }
            furi_mutex_release(app->io_mutex);
        }

        char channel_command[24];
        snprintf(channel_command, sizeof(channel_command), "channel -s %u", channel);
        flippergotchi_set_stage(app, "channel", channel, dwell_ms, cycle_count, "Setting channel");
        flippergotchi_tx_line(app, channel_command);
        if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_CHANNEL_SETTLE_MS)) {
            return 0;
        }
    } else if(dwell_ms == 0) {
        dwell_ms = 5000;
    }

    flippergotchi_set_stage(app, command, channel, dwell_ms, cycle_count, command);
    if(flippergotchi_action_writes_windows(action)) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_channel_scheduler_mark_visit(&app->scheduler, channel);
        flippergotchi_window_start_locked(app, channel, dwell_ms, cycle_count);
        app->dwell_ms = dwell_ms;
        furi_mutex_release(app->io_mutex);
    }

    flippergotchi_tx_line(app, command);
    bool stop_waiting = flippergotchi_wait_or_stop(app, dwell_ms);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);

    if(flippergotchi_action_writes_windows(action)) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_window_finish_locked(app, stop_waiting ? "stop" : "module-complete");
        if(!stop_waiting && use_scheduler_channel) {
            uint8_t next_channel = flippergotchi_channel_scheduler_next(&app->scheduler);
            app->active_channel = next_channel;
            app->dwell_ms = (app->dwell_override_ms[action] > 0U) ?
                                app->dwell_override_ms[action] :
                                flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
        }
        furi_mutex_release(app->io_mutex);
    }

    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "Module stopped" : "Module done, OK close");
    return 0;
}

/**
 * Collect the app's per-run signals and delegate to the pure derivation.
 * Kept here only as an adapter; the decision itself is in
 * services/action_outcome_derive.c so it can be tested without hardware.
 */
static FlipperGotchiActionOutcome
    flippergotchi_action_outcome(const FlipperGotchiApp* app, FlipperGotchiActionKind action) {
    FlipperGotchiOutcomeSignals signals = {
        .stopped = app->stop_requested,
        .target_seen = app->sniff_target_seen,
        .router_ip_seen = app->router_join_ip_seen,
        .speed_test_seen = app->latest_speed_test_seen,
        .telemetry_events = app->telemetry_events,
        .event_snapshot = app->event_snapshot,
    };
    return flippergotchi_action_outcome_from_signals(&signals, action);
}

/**
 * Append the outcome to the module log. Additive: existing records unchanged.
 *
 * The belief digest rides along so one record shows both "what happened" and
 * "what the agent believes now" without a second file.
 */
static void flippergotchi_write_action_outcome_locked(
    FlipperGotchiApp* app,
    FlipperGotchiActionKind action,
    const FlipperGotchiActionOutcome* outcome,
    const FlipperGotchiBeliefDigest* digest,
    uint8_t belief_channel) {
    if(!app || !outcome) return;
    if(!flippergotchi_storage_log_is_open(app->action_log)) return;

    FlipperGotchiUartStats health;
    flippergotchi_uart_link_get_stats(app->uart, &health);

    flippergotchi_write_json_and_stream(
        app,
        app->action_log,
        app->module_json,
        sizeof(app->module_json),
        "{\"type\":\"outcome\",\"session_id\":\"%s\",\"tick\":%lu,\"cycle\":%lu,"
        "\"action\":\"%s\",\"execution\":\"%s\",\"observation\":\"%s\","
        "\"channel\":%u,\"dwell_ms\":%lu,\"policy_reason\":\"%s\","
        "\"events\":%lu,\"novelty\":%lu,"
        "\"health\":{\"rx_bytes\":%lu,\"uart_dropped\":%lu,\"rx_consumed\":%lu,"
        "\"rx_callbacks\":%lu,\"rx_queue_peak\":%lu,\"rx_max_chunk\":%lu,"
        "\"parser_errors\":%lu},"
        "\"belief\":{\"measured\":%lu,\"empty\":%lu,\"fault\":%lu,\"unmeasured\":%lu,"
        "\"exposure_ms\":%lu,\"novelty_count\":%lu,\"best_score_x100\":%ld}}\n",
        app->session_id,
        (unsigned long)furi_get_tick(),
        (unsigned long)app->cycle_count,
        action < FlipperGotchiActionKindCount ? flippergotchi_action_short_name(action) : "",
        flippergotchi_execution_outcome_name(outcome->execution),
        flippergotchi_observation_outcome_name(outcome->observation),
        (unsigned int)belief_channel,
        (unsigned long)app->dwell_ms,
        app->active_policy_reason,
        (unsigned long)(app->telemetry_events - app->event_snapshot),
        (unsigned long)(app->unique_bssids - app->bssid_snapshot),
        (unsigned long)health.rx_bytes,
        (unsigned long)health.rx_dropped,
        (unsigned long)health.rx_consumed_bytes,
        (unsigned long)health.rx_callbacks,
        (unsigned long)health.rx_queue_high_watermark,
        (unsigned long)health.rx_max_chunk,
        (unsigned long)app->parser_errors,
        (unsigned long)(digest ? digest->measured_cells : 0),
        (unsigned long)(digest ? digest->empty_cells : 0),
        (unsigned long)(digest ? digest->fault_cells : 0),
        (unsigned long)(digest ? digest->unmeasured_cells : 0),
        (unsigned long)(digest ? digest->total_exposure_ms : 0),
        (unsigned long)(digest ? digest->novelty_count : 0),
        (long)(digest ? digest->best_score_x100 : 0));
}

/* Phase 4 — Owned-Link autonomous mission.
 *
 * Tends the OWNER's own router: connect, hold the link, and characterise it with
 * router CSI on a cadence. It is router-transport only — it never injects frames
 * at third parties, so launching it cannot widen what the operator is permitted
 * to do. Connect failures are backed off and, after a bounded number of attempts,
 * the mission stops (it never thrashes the radio forever). Capability re-probe
 * and (re)connect happen inside router_or_csi_worker every cycle, which gives
 * radio recovery and link re-establishment for free. */
static int32_t flippergotchi_owned_link_worker(void* context) {
    FlipperGotchiApp* app = context;
    const FlipperGotchiActionKind selected_action = FlipperGotchiActionKindOwnedLinkAgent;
    uint32_t connect_failures = 0;
    uint32_t cycle_count = 0;

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    flippergotchi_router_link_state_reset_locked(app);
    furi_mutex_release(app->io_mutex);

    while(!app->stop_requested) {
        FlipperGotchiStopReason stop_reason =
            flippergotchi_mission_should_stop(&app->mission, furi_get_tick());
        if(stop_reason != FlipperGotchiStopNone) {
            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            snprintf(
                app->active_policy_reason,
                sizeof(app->active_policy_reason),
                "mission %s stopped after %lu cycle(s), %lu ms",
                flippergotchi_stop_reason_name(stop_reason),
                (unsigned long)app->mission.cycles,
                (unsigned long)flippergotchi_mission_elapsed_ms(&app->mission, furi_get_tick()));
            flippergotchi_write_module_metadata_locked(app, "mission-stop");
            furi_mutex_release(app->io_mutex);
            break;
        }

        /* Mission plan: keep the link with RouterLinkCheck each cycle; on a
           cadence, characterise it with RouterCsiSummary (only if the radio
           reports CSI capability). */
        FlipperGotchiActionKind step = FlipperGotchiActionKindRouterLinkCheck;
        if((cycle_count % FLIPPERGOTCHI_OWNED_LINK_CSI_EVERY) ==
               (FLIPPERGOTCHI_OWNED_LINK_CSI_EVERY - 1U) &&
           flippergotchi_capability_state_supports(
               &app->capabilities,
               FlipperGotchiActionCapCsi | FlipperGotchiActionCapWifiSession)) {
            step = FlipperGotchiActionKindRouterCsiSummary;
        }

        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->running_action = step;
        strlcpy(
            app->active_policy_reason,
            step == FlipperGotchiActionKindRouterCsiSummary ?
                "owned-link: router CSI characterisation" :
                "owned-link: connect + maintain link",
            sizeof(app->active_policy_reason));
        /* Fresh connect-failure flag for this cycle (the link handler only sets
           it on failure, so without this a single old failure would persist). */
        app->router_connect_failed = false;
        flippergotchi_write_module_metadata_locked(app, "cycle");
        furi_mutex_release(app->io_mutex);

        flippergotchi_router_or_csi_worker(app);

        /* Connect-failure handling. */
        if(step == FlipperGotchiActionKindRouterLinkCheck && app->router_connect_failed) {
            connect_failures++;
            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            snprintf(
                app->active_policy_reason,
                sizeof(app->active_policy_reason),
                "owned-link: connect failed %lu/%lu, backing off",
                (unsigned long)connect_failures,
                (unsigned long)FLIPPERGOTCHI_OWNED_LINK_MAX_CONNECT_FAILS);
            flippergotchi_write_module_metadata_locked(app, "owned-link-fault");
            furi_mutex_release(app->io_mutex);
            if(connect_failures >= FLIPPERGOTCHI_OWNED_LINK_MAX_CONNECT_FAILS) {
                furi_mutex_acquire(app->io_mutex, FuriWaitForever);
                snprintf(
                    app->active_policy_reason,
                    sizeof(app->active_policy_reason),
                    "owned-link: router unavailable after %lu attempts",
                    (unsigned long)connect_failures);
                flippergotchi_write_module_metadata_locked(app, "mission-stop");
                furi_mutex_release(app->io_mutex);
                break;
            }
            if(flippergotchi_wait_or_stop(app, FLIPPERGOTCHI_OWNED_LINK_BACKOFF_MS)) break;
            continue;
        }
        connect_failures = 0;

        flippergotchi_mission_note_value(&app->mission, 0);
        cycle_count++;

        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->running_action = selected_action;
        furi_mutex_release(app->io_mutex);
    }

    return 0;
}

#if !FLIPPERGOTCHI_PUBLIC_RELEASE
/* Phase 5 — Protocol-Lab autonomous mission (dev profile only). */
static int32_t flippergotchi_protocol_lab_worker(void* context) {
    FlipperGotchiApp* app = context;
    const FlipperGotchiActionKind selected_action = FlipperGotchiActionKindProtocolLabAgent;

    if(!app->active_targets_config.protocol_lab_authorized) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateError, "Protocol Lab: not authorised");
        snprintf(
            app->active_policy_reason,
            sizeof(app->active_policy_reason),
            "protocol-lab: blocked; authorize (manual capture or protocol_lab_authorized=1)");
        flippergotchi_write_module_metadata_locked(app, "protocol-lab-blocked");
        furi_mutex_release(app->io_mutex);
        return 0;
    }

    while(!app->stop_requested) {
        FlipperGotchiStopReason stop_reason =
            flippergotchi_mission_should_stop(&app->mission, furi_get_tick());
        if(stop_reason != FlipperGotchiStopNone) {
            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            snprintf(
                app->active_policy_reason,
                sizeof(app->active_policy_reason),
                "mission %s stopped after %lu cycle(s), %lu ms",
                flippergotchi_stop_reason_name(stop_reason),
                (unsigned long)app->mission.cycles,
                (unsigned long)flippergotchi_mission_elapsed_ms(&app->mission, furi_get_tick()));
            flippergotchi_write_module_metadata_locked(app, "mission-stop");
            furi_mutex_release(app->io_mutex);
            break;
        }

        /* Only a PASSIVE EAPOL capture is performed here. No transmission. */
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->running_action = FlipperGotchiActionKindEapolCaptureManual;
        strlcpy(
            app->active_policy_reason,
            "protocol-lab: passive EAPOL capture (no transmit)",
            sizeof(app->active_policy_reason));
        flippergotchi_write_module_metadata_locked(app, "cycle");
        furi_mutex_release(app->io_mutex);

        flippergotchi_eapol_manual_worker(app);

        /* Evidence verification. A 4-way handshake exchange yields at least two
           EAPOL frames in a single reconnect capture, so >= 2 is our "handshake
           validated" signal. */
        bool handshake = app->last_eapol_observed >= 2U;

        /* Execution + evidence record. */
        FlipperGotchiEapolCapturePlan plan;
        memset(&plan, 0, sizeof(plan));
        plan.channel = app->active_channel;
        snprintf(
            plan.ssid, sizeof(plan.ssid), "%s", app->active_targets_config.primary.ssid);
        snprintf(
            plan.bssid, sizeof(plan.bssid), "%s", app->active_targets_config.primary.bssid);
        char note[96];
        snprintf(
            note,
            sizeof(note),
            "handshake=%s authorized=yes",
            handshake ? "validated" : "no");
        flippergotchi_eapol_capture_write_log(
            app->action_log,
            &plan,
            "Protocol Lab (Auto)",
            handshake ? "handshake-validated" :
                        (app->last_eapol_observed > 0 ? "eapol-observed" : "eapol-missed"),
            app->mission.cycles,
            furi_get_tick(),
            (int)app->last_eapol_observed,
            note);

        flippergotchi_mission_note_value(&app->mission, 0);

        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->running_action = selected_action;
        furi_mutex_release(app->io_mutex);
    }

    return 0;
}
#endif /* !FLIPPERGOTCHI_PUBLIC_RELEASE */

/**
 * Synthetic UART stress sink. It sends no commands to the radio: the ESP32 runs
 * a numbered/checksummed stream sketch on its UART TX while this worker keeps
 * the Flipper RX path, counters and raw log writing for a fixed window.
 */
static int32_t flippergotchi_uart_stress_sink_worker(void* context) {
    FlipperGotchiApp* app = context;
    const uint32_t duration_ms = FLIPPERGOTCHI_UART_STRESS_SINK_MS;

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->running_action = FlipperGotchiActionKindUartStressSink;
    app->dwell_ms = duration_ms;
    strlcpy(
        app->active_policy_reason,
        "uart-stress: numbered synthetic frames, no RF commands",
        sizeof(app->active_policy_reason));
    flippergotchi_write_module_metadata_locked(app, "stress-start");
    furi_mutex_release(app->io_mutex);

    app->event_snapshot = app->telemetry_events;
    app->bssid_snapshot = app->unique_bssids;
    FlipperGotchiUartStats before;
    flippergotchi_uart_link_get_stats(app->uart, &before);
    app->rx_snapshot = before.rx_bytes;
    app->dropped_snapshot = before.rx_dropped;
    app->rx_consumed_snapshot = before.rx_consumed_bytes;
    app->rx_callbacks_snapshot = before.rx_callbacks;
    app->parser_snapshot = app->parser_errors;
    app->sd_written_snapshot = (uint32_t)flippergotchi_walk_sd_bytes_locked(app);

    flippergotchi_wait_or_stop(app, duration_ms);

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    flippergotchi_write_module_metadata_locked(app, "stress-stop");
    furi_mutex_release(app->io_mutex);
    return 0;
}

static bool flippergotchi_action_is_sdr(FlipperGotchiActionKind action) {
    return action == FlipperGotchiActionKindSdrSpectrum ||
           action == FlipperGotchiActionKindSdrPower ||
           action == FlipperGotchiActionKindSdrSnapshot;
}

/* sdr_session_cmd_* produce LF-terminated lines, but uart_link_tx_line() adds
   the LF itself. Strip it so logs/UI status do not contain embedded newlines. */
static void flippergotchi_trim_line_ending(char* line) {
    if(!line) return;
    size_t len = strlen(line);
    while(len > 0 && (line[len - 1] == '\n' || line[len - 1] == '\r')) {
        line[--len] = '\0';
    }
}

/* The ESP32 bridge answers fgcap asynchronously over the 115200-baud UART.
   A fixed 400 ms wait is too short for the first reply after app startup; wait
   for the parsed capability instead, with a bounded timeout. */
static bool flippergotchi_wait_for_sdr_capability(FlipperGotchiApp* app, uint32_t timeout_ms) {
    uint32_t waited = 0;

    while(waited < timeout_ms) {
        if(app->stop_requested) return false;

        bool ready = false;
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        ready = app->sdr_capabilities.sdr;
        furi_mutex_release(app->io_mutex);
        if(ready) return true;

        uint32_t step = MIN(50UL, timeout_ms - waited);
        furi_delay_ms(step);
        waited += step;
    }

    return false;
}

static int32_t flippergotchi_sdr_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    char command[FLIPPERGOTCHI_WIFI_COMMAND_SIZE];
    uint32_t cycle_count = 0;
    uint32_t dwell_ms = flippergotchi_action_effective_duration_ms(app, action);

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    furi_mutex_release(app->io_mutex);

    flippergotchi_write_start_debug(app, "worker: sdr action=%s enter\n",
                                    flippergotchi_action_short_name(action));
    flippergotchi_set_stage(app, "sdr-fgcap", 0, dwell_ms, cycle_count, "SDR capability probe");
    flippergotchi_tx_line(app, "fgcap");
    if(!flippergotchi_wait_for_sdr_capability(app, 3000)) {
        if(app->stop_requested) return 0;
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateError, "SDR bridge unavailable");
        return 0;
    }

    uint8_t channel = app->channel_override_by_action[action];
    int freq_mhz = 2437;
    if(channel >= 1 && channel <= 14) freq_mhz = 2412 + 5 * ((int)channel - 1);
    flippergotchi_write_start_debug(app, "sdr: capability ok channel=%u freq=%d\n",
                                    channel, freq_mhz);

    if(sdr_session_cmd_config(
           command, sizeof(command), freq_mhz, 16, 256, 4, "auto") == 0) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "SDR config too long");
        return 0;
    }
    flippergotchi_trim_line_ending(command);
    flippergotchi_write_start_debug(app, "sdr: config cmd=%s\n", command);
    flippergotchi_set_stage(app, "sdr-config", channel, dwell_ms, cycle_count, command);
    flippergotchi_tx_line(app, command);
    if(flippergotchi_wait_or_stop(app, 250)) return 0;

    bool ok = false;
    const char* stage = "sdr";
    if(action == FlipperGotchiActionKindSdrSpectrum) {
        ok = sdr_session_cmd_spectrum(command, sizeof(command), dwell_ms) != 0;
        stage = "sdr-spectrum";
    } else if(action == FlipperGotchiActionKindSdrPower) {
        ok = sdr_session_cmd_power(command, sizeof(command), dwell_ms) != 0;
        stage = "sdr-power";
    } else {
        ok = sdr_session_cmd_snapshot(command, sizeof(command), 2048) != 0;
        stage = "sdr-snapshot";
    }
    if(!ok) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "SDR command too long");
        return 0;
    }
    flippergotchi_trim_line_ending(command);

    flippergotchi_set_stage(app, stage, channel, dwell_ms, cycle_count, command);
    flippergotchi_tx_line(app, command);
    bool stop_waiting = flippergotchi_wait_or_stop(app, dwell_ms);
    flippergotchi_tx_line(app, "fgradio stop");
    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "SDR stopped" : "SDR done, OK close");
    return 0;
}

static bool flippergotchi_wait_for_ble_capability(FlipperGotchiApp* app, uint32_t timeout_ms) {
    uint32_t waited = 0;

    while(waited < timeout_ms) {
        if(app->stop_requested) return false;

        bool ready = false;
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        ready = app->sdr_capabilities.ble;
        furi_mutex_release(app->io_mutex);
        if(ready) return true;

        uint32_t step = MIN(50UL, timeout_ms - waited);
        furi_delay_ms(step);
        waited += step;
    }

    return false;
}

static int32_t flippergotchi_ble_observer_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    char command[FLIPPERGOTCHI_WIFI_COMMAND_SIZE];
    uint32_t cycle_count = 0;
    uint32_t scan_ms = 3000U;
    if(app->dwell_override_ms[action] > 0U) {
        scan_ms = app->dwell_override_ms[action];
    }
    if(scan_ms < 500U) scan_ms = 500U;
    if(scan_ms > 15000U) scan_ms = 15000U;

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    furi_mutex_release(app->io_mutex);

    flippergotchi_write_start_debug(app, "worker: ble_obs enter scan_ms=%lu\n",
                                    (unsigned long)scan_ms);
    flippergotchi_set_stage(app, "ble-fgcap", 0, scan_ms, cycle_count, "BLE capability probe");
    flippergotchi_tx_line(app, "fgcap");
    if(!flippergotchi_wait_for_ble_capability(app, 3000)) {
        if(app->stop_requested) return 0;
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateError, "BLE observer unavailable");
        return 0;
    }

    snprintf(command, sizeof(command), "ble -start %lu", (unsigned long)scan_ms);
    flippergotchi_set_stage(app, "ble-observer", 0, scan_ms, cycle_count, command);
    flippergotchi_tx_line(app, command);
    bool stop_waiting = flippergotchi_wait_or_stop(app, scan_ms + 1000U);
    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "BLE stopped" : "BLE done, OK close");
    return 0;
}

static int32_t flippergotchi_cell_scan_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    bool is_lte = (action == FlipperGotchiActionKindLteScan);
    char command[FLIPPERGOTCHI_WIFI_COMMAND_SIZE];
    uint32_t cycle_count = 0;
    uint32_t wait_ms = flippergotchi_action_effective_duration_ms(app, action);
    if(wait_ms < 2000U) wait_ms = 2000U;
    if(wait_ms > 15000U) wait_ms = 15000U;
    uint32_t freq_mhz = 2140U;
    uint32_t bursts = is_lte ? 12U : 8U;

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    furi_mutex_release(app->io_mutex);

    flippergotchi_write_start_debug(app, "worker: cell_scan rat=%s enter\n",
                                    is_lte ? "lte" : "nr");
    flippergotchi_set_stage(app, "cell-fgcap", 0, wait_ms, cycle_count, "Cell capability probe");
    flippergotchi_tx_line(app, "fgcap");
    if(!flippergotchi_wait_for_sdr_capability(app, 3000)) {
        if(app->stop_requested) return 0;
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateError, "SDR bridge unavailable");
        return 0;
    }

    snprintf(
        command,
        sizeof(command),
        "fgcell %s %lu %lu",
        is_lte ? "lte" : "nr",
        (unsigned long)freq_mhz,
        (unsigned long)bursts);
    flippergotchi_set_stage(
        app, is_lte ? "cell-lte-scan" : "cell-nr-scan", 0, wait_ms, cycle_count, command);
    flippergotchi_tx_line(app, command);
    bool stop_waiting = flippergotchi_wait_or_stop(app, wait_ms);
    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "Cell scan stopped" : "Cell scan done");
    return 0;
}

static int32_t flippergotchi_esp_bootloader_worker(void* context) {
    FlipperGotchiApp* app = context;
    flippergotchi_set_stage(
        app, "esp-boot", 0, FLIPPERGOTCHI_ESP_BOOTLOADER_DWELL_MS, app->cycle_count,
        FLIPPERGOTCHI_ESP_BOOTLOADER_COMMAND);
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->keep_otg_on_exit = true;
    furi_mutex_release(app->io_mutex);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_ESP_BOOTLOADER_COMMAND);
    flippergotchi_wait_or_stop(app, 1500U);
    flippergotchi_model_set_status(
        app, FlipperGotchiRunStateRunning, "ESP32 DL mode; open Flasher");
    return 0;
}

static int32_t flippergotchi_esp_power_cycle_worker(void* context) {
    FlipperGotchiApp* app = context;
    flippergotchi_set_stage(
        app, "esp-pwr", 0, FLIPPERGOTCHI_ESP_POWER_CYCLE_DWELL_MS, app->cycle_count,
        "5V OTG cycle");
    if(furi_hal_power_is_otg_enabled()) {
        furi_hal_power_disable_otg();
    }
    furi_delay_ms(600);
    uint8_t attempts = 0;
    while(!furi_hal_power_is_otg_enabled() && attempts++ < 5) {
        furi_hal_power_enable_otg();
        furi_delay_ms(10);
    }
    furi_delay_ms(500);
    flippergotchi_model_set_status(app, FlipperGotchiRunStateRunning, "ESP32 5V cycled");
    return 0;
}

static int32_t flippergotchi_lab_tx_status_worker(void* context) {
    FlipperGotchiApp* app = context;
    flippergotchi_set_stage(
        app,
        "lab-status",
        0,
        FLIPPERGOTCHI_LAB_TX_STATUS_DWELL_MS,
        app->cycle_count,
        "Probing S3 policy & power");

    bool seen = flippergotchi_lab_probe_backend(app, 1500U);
    if(!seen) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_lab_result_locked(app, "status_denied", "No S3 backend response");
        furi_mutex_release(app->io_mutex);
        flippergotchi_update_lab_view(app, "No S3 backend response");
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "No S3 backend response");
        return 0;
    }

    flippergotchi_tx_line(app, "USTATUS");
    flippergotchi_wait_or_stop(app, 250U);

    char status_msg[FLIPPERGOTCHI_STATUS_SIZE];
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    if(app->lab_state.rx_only || app->lab_state.profile == FlipperGotchiBackendProfileRxOnly) {
        snprintf(status_msg, sizeof(status_msg), "RX-only: TX unsupported");
    } else if(app->lab_state.profile == FlipperGotchiBackendProfileUnknown) {
        snprintf(status_msg, sizeof(status_msg), "Unsupported backend");
    } else if(app->lab_state.tx_armed) {
        snprintf(
            status_msg,
            sizeof(status_msg),
            "ARMED %lus (%s)",
            (unsigned long)(app->lab_state.tx_remaining_ms / 1000U),
            app->lab_state.tx_scope_name);
    } else {
        snprintf(status_msg, sizeof(status_msg), "DISARMED (OK close)");
    }
    flippergotchi_write_lab_result_locked(app, "status", status_msg);
    furi_mutex_release(app->io_mutex);

    flippergotchi_update_lab_view(app, status_msg);
    flippergotchi_model_set_status(app, FlipperGotchiRunStateRunning, status_msg);
    return 0;
}

static int32_t flippergotchi_lab_tx_gate_worker(void* context) {
    FlipperGotchiApp* app = context;
    bool is_arm = (app->running_action == FlipperGotchiActionKindLabTxArm);
    char cmd[96];

    if(!is_arm) {
        flippergotchi_set_stage(
            app, "lab-disarm", 0, FLIPPERGOTCHI_LAB_TX_GATE_DWELL_MS, app->cycle_count, "UTX_DISARM");
        flippergotchi_tx_line(app, "");
        furi_delay_ms(60);
        flippergotchi_tx_line(app, "STOP");
        furi_delay_ms(60);
        if(flippergotchi_lab_build_disarm_cmd(cmd, sizeof(cmd))) {
            flippergotchi_tx_line(app, cmd);
        }
        flippergotchi_wait_or_stop(app, 250U);
        flippergotchi_tx_line(app, "UTX_STATUS");
        flippergotchi_wait_or_stop(app, 250U);
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_lab_result_locked(app, "disarm", "manual");
        furi_mutex_release(app->io_mutex);
        flippergotchi_update_lab_view(app, "Lab TX disarmed");
        flippergotchi_model_set_status(app, FlipperGotchiRunStateRunning, "Lab TX disarmed");
        return 0;
    }

    uint32_t scope_mask =
        flippergotchi_lab_selectable_scope_mask(app->lab_config.arm_scope_index);
    uint32_t lease_ms = flippergotchi_action_effective_duration_ms(app, app->running_action);
    if(lease_ms < FLIPPERGOTCHI_LAB_ARM_MIN_MS) lease_ms = FLIPPERGOTCHI_LAB_ARM_MIN_MS;
    if(lease_ms > FLIPPERGOTCHI_LAB_ARM_MAX_MS) lease_ms = FLIPPERGOTCHI_LAB_ARM_MAX_MS;

    flippergotchi_set_stage(
        app, "lab-probe", 0, FLIPPERGOTCHI_LAB_TX_GATE_DWELL_MS, app->cycle_count, "Checking backend");
    flippergotchi_lab_probe_backend(app, 1200U);

    char deny_reason[48] = "";
    bool admitted = false;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    admitted = flippergotchi_lab_check_backend_admission(
        FlipperGotchiActionKindLabTxArm,
        &app->capabilities,
        &app->lab_state,
        scope_mask,
        deny_reason,
        sizeof(deny_reason));
    furi_mutex_release(app->io_mutex);

    if(!admitted) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_lab_result_locked(app, "arm_denied", deny_reason);
        furi_mutex_release(app->io_mutex);
        flippergotchi_update_lab_view(app, deny_reason);
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, deny_reason);
        return 0;
    }

    if(!flippergotchi_lab_build_arm_cmd(cmd, sizeof(cmd), scope_mask, lease_ms)) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Invalid arm args");
        return 0;
    }

    flippergotchi_set_stage(
        app, "lab-arm", 0, FLIPPERGOTCHI_LAB_TX_GATE_DWELL_MS, app->cycle_count, cmd);
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->skip_stopscan_on_exit = true;
    flippergotchi_lab_op_result_reset(&app->lab_state.last_op);
    furi_mutex_release(app->io_mutex);

    flippergotchi_tx_line(app, cmd);
    flippergotchi_wait_or_stop(app, 300U);
    flippergotchi_tx_line(app, "UTX_STATUS");
    flippergotchi_tx_line(app, "UTX_POWER");
    flippergotchi_wait_or_stop(app, 300U);

    bool armed = false;
    char status_msg[FLIPPERGOTCHI_STATUS_SIZE];
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    armed = app->lab_state.tx_armed;
    if(armed) {
        snprintf(
            status_msg,
            sizeof(status_msg),
            "Armed %s %lus",
            app->lab_state.tx_scope_name,
            (unsigned long)(lease_ms / 1000U));
    } else {
        app->skip_stopscan_on_exit = false;
        snprintf(status_msg, sizeof(status_msg), "Lab TX arm rejected");
    }
    flippergotchi_write_lab_result_locked(app, armed ? "armed" : "arm_rejected", status_msg);
    furi_mutex_release(app->io_mutex);

    flippergotchi_update_lab_view(app, status_msg);
    flippergotchi_model_set_status(
        app, armed ? FlipperGotchiRunStateRunning : FlipperGotchiRunStateError, status_msg);
    return 0;
}

static int32_t flippergotchi_standard_lab_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind action = app->running_action;
    uint32_t dwell_ms = flippergotchi_action_effective_duration_ms(app, action);
    uint8_t channel = flippergotchi_action_preview_channel(app, action);
    char command[FLIPPERGOTCHI_WIFI_COMMAND_SIZE];

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    uint32_t cycle_count = app->cycle_count;
    furi_mutex_release(app->io_mutex);

    flippergotchi_set_stage(app, "lab-probe", channel, dwell_ms, cycle_count, "Probing S3 backend");
    flippergotchi_lab_probe_backend(app, 1500U);

    char deny_reason[48] = "";
    bool admitted = false;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    admitted = flippergotchi_lab_check_backend_admission(
        action, &app->capabilities, &app->lab_state, 0U, deny_reason, sizeof(deny_reason));
    furi_mutex_release(app->io_mutex);

    if(!admitted) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_lab_result_locked(app, "denied", deny_reason);
        furi_mutex_release(app->io_mutex);
        flippergotchi_update_lab_view(app, deny_reason);
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, deny_reason);
        return 0;
    }

    bool built = false;
    const char* err_msg = "Invalid lab params";
    if(action == FlipperGotchiActionKindWifiLabSta) {
        const FlipperGotchiWiFiProfile* profile =
            flippergotchi_wifi_profiles_selected(app->wifi_profiles);
        if(!profile) {
            err_msg = "Select WiFi profile";
        } else {
            built = flippergotchi_lab_build_wifi_join_cmd(
                command,
                sizeof(command),
                profile->ssid,
                profile->password,
                dwell_ms,
                app->lab_config.sta_peer_ip,
                app->lab_config.echo_port,
                app->lab_config.sta_echo_count,
                app->lab_config.sta_use_tcp);
            if(!built) err_msg = "No spaces in SSID/pass";
        }
    } else if(action == FlipperGotchiActionKindWifiLabSoftAp) {
        const FlipperGotchiWiFiProfile* profile =
            flippergotchi_wifi_profiles_selected(app->wifi_profiles);
        if(!profile) {
            err_msg = "Select WiFi profile";
        } else if(strlen(profile->password) < 8U) {
            err_msg = "WPA2 pass >= 8 chars";
        } else {
            built = flippergotchi_lab_build_wifi_ap_cmd(
                command,
                sizeof(command),
                profile->ssid,
                profile->password,
                channel,
                dwell_ms,
                app->lab_config.echo_port);
            if(!built) err_msg = "Bad SoftAP SSID/pass/ch";
        }
    } else if(action == FlipperGotchiActionKindBleLabAdv) {
        uint32_t adv_ms = MIN(dwell_ms, 5000U);
        if(adv_ms < 100U) adv_ms = 100U;
        built = flippergotchi_lab_build_ble_adv_cmd(command, sizeof(command), adv_ms);
    } else if(action == FlipperGotchiActionKindBleLabGattServer) {
        built = flippergotchi_lab_build_ble_gatt_srv_cmd(
            command,
            sizeof(command),
            dwell_ms,
            app->lab_config.ble_auth_mitm,
            app->lab_ble_passkey);
        if(!built) err_msg = "Bad GATT server params";
    } else if(action == FlipperGotchiActionKindBleLabGattClient) {
        if(!flippergotchi_lab_mac_valid(app->lab_config.ble_peer_mac, false)) {
            err_msg = "Set BLE Peer MAC (params)";
        } else {
            built = flippergotchi_lab_build_ble_gatt_cli_cmd(
                command,
                sizeof(command),
                app->lab_config.ble_peer_mac,
                app->lab_config.ble_addr_type,
                MIN(dwell_ms, 15000U),
                "fg-lab-ping",
                app->lab_config.ble_auth_mitm,
                app->lab_ble_passkey);
            if(!built) err_msg = "Bad GATT client params";
        }
    } else if(action == FlipperGotchiActionKindEspNowPeer) {
        if(!app->lab_config.espnow_enabled) {
            err_msg = "Enable ESP-NOW in params";
        } else if(!flippergotchi_lab_mac_valid(app->lab_config.espnow_peer_mac, true)) {
            err_msg = "Set unicast Peer MAC";
        } else if(!flippergotchi_lab_token_safe(app->lab_espnow_key, 8U, 32U)) {
            err_msg = "Set 8-32c Key in params";
        } else {
            built = flippergotchi_lab_build_espnow_cmd(
                command,
                sizeof(command),
                channel,
                app->lab_config.espnow_count,
                app->lab_config.espnow_listen,
                app->lab_config.espnow_peer_mac,
                app->lab_espnow_key,
                dwell_ms,
                "FG-LAB-EN");
            if(!built) err_msg = "Bad ESP-NOW params";
        }
    }

    if(!built) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_lab_result_locked(app, "invalid_params", err_msg);
        furi_mutex_release(app->io_mutex);
        flippergotchi_update_lab_view(app, err_msg);
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, err_msg);
        return 0;
    }

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    flippergotchi_lab_op_result_reset(&app->lab_state.last_op);
    app->lab_state.gatt_passkey_seen = false;
    app->lab_state.gatt_passkey[0] = '\0';
    app->lab_state.uerr_seen = false;
    furi_mutex_release(app->io_mutex);

    flippergotchi_set_stage(
        app,
        flippergotchi_action_strategy(action),
        channel,
        dwell_ms,
        cycle_count,
        "Running low-power lab");
    flippergotchi_update_lab_view(app, "Running low-power lab");

    if(!flippergotchi_tx_line(app, command)) {
        memset(command, 0, sizeof(command));
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "TX blocked/failed");
        return 0;
    }
    memset(command, 0, sizeof(command)); /* Scrub any passphrase/key from stack immediately. */

    /* Wait for final summary line, refreshing live PIN/status, or cancel immediately on stop. */
    uint32_t waited = 0;
    uint32_t max_wait = dwell_ms + 5000U;
    bool op_done = false;
    bool cancelled = false;
    while(waited < max_wait) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        op_done = app->lab_state.last_op.valid || app->lab_state.uerr_seen;
        furi_mutex_release(app->io_mutex);
        if(op_done) break;

        if(app->stop_requested) {
            cancelled = true;
            flippergotchi_tx_line(app, "STOP");
            /* Give S3 brief window to emit final cancelled summary line. */
            uint32_t cwait = 0;
            while(cwait < 1200U) {
                furi_mutex_acquire(app->io_mutex, FuriWaitForever);
                op_done = app->lab_state.last_op.valid;
                furi_mutex_release(app->io_mutex);
                if(op_done) break;
                furi_delay_ms(50);
                cwait += 50;
            }
            break;
        }
        furi_delay_ms(50);
        waited += 50;
    }

    /* Post-op restore verification: confirm RF owner is IDLE and read gate state. */
    flippergotchi_tx_line(app, "USTATUS");
    flippergotchi_tx_line(app, "UTX_STATUS");
    furi_delay_ms(200);

    char summary[FLIPPERGOTCHI_STATUS_SIZE];
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    const FlipperGotchiLabOpResult* op = &app->lab_state.last_op;
    if(cancelled) {
        snprintf(
            summary,
            sizeof(summary),
            "Stopped (%s)",
            op->stop_reason[0] ? op->stop_reason : "cancelled");
    } else if(app->lab_state.uerr_seen && !op->valid) {
        snprintf(summary, sizeof(summary), "Err: %s", app->lab_state.uerr_msg);
    } else if(!op->valid) {
        snprintf(summary, sizeof(summary), "Timed out waiting S3");
    } else if(!op->ok) {
        snprintf(
            summary,
            sizeof(summary),
            "Fail: %s",
            op->stop_reason[0] ? op->stop_reason : op->step);
    } else if(action == FlipperGotchiActionKindWifiLabSoftAp) {
        snprintf(
            summary,
            sizeof(summary),
            op->clients_connected > 0 ? "SoftAP: %lu STA %s" : "SoftAP: 0 STA (idle)",
            (unsigned long)op->clients_connected,
            op->integrity_ok ? "CRC OK" : "no echo");
    } else if(action == FlipperGotchiActionKindWifiLabSta) {
        snprintf(
            summary,
            sizeof(summary),
            op->connected ? (op->integrity_ok ? "STA: conn + CRC OK" : "STA: connected") :
                            "STA: not connected");
    } else if(action == FlipperGotchiActionKindBleLabGattServer) {
        snprintf(
            summary,
            sizeof(summary),
            op->connected ? (op->authenticated ? "GATT Srv: auth OK" : "GATT Srv: unauth") :
                            "GATT Srv: 0 peers");
    } else if(action == FlipperGotchiActionKindBleLabGattClient) {
        snprintf(
            summary,
            sizeof(summary),
            (op->connected && op->echo_match && op->integrity_ok) ? "GATT Cli: echo OK" :
                                                                     "GATT Cli: incomplete");
    } else if(action == FlipperGotchiActionKindEspNowPeer) {
        snprintf(
            summary,
            sizeof(summary),
            (op->peer_bound && op->integrity_ok) ? "ESP-NOW: peer OK" : "ESP-NOW: no ACK");
    } else {
        snprintf(summary, sizeof(summary), "BLE Adv done, OK close");
    }
    flippergotchi_write_lab_result_locked(app, cancelled ? "cancelled" : "complete", summary);
    furi_mutex_release(app->io_mutex);

    flippergotchi_update_lab_view(app, summary);
    flippergotchi_model_set_status(
        app,
        (op_done && (op->ok || cancelled)) ? FlipperGotchiRunStateRunning :
                                             FlipperGotchiRunStateError,
        summary);
    return 0;
}

static int32_t flippergotchi_automation_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActionKind selected_action = app->running_action;

    if(!flippergotchi_action_is_admitted(selected_action)) {
        flippergotchi_write_start_debug(app, "worker: rejected non-admitted action\n");
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Excluded in release");
        return 0;
    }

    /* Phase 4/5: mission launchers. Protocol Lab is dev-only and excluded in public release. */
    if(selected_action == FlipperGotchiActionKindOwnedLinkAgent) {
        return flippergotchi_owned_link_worker(context);
    }
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    if(selected_action == FlipperGotchiActionKindProtocolLabAgent) {
        return flippergotchi_protocol_lab_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindActiveDeauthTrial) {
        return flippergotchi_active_trial_worker(context);
    }
#endif
    if(selected_action == FlipperGotchiActionKindTargetedBeaconSniffer) {
        return flippergotchi_targeted_beacon_sniffer_worker(context);
    }
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    if(selected_action == FlipperGotchiActionKindEapolCaptureManual) {
        return flippergotchi_eapol_manual_worker(context);
    }
    if(selected_action == FlipperGotchiActionKindEapolCaptureDeauthLab) {
        return flippergotchi_eapol_deauth_worker(context);
    }
#endif
    if(selected_action == FlipperGotchiActionKindActiveScan ||
       selected_action == FlipperGotchiActionKindDirectedActiveScan) {
        return flippergotchi_active_scan_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindLabTxStatus) {
        return flippergotchi_lab_tx_status_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindWifiLabSta ||
       selected_action == FlipperGotchiActionKindWifiLabSoftAp ||
       selected_action == FlipperGotchiActionKindBleLabAdv ||
       selected_action == FlipperGotchiActionKindBleLabGattServer ||
       selected_action == FlipperGotchiActionKindBleLabGattClient ||
       selected_action == FlipperGotchiActionKindEspNowPeer) {
        return flippergotchi_standard_lab_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindPassiveCsiSummary ||
       selected_action == FlipperGotchiActionKindPassiveCsiRaw ||
       selected_action == FlipperGotchiActionKindRouterLinkCheck ||
       selected_action == FlipperGotchiActionKindRouterSpeedTest ||
       selected_action == FlipperGotchiActionKindRouterCsiSummary ||
       selected_action == FlipperGotchiActionKindRouterCsiRaw) {
        return flippergotchi_router_or_csi_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindUartStressSink) {
        return flippergotchi_uart_stress_sink_worker(context);
    }

    if(flippergotchi_action_is_sdr(selected_action)) {
        return flippergotchi_sdr_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindBleObserver) {
        return flippergotchi_ble_observer_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindLteScan ||
       selected_action == FlipperGotchiActionKindNrScan) {
        return flippergotchi_cell_scan_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindEspBootloader) {
        return flippergotchi_esp_bootloader_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindEspPowerCycle) {
        return flippergotchi_esp_power_cycle_worker(context);
    }

    if(selected_action == FlipperGotchiActionKindLabTxArm ||
       selected_action == FlipperGotchiActionKindLabTxDisarm) {
        return flippergotchi_lab_tx_gate_worker(context);
    }

    if(selected_action != FlipperGotchiActionKindAutoAgent &&
       selected_action != FlipperGotchiActionKindSchedulerBenchmark &&
       selected_action != FlipperGotchiActionKindWalkSurvey) {
        return flippergotchi_module_command_worker(context);
    }

    bool walk_mode = selected_action == FlipperGotchiActionKindWalkSurvey;
    bool benchmark_mode = selected_action == FlipperGotchiActionKindSchedulerBenchmark;
    app->walk.active = walk_mode;
    flippergotchi_reset_sensing_capabilities(app);
    flippergotchi_set_stage(
        app,
        "fgcap",
        0,
        400,
        0,
        benchmark_mode ? "Benchmark capability probe" : "Auto-agent capability probe");
    flippergotchi_tx_line(app, "fgcap");
    flippergotchi_wait_for_capabilities(app, 400);

    while(!app->stop_requested) {
        /* Autonomous stop: budget, cycle limit or sustained low marginal value.
           Without this the agent is a belief-driven loop, not an autonomous one. */
        FlipperGotchiStopReason stop_reason =
            flippergotchi_mission_should_stop(&app->mission, furi_get_tick());
        if(stop_reason != FlipperGotchiStopNone) {
            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            snprintf(
                app->active_policy_reason,
                sizeof(app->active_policy_reason),
                "mission %s stopped after %lu cycle(s), %lu ms",
                flippergotchi_stop_reason_name(stop_reason),
                (unsigned long)app->mission.cycles,
                (unsigned long)flippergotchi_mission_elapsed_ms(
                    &app->mission, furi_get_tick()));
            flippergotchi_write_module_metadata_locked(app, "mission-stop");
            furi_mutex_release(app->io_mutex);
            break;
        }

        if(walk_mode) {
            char safety_reason[128] = "";
            uint64_t sd_total = 0;
            uint64_t sd_free = 0;
            storage_common_fs_info(app->storage, EXT_PATH("apps_data"), &sd_total, &sd_free);
            if(flippergotchi_walk_safety_stop(
                   &app->walk,
                   (uint32_t)flippergotchi_mission_elapsed_ms(&app->mission, furi_get_tick()),
                   furi_hal_power_get_pct(),
                   furi_hal_power_is_charging(),
                   sd_free,
                   safety_reason,
                   sizeof(safety_reason))) {
                furi_mutex_acquire(app->io_mutex, FuriWaitForever);
                strlcpy(app->walk.stop_reason, safety_reason, sizeof(app->walk.stop_reason));
                strlcpy(
                    app->active_policy_reason,
                    safety_reason,
                    sizeof(app->active_policy_reason));
                flippergotchi_write_walk_event_locked(app, "safety-stop", safety_reason);
                flippergotchi_write_module_metadata_locked(app, "safety-stop");
                furi_mutex_release(app->io_mutex);
                app->stop_requested = true;
                break;
            }
        }

        if(walk_mode && app->scripted_mark_next < app->scripted_mark_count) {
            uint32_t elapsed_ms =
                (uint32_t)flippergotchi_mission_elapsed_ms(&app->mission, furi_get_tick());
            if(elapsed_ms >= app->scripted_marks_ms[app->scripted_mark_next]) {
                furi_mutex_acquire(app->io_mutex, FuriWaitForever);
                flippergotchi_write_walk_mark_locked(app, "scripted");
                furi_mutex_release(app->io_mutex);
                app->scripted_mark_next++;
            }
        }

        if(walk_mode && flippergotchi_walk_advance_crossover(&app->walk)) {
            /* Each arm starts from the same belief/policy state. Reference scans
               are common to both arms and never update belief (see below). */
            flippergotchi_belief_reset(&app->belief);
            flippergotchi_auto_policy_reset(&app->auto_policy);
            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            flippergotchi_write_walk_event_locked(app, "arm-start", app->walk.arm_order);
            furi_mutex_release(app->io_mutex);
        }
        bool walk_baseline_arm =
            walk_mode && app->walk.arm == FlipperGotchiWalkArmBaseline;

        char deauth_reason[FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE];
        FlipperGotchiAutoPolicyContext policy_context;
        memset(&policy_context, 0, sizeof(policy_context));
        policy_context.capabilities = app->capabilities;
        policy_context.has_channel_candidates =
            flippergotchi_channel_scheduler_current(&app->scheduler) > 0;
        policy_context.has_selected_profile =
            flippergotchi_wifi_profiles_selected(app->wifi_profiles) != NULL;
        policy_context.router_session_ready = app->router_session_ready;
#if FLIPPERGOTCHI_PUBLIC_RELEASE
        UNUSED(deauth_reason);
        /* Public release invariant: passive automation (Auto/Bench/Walk) NEVER transmits. */
        policy_context.active_deauth_ready = false;
        policy_context.passive_only = true;
#else
        policy_context.active_deauth_ready = flippergotchi_module_allowlist_ready(
            app,
            FlipperGotchiActionKindActiveDeauthTrial,
            deauth_reason,
            sizeof(deauth_reason));
        /* Walk Survey is strictly passive: the policy gate rejects every
           router/active action regardless of the readiness flags above. */
        policy_context.passive_only = walk_mode;
#endif

        /* Hand the policy the belief it should be selecting against. */
        uint8_t scheduler_channel = flippergotchi_channel_scheduler_current(&app->scheduler);
        policy_context.belief = &app->belief;
        policy_context.survey_channel = scheduler_channel;
        policy_context.current_channel = app->active_channel;

        FlipperGotchiAutoDecision decision = flippergotchi_auto_policy_select(
            &app->auto_policy, &policy_context, benchmark_mode || walk_baseline_arm);

        /* Walk Survey: inject a strategy-independent standard passive reference
           scan every N cycles. This observation is NOT chosen by the belief
           policy, so RF-context segmentation does not depend on action scores.
           It is tagged in the reason and counted for the analysis pipeline. */
        bool is_reference = false;
        if(walk_mode && decision.valid && app->mission.cycles > 0 &&
           (app->mission.cycles % FLIPPERGOTCHI_WALK_REFERENCE_INTERVAL_CYCLES) == 0) {
            is_reference = true;
            memset(&decision, 0, sizeof(decision));
            decision.action = FlipperGotchiActionKindApScan;
            decision.valid = true;
            decision.survey_channel = flippergotchi_channel_scheduler_current(&app->scheduler);
            decision.dwell_ms = FLIPPERGOTCHI_AP_SCAN_DWELL_MS;
            snprintf(
                decision.reason,
                sizeof(decision.reason),
                "walk-reference: passive standard scan cycle %lu",
                (unsigned long)app->mission.cycles);
        }

        flippergotchi_mission_note_value(
            &app->mission, policy_context.last_best_value_x100);

        /* Apply the jointly-chosen dwell. The action's own default stays in place
           when the selector did not choose one, which is the case for AP Scan, the
           CSI family and every interval-driven branch. */
        if(decision.dwell_ms > 0) {
            app->dwell_override_ms[decision.action] = decision.dwell_ms;
        } else {
            app->dwell_override_ms[decision.action] = 0;
        }
        if(!decision.valid) {
            if(flippergotchi_wait_or_stop(app, 500)) break;
            continue;
        }

        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->running_action = decision.action;
        app->walk_reference_active = walk_mode && is_reference;
        app->action_config.allowlist_ok =
            !flippergotchi_action_requires_allowlist(decision.action) ||
            policy_context.active_deauth_ready;
        strlcpy(app->active_policy_reason, decision.reason, sizeof(app->active_policy_reason));
        app->decision_value_x100 = decision.selected_per_second_x100;
        app->decision_runner_up_x100 = decision.runner_up_per_second_x100;
        app->decision_candidate_count = decision.candidate_count;
        app->decision_channel = decision.survey_channel;
        strlcpy(
            app->decision_runner_up_action,
            decision.runner_up_action,
            sizeof(app->decision_runner_up_action));
        flippergotchi_write_module_metadata_locked(app, "cycle");
        furi_mutex_release(app->io_mutex);

        /* Baseline the cumulative counters *before* running, so the delta taken
           after the action is what this action actually saw. Without this the
           belief rate would mix in everything since boot. */
        app->event_snapshot = app->telemetry_events;
        app->bssid_snapshot = app->unique_bssids;
        /* Phase-1 health baseline: UART traffic this cycle, so a run that got
           no answer at all can be told apart from a clean empty dwell. */
        FlipperGotchiUartStats uart_stats_before;
        flippergotchi_uart_link_get_stats(app->uart, &uart_stats_before);
        app->rx_snapshot = uart_stats_before.rx_bytes;
        app->dropped_snapshot = uart_stats_before.rx_dropped;
        app->rx_consumed_snapshot = uart_stats_before.rx_consumed_bytes;
        app->rx_callbacks_snapshot = uart_stats_before.rx_callbacks;
        app->parser_snapshot = app->parser_errors;
        app->sd_written_snapshot = (uint32_t)flippergotchi_walk_sd_bytes_locked(app);
        uint32_t cycle_start_ms =
            (uint32_t)flippergotchi_mission_elapsed_ms(&app->mission, furi_get_tick());
        /* Remember which channel this decision was scored against. The scheduler
           rotates channels, so attributing the observation to "whatever is active
           now" would file the evidence under the wrong belief cell. */
        app->survey_channel_used = policy_context.survey_channel;
        /* Actions without a standard dwell window must not inherit a previous
           cycle's completed-window snapshot. */
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->has_completed_window = false;
        furi_mutex_release(app->io_mutex);

#if FLIPPERGOTCHI_PUBLIC_RELEASE
        /* Fail-closed dispatch guard: Auto/Bench/Walk must never dispatch a TX or excluded action. */
        if(!flippergotchi_action_is_admitted(decision.action) ||
           flippergotchi_action_descriptor(decision.action)->transport_kind !=
               FlipperGotchiActionTransportPassive) {
            flippergotchi_write_start_debug(app, "auto: blocked non-passive decision in release\n");
            if(flippergotchi_wait_or_stop(app, 500)) break;
            continue;
        }
#endif

#if !FLIPPERGOTCHI_PUBLIC_RELEASE
        if(decision.action == FlipperGotchiActionKindActiveDeauthTrial) {
            flippergotchi_active_trial_worker(app);
        } else if(decision.action == FlipperGotchiActionKindEapolCaptureManual) {
            flippergotchi_eapol_manual_worker(app);
        } else if(decision.action == FlipperGotchiActionKindEapolCaptureDeauthLab) {
            flippergotchi_eapol_deauth_worker(app);
        } else
#endif
        if(decision.action == FlipperGotchiActionKindTargetedBeaconSniffer) {
            flippergotchi_targeted_beacon_sniffer_worker(app);
        } else if(decision.action == FlipperGotchiActionKindActiveScan ||
                  decision.action == FlipperGotchiActionKindDirectedActiveScan) {
            flippergotchi_active_scan_worker(app);
        } else if(decision.action == FlipperGotchiActionKindPassiveCsiSummary ||
                  decision.action == FlipperGotchiActionKindPassiveCsiRaw ||
                  decision.action == FlipperGotchiActionKindRouterLinkCheck ||
                  decision.action == FlipperGotchiActionKindRouterSpeedTest ||
                  decision.action == FlipperGotchiActionKindRouterCsiSummary ||
                  decision.action == FlipperGotchiActionKindRouterCsiRaw) {
            flippergotchi_router_or_csi_worker(app);
        } else {
            flippergotchi_module_command_worker(app);
        }

        FlipperGotchiActionOutcome outcome =
            flippergotchi_action_outcome(app, decision.action);

        /* Phase-1 health classification. A run that received no UART byte while
           not operator-stopped is a timeout (the radio never answered); a run
           that overflowed the RX buffer is an execution error (data was lost).
           Both are real faults, and neither is "empty". */
        if(!app->stop_requested) {
            FlipperGotchiUartStats uart_stats_after;
            flippergotchi_uart_link_get_stats(app->uart, &uart_stats_after);
            uint32_t rx_delta = uart_stats_after.rx_bytes - app->rx_snapshot;
            uint32_t drop_delta = uart_stats_after.rx_dropped - app->dropped_snapshot;
            if(drop_delta > 0U) {
                outcome.execution = FlipperGotchiExecutionError;
            } else if(rx_delta == 0U) {
                outcome.execution = FlipperGotchiExecutionTimeout;
            }
        }
        if(outcome.execution == FlipperGotchiExecutionTimeout ||
           outcome.execution == FlipperGotchiExecutionError) {
            outcome.observation = FlipperGotchiObservationFailed;
        }

        /* Belief: record where we looked and how the run ended. The event count is
           this cycle's telemetry delta, so a busy channel is never reported as
           quiet. */
        uint8_t belief_channel = app->survey_channel_used;
        if(belief_channel < 1 || belief_channel > FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT) {
            belief_channel = app->active_channel;
        }
        if(belief_channel < 1 || belief_channel > FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT) {
            belief_channel = 1;
        }

        /* A reference scan is common to both arms and is not an action the
           policy chose. Feeding it into belief would leak one arm's observations
           into the other, so it is recorded but excluded from learning. */
        if(!is_reference) {
            flippergotchi_belief_observe(
                &app->belief,
                decision.action,
                belief_channel,
                app->telemetry_events - app->event_snapshot,
                app->unique_bssids - app->bssid_snapshot,
                app->dwell_ms,
                outcome.observation);
        }

        FlipperGotchiBeliefDigest digest = flippergotchi_belief_digest(&app->belief);

        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_action_outcome_locked(
            app, decision.action, &outcome, &digest, belief_channel);
        furi_mutex_release(app->io_mutex);

        if(!is_reference) {
            flippergotchi_auto_policy_note_result(
                &app->auto_policy, decision.action, &outcome);
        }

        /* Walk Survey: one per-window trace row, plus periodic common reference
           scans / device health. On-device segmentation is advisory; the offline
           analyser uses the reference fingerprints as the authoritative split. */
        if(walk_mode) {
            furi_mutex_acquire(app->io_mutex, FuriWaitForever);
            flippergotchi_write_walk_window_locked(
                app,
                decision.action,
                &outcome,
                decision.reason,
                is_reference,
                (uint32_t)flippergotchi_mission_elapsed_ms(&app->mission, furi_get_tick()) -
                    cycle_start_ms);

            /* Fingerprints must describe the completed observation window, not
               the reset `app->window`. Only reference scans contribute: the
               offline analyser uses the same strategy-independent rows, so an
               action's dwell cannot masquerade as an environment change. */
            const FlipperGotchiWindowStats* fp_window =
                app->has_completed_window ? &app->completed_window : NULL;
            if(is_reference) {
                if(fp_window) {
                    for(size_t i = 0; i < fp_window->bssid_hash_count; i++) {
                        flippergotchi_walk_fp_add(&app->walk, fp_window->bssid_hashes[i]);
                    }
                }
                app->walk.references++;
                flippergotchi_walk_fp_rotate(&app->walk);
                if(app->walk.segment_evidence) {
                    app->walk.segments++;
                }
            }
            if(is_reference ||
               (app->mission.cycles % FLIPPERGOTCHI_WALK_HEALTH_INTERVAL_CYCLES) == 0) {
                flippergotchi_write_walk_event_locked(
                    app,
                    is_reference ? "reference" : "health",
                    decision.reason);
            }
            furi_mutex_release(app->io_mutex);
        }

        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->running_action = selected_action;
        app->walk_reference_active = false;
        furi_mutex_release(app->io_mutex);
    }

    return 0;
}

static bool flippergotchi_module_allowlist_ready(
    const FlipperGotchiApp* app,
    FlipperGotchiActionKind module,
    char* reason,
    size_t reason_size) {
    if(!flippergotchi_action_requires_allowlist(module)) {
        if(reason_size) snprintf(reason, reason_size, "ready");
        return true;
    }

    if(module == FlipperGotchiActionKindActiveDeauthTrial) {
        FlipperGotchiActiveTrialPlan plan;
        return flippergotchi_active_trials_build_plan(
            &app->active_targets_config, &plan, reason, reason_size);
    }

    if(module == FlipperGotchiActionKindEapolCaptureDeauthLab) {
        return flippergotchi_eapol_deauth_target_configured(
            &app->active_targets_config, reason, reason_size);
    }

    if(module == FlipperGotchiActionKindDirectedActiveScan) {
        return flippergotchi_targeted_beacon_sniffer_target_configured(
            &app->active_targets_config, true, reason, reason_size);
    }

    return flippergotchi_active_trials_target_configured(
        &app->active_targets_config, reason, reason_size);
}

static void flippergotchi_start_run(FlipperGotchiApp* app, FlipperGotchiActionKind action) {
    /* Fail-closed profile admission check at the single run-start boundary. */
    if(!flippergotchi_action_is_admitted(action)) {
        flippergotchi_write_start_debug(app, "error: action excluded in %s profile\n",
                                        flippergotchi_build_profile_name());
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Excluded in release");
        return;
    }

    /* Baseline the cumulative counters before anything runs, so a later delta is
       what *this* action actually saw. Doing it here (rather than only in the auto
       loop) is what makes single-shot runs produce honest counts too. */
    app->event_snapshot = app->telemetry_events;
    app->bssid_snapshot = app->unique_bssids;

    if(!app->uart) {
        flippergotchi_write_start_debug(app, "error: uart unavailable\n");
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "UART unavailable");
        return;
    }

    bool profiles_loaded = false;
    if(app->wifi_profiles) {
        profiles_loaded = flippergotchi_wifi_profiles_load(app->wifi_profiles);
    }
    flippergotchi_active_targets_config_refresh(app);
    flippergotchi_router_speed_test_config_load(app->storage, &app->speed_test_config);
    flippergotchi_lab_config_load(app->storage, &app->lab_config);
    flippergotchi_write_start_debug(
        app,
        "action=%s profiles_loaded=%d selected_profile=%ld profile_count=%lu\n",
        flippergotchi_action_short_name(action),
        profiles_loaded ? 1 : 0,
        app->wifi_profiles ?
            (long)flippergotchi_wifi_profiles_selected_index(app->wifi_profiles) :
            -1L,
        app->wifi_profiles ? (unsigned long)flippergotchi_wifi_profiles_count(app->wifi_profiles) : 0UL);

    const FlipperGotchiActionDescriptor* descriptor = flippergotchi_action_descriptor(action);
    if(!descriptor->runnable) {
        flippergotchi_write_start_debug(app, "error: action not configured\n");
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Action not configured");
        return;
    }

    if(descriptor->requires_profile &&
       !flippergotchi_wifi_profiles_selected(app->wifi_profiles)) {
        flippergotchi_write_start_debug(app, "error: select wifi profile\n");
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Select WiFi profile");
        return;
    }

    bool allowlist_ok = true;
    if(flippergotchi_action_requires_allowlist(action)) {
        char reason[FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE];
        allowlist_ok = flippergotchi_module_allowlist_ready(app, action, reason, sizeof(reason));
        if(!allowlist_ok) {
            flippergotchi_write_start_debug(app, "error: allowlist %s\n", reason);
            flippergotchi_model_set_status(app, FlipperGotchiRunStateError, reason);
            return;
        }
    }

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    if(app->running) {
        furi_mutex_release(app->io_mutex);
        return;
    }

    app->stop_requested = false;
    app->telemetry_events = 0;
    app->parser_errors = 0;
    app->rx_snapshot = 0;
    app->dropped_snapshot = 0;
    app->rx_consumed_snapshot = 0;
    app->rx_callbacks_snapshot = 0;
    app->parser_snapshot = 0;
    app->sd_written_snapshot = 0;
    flippergotchi_uart_link_reset_stats(app->uart);
    app->unique_bssids = 0;
    app->windows = 0;
    app->last_score_x100 = 0;
    app->cycle_count = 0;
    app->line_len = 0;
    app->running_action = action;
    flippergotchi_action_config_init(&app->action_config, action);
    app->action_config.allowlist_ok = allowlist_ok;
    flippergotchi_auto_policy_reset(&app->auto_policy);
    flippergotchi_belief_reset(&app->belief);
    flippergotchi_mission_reset(
        &app->mission, flippergotchi_outer_mode_mission_kind(app->selected_outer_mode));
    app->mission.budget_ms = FLIPPERGOTCHI_AUTO_MISSION_BUDGET_MS;
    app->mission.max_cycles = FLIPPERGOTCHI_AUTO_MISSION_MAX_CYCLES;
    app->mission.marginal_floor_x100 = FLIPPERGOTCHI_AUTO_MARGINAL_FLOOR_X100;
    app->mission.low_value_streak_limit = FLIPPERGOTCHI_AUTO_LOW_VALUE_STREAK_LIMIT;
    bool walk_active = action == FlipperGotchiActionKindWalkSurvey;
    flippergotchi_walk_session_reset(
        &app->walk,
        walk_active && FLIPPERGOTCHI_WALK_CROSSOVER_ENABLED,
        FLIPPERGOTCHI_WALK_DURATION_LIMIT_MS,
        (uint16_t)(furi_get_tick() & 0xFFFFU),
        FLIPPERGOTCHI_BUILD_ID,
        FLIPPERGOTCHI_WALK_CONFIG_HASH);
    app->walk.active = walk_active;
    app->scripted_mark_next = 0;
    if(app->walk.active) {
        /* Walk Survey is operator-stopped only: no 10-minute / 60-cycle cap and
           no marginal-value stop (Issue #1), so a walk is never cut short. */
        app->mission.budget_ms = 0;
        app->mission.max_cycles = 0;
        app->mission.marginal_floor_x100 = 0;
        app->mission.low_value_streak_limit = 0;
    }
    flippergotchi_capability_state_reset(&app->capabilities);
    memset(&app->sdr_capabilities, 0, sizeof(app->sdr_capabilities));
    flippergotchi_lab_state_reset(&app->lab_state);
    flippergotchi_router_link_state_reset_locked(app);
    app->router_legacy_fallback_active = false;
    flippergotchi_raw_frame_state_reset_locked(app);
    flippergotchi_storage_log_close(app->raw_frame_log);
    app->seen_bssid_hash_count = 0;
    flippergotchi_window_reset_locked(app);
    app->active_channel =
        flippergotchi_action_preview_channel(app, action);
    app->dwell_ms = flippergotchi_action_effective_duration_ms(app, action);
    snprintf(app->active_mode, sizeof(app->active_mode), "starting");
        strlcpy(app->active_strategy, flippergotchi_action_strategy(action), sizeof(app->active_strategy));
    app->active_policy_reason[0] = '\0';
    app->decision_value_x100 = 0;
    app->decision_runner_up_x100 = 0;
    app->decision_candidate_count = 0;
    app->decision_channel = 0;
    app->decision_runner_up_action[0] = '\0';
    flippergotchi_session_id_new(app);

    bool ready = flippergotchi_storage_log_ensure_dirs(app->raw_log) &&
                 flippergotchi_open_session_logs_locked(app);

    if(ready) {
        flippergotchi_write_module_metadata_locked(app, "start");
        if(app->startup_recovery_sent) {
            flippergotchi_write_radio_state_locked(
                app,
                "startup-recovery",
                "previous-session-unknown",
                true,
                false,
                FLIPPERGOTCHI_STOP_COMMAND);
            app->startup_recovery_sent = false;
        }
        if(app->walk.active) {
            flippergotchi_write_walk_event_locked(app, "header", "walk session header");
            flippergotchi_write_walk_event_locked(app, "start", "walk survey started");
        }
        app->running = true;
        app->run_start_tick = furi_get_tick();
    }
    furi_mutex_release(app->io_mutex);

    if(!ready) {
        flippergotchi_write_start_debug(app, "error: cannot open sd logs\n");
        flippergotchi_storage_log_close(app->raw_log);
        flippergotchi_storage_log_close(app->raw_frame_log);
        flippergotchi_storage_log_close(app->telemetry_log);
        flippergotchi_storage_log_close(app->windows_log);
        flippergotchi_storage_log_close(app->action_log);
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateError, "Cannot open SD logs");
        return;
    }

    flippergotchi_model_reset_counts(app);
    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        flippergotchi_action_name(action));

    app->automation_thread =
        furi_thread_alloc_ex("FgAuto", 8192, flippergotchi_automation_worker, app);
    if(!app->automation_thread) {
        flippergotchi_write_start_debug(app, "error: worker alloc failed\n");
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->running = false;
        flippergotchi_storage_log_close(app->raw_log);
        flippergotchi_storage_log_close(app->raw_frame_log);
        flippergotchi_storage_log_close(app->telemetry_log);
        flippergotchi_storage_log_close(app->windows_log);
        flippergotchi_storage_log_close(app->action_log);
        furi_mutex_release(app->io_mutex);
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateError, "Worker alloc failed");
        return;
    }

    flippergotchi_write_start_debug(app, "ok: started %s\n", flippergotchi_action_short_name(action));
    furi_thread_start(app->automation_thread);
}

static void flippergotchi_start_selected_module(FlipperGotchiApp* app) {
    flippergotchi_start_run(app, app->selected_action);
}

static void flippergotchi_stop_run(FlipperGotchiApp* app) {
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    bool was_running = app->running;
    app->stop_requested = true;
    furi_mutex_release(app->io_mutex);

    if(!was_running) return;

    flippergotchi_model_set_status(
        app, FlipperGotchiRunStateStopping, "Stopping run");
    /* Router-transport actions own their own teardown (`wifi -disconnect`) in
       the worker. Sending `stopscan` at a live Wi-Fi session and then issuing
       the disconnect races two teardown paths on the ESP32 and can brown it
       out, so only send the scan-stop for non-router actions. */
    bool router_teardown_by_worker =
        flippergotchi_action_descriptor(app->running_action)->transport_kind ==
        FlipperGotchiActionTransportRouter;
    bool lab_tx_teardown_by_worker =
        flippergotchi_action_uses_lab_view(app->running_action) &&
        app->running_action != FlipperGotchiActionKindLabTxArm;
    bool skip_stop_for_dl = app->keep_otg_on_exit || app->skip_stopscan_on_exit;
    bool stop_command_sent =
        !router_teardown_by_worker && !lab_tx_teardown_by_worker && !skip_stop_for_dl;
    const char* disconnect_command =
        router_teardown_by_worker && !app->router_legacy_fallback_active ?
            flippergotchi_router_session_disconnect_command(&app->capabilities) :
            (lab_tx_teardown_by_worker ? "STOP" : FLIPPERGOTCHI_STOP_COMMAND);
    if(stop_command_sent) {
        flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);
    } else if(lab_tx_teardown_by_worker) {
        flippergotchi_tx_line(app, "STOP");
    }
    if(app->running_action == FlipperGotchiActionKindLabTxArm) {
        /* Keep bounded arm lease only for closing the LabArm view itself;
           subsequent runs restore normal stop behavior. */
        app->skip_stopscan_on_exit = false;
    }
    flippergotchi_write_radio_state_locked(
        app,
        "stop-command",
        app->stop_requested ? "operator-stop" : "completed",
        stop_command_sent,
        router_teardown_by_worker,
        disconnect_command);

    if(app->automation_thread) {
        furi_thread_join(app->automation_thread);
        furi_thread_free(app->automation_thread);
        app->automation_thread = NULL;
    }

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->running = false;
    flippergotchi_write_radio_state_locked(
        app,
        "worker-idle",
        "worker-joined",
        stop_command_sent,
        router_teardown_by_worker,
        disconnect_command);
    app->running_action = app->selected_action;
    flippergotchi_window_finish_locked(app, "stop");
    flippergotchi_write_module_metadata_locked(app, "stop");
    if(app->walk.active) {
        if(strncmp(app->walk.stop_reason, "running", 7) == 0) {
            strlcpy(
                app->walk.stop_reason,
                app->stop_requested ? "operator-stop" : "completed",
                sizeof(app->walk.stop_reason));
        }
        char footer_detail[96];
        snprintf(
            footer_detail,
            sizeof(footer_detail),
            "cycles=%lu refs=%lu segments=%lu marks=%lu arms=%lu",
            (unsigned long)app->mission.cycles,
            (unsigned long)app->walk.references,
            (unsigned long)app->walk.segments,
            (unsigned long)app->walk.marks,
            (unsigned long)app->walk.arm_index);
        flippergotchi_write_walk_event_locked(app, "stop", app->walk.stop_reason);
        flippergotchi_write_walk_event_locked(app, "footer", footer_detail);
        app->walk.active = false;
    }

    /* Single-shot runs never entered the automation loop, so they never got an
       outcome record. `cycles_started == 0` is the discriminator: the auto loop
       increments it on its first decision, and it records one outcome per cycle
       already, so writing here too would double-count the final action. */
    if(app->auto_policy.cycles_started == 0) {
        FlipperGotchiActionOutcome outcome;
        outcome.execution = app->stop_requested ? FlipperGotchiExecutionStopped :
                                                 FlipperGotchiExecutionCompleted;
        outcome.observation = flippergotchi_action_outcome(app, app->running_action)
                                  .observation;

        uint8_t belief_channel = app->survey_channel_used;
        if(belief_channel < 1 || belief_channel > FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT) {
            belief_channel = app->active_channel;
        }
        if(belief_channel < 1 || belief_channel > FLIPPERGOTCHI_BELIEF_CHANNEL_COUNT) {
            belief_channel = 1;
        }

        flippergotchi_belief_observe(
            &app->belief,
            app->running_action,
            belief_channel,
            app->telemetry_events - app->event_snapshot,
            app->unique_bssids - app->bssid_snapshot,
            app->dwell_ms,
            outcome.observation);

        FlipperGotchiBeliefDigest digest = flippergotchi_belief_digest(&app->belief);
        flippergotchi_write_action_outcome_locked(
            app, app->running_action, &outcome, &digest, belief_channel);
        flippergotchi_auto_policy_note_result(
            &app->auto_policy, app->running_action, &outcome);
    }

    flippergotchi_storage_log_close(app->raw_log);
    flippergotchi_storage_log_close(app->raw_frame_log);
    flippergotchi_storage_log_close(app->telemetry_log);
    flippergotchi_storage_log_close(app->windows_log);
    flippergotchi_storage_log_close(app->action_log);
    furi_mutex_release(app->io_mutex);

    flippergotchi_model_set_status(
        app, FlipperGotchiRunStateIdle, "Stopped, logs closed");
}

static uint32_t flippergotchi_profiles_previous_callback(void* context) {
    UNUSED(context);
    return FlipperGotchiViewIdMain;
}

static uint32_t flippergotchi_help_previous_callback(void* context) {
    UNUSED(context);
    return FlipperGotchiViewIdMain;
}

static uint32_t flippergotchi_text_input_previous_callback(void* context) {
    UNUSED(context);
    FlipperGotchiApp* app = flippergotchi_callback_app;
    if(!app) return FlipperGotchiViewIdMain;

    if(app->profile_edit_stage == FlipperGotchiProfileEditAddSsid ||
       app->profile_edit_stage == FlipperGotchiProfileEditAddPassword ||
       app->profile_edit_stage == FlipperGotchiProfileEditEditSsid ||
       app->profile_edit_stage == FlipperGotchiProfileEditEditPassword) {
        return FlipperGotchiViewIdProfiles;
    }

    app->profile_edit_stage = FlipperGotchiProfileEditNone;
    app->params_visible = true;
    flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, "Param edit canceled");
    return FlipperGotchiViewIdMain;
}

static bool flippergotchi_profile_text_validator(
    const char* text,
    FuriString* error,
    void* context) {
    FlipperGotchiApp* app = context;
    if(!text) return false;

    if(app->profile_edit_stage == FlipperGotchiProfileEditLabField) {
        if(app->lab_edit_kind == FlipperGotchiUiParamLabStaPeerIp) {
            if(text[0] == '\0') return true; /* Optional: empty disables echo exchange. */
            if(!flippergotchi_lab_ipv4_valid(text)) {
                furi_string_set(error, "IPv4 e.g. 192.168.4.1");
                return false;
            }
            return true;
        }
        if(app->lab_edit_kind == FlipperGotchiUiParamLabEchoPort) {
            char* end = NULL;
            unsigned long v = strtoul(text, &end, 10);
            if(!end || *end != '\0' || v < 1024UL || v > 65535UL) {
                furi_string_set(error, "Port 1024-65535");
                return false;
            }
            return true;
        }
        if(app->lab_edit_kind == FlipperGotchiUiParamLabBlePeerMac) {
            if(!flippergotchi_lab_mac_valid(text, false)) {
                furi_string_set(error, "MAC aa:bb:cc:dd:ee:ff");
                return false;
            }
            return true;
        }
        if(app->lab_edit_kind == FlipperGotchiUiParamLabEspNowPeerMac) {
            if(!flippergotchi_lab_mac_valid(text, true)) {
                furi_string_set(error, "Unicast MAC required");
                return false;
            }
            return true;
        }
        if(app->lab_edit_kind == FlipperGotchiUiParamLabBlePasskey) {
            if(text[0] == '\0') return true; /* Empty = random ephemeral PIN. */
            if(!flippergotchi_lab_passkey_valid(text)) {
                furi_string_set(error, "6 digits (000000-999999)");
                return false;
            }
            return true;
        }
        if(app->lab_edit_kind == FlipperGotchiUiParamLabEspNowKey) {
            if(!flippergotchi_lab_token_safe(text, 8U, 32U)) {
                furi_string_set(error, "8-32 chars, no spaces");
                return false;
            }
            return true;
        }
        return true;
    }

    if(app->profile_edit_stage == FlipperGotchiProfileEditRouterSpeedTargetIp) {
        if(text[0] == '\0') {
            furi_string_set(error, "IP required");
            return false;
        }
        for(size_t i = 0; text[i] != '\0'; i++) {
            char c = text[i];
            bool ok = (c >= '0' && c <= '9') || c == '.';
            if(!ok) {
                furi_string_set(error, "Digits and dots only");
                return false;
            }
        }
        return true;
    }

    if(app->profile_edit_stage == FlipperGotchiProfileEditRouterSpeedUdpPort ||
       app->profile_edit_stage == FlipperGotchiProfileEditRouterSpeedTcpPort) {
        if(text[0] == '\0') {
            furi_string_set(error, "Port required");
            return false;
        }
        char* end = NULL;
        unsigned long value = strtoul(text, &end, 10);
        if(!end || *end != '\0' || value == 0UL || value > 65535UL) {
            furi_string_set(error, "Port 1-65535");
            return false;
        }
        return true;
    }

    if(app->profile_edit_stage == FlipperGotchiProfileEditActiveTargetField) {
        if(app->active_target_edit_kind == FlipperGotchiUiParamPrimarySsid ||
           app->active_target_edit_kind == FlipperGotchiUiParamSecondarySsid) {
            if(text[0] == '\0') {
                furi_string_set(error, "SSID required");
                return false;
            }
        } else if(
            app->active_target_edit_kind == FlipperGotchiUiParamPrimaryBssid ||
            app->active_target_edit_kind == FlipperGotchiUiParamSecondaryBssid ||
            app->active_target_edit_kind == FlipperGotchiUiParamSecondaryClientMac) {
            if(strlen(text) != 17U) {
                furi_string_set(error, "MAC aa:bb:cc:dd:ee:ff");
                return false;
            }
            for(size_t i = 0; i < 17U; i++) {
                bool colon_pos = (i == 2U || i == 5U || i == 8U || i == 11U || i == 14U);
                char c = text[i];
                bool hex_pos = ((c >= '0' && c <= '9') || (c >= 'A' && c <= 'F') ||
                                (c >= 'a' && c <= 'f'));
                if((colon_pos && c != ':') || (!colon_pos && !hex_pos)) {
                    furi_string_set(error, "MAC aa:bb:cc:dd:ee:ff");
                    return false;
                }
            }
        }
        if(flippergotchi_contains_quote(text)) {
            furi_string_set(error, "Quotes not supported");
            return false;
        }
        return true;
    }

    if((app->profile_edit_stage == FlipperGotchiProfileEditAddSsid ||
        app->profile_edit_stage == FlipperGotchiProfileEditEditSsid) &&
       text[0] == '\0') {
        furi_string_set(error, "SSID required");
        return false;
    }

    if(flippergotchi_contains_quote(text)) {
        furi_string_set(error, "Quotes not supported");
        return false;
    }

    return true;
}

static void flippergotchi_profiles_refresh(FlipperGotchiApp* app) {
    submenu_reset(app->profiles_submenu);
    submenu_set_header(app->profiles_submenu, "WiFi Profiles");

    int32_t selected_index = flippergotchi_wifi_profiles_selected_index(app->wifi_profiles);
    uint32_t selected_item = FLIPPERGOTCHI_PROFILE_MENU_ADD;

    for(size_t i = 0; i < flippergotchi_wifi_profiles_count(app->wifi_profiles); i++) {
        const FlipperGotchiWiFiProfile* profile =
            flippergotchi_wifi_profiles_get(app->wifi_profiles, i);
        if(!profile) continue;

        char label[FLIPPERGOTCHI_PROFILE_PREVIEW_SIZE];
        size_t ssid_chars = sizeof(label) > 3 ? sizeof(label) - 3 : 0;
        snprintf(
            label,
            sizeof(label),
            "%c %.*s",
            selected_index == (int32_t)i ? '*' : ' ',
            (int)ssid_chars,
            profile->ssid);
        submenu_add_item(
            app->profiles_submenu,
            label,
            FLIPPERGOTCHI_PROFILE_MENU_SELECT_BASE + (uint32_t)i,
            flippergotchi_profiles_menu_callback,
            app);
        if(selected_index == (int32_t)i) {
            selected_item = FLIPPERGOTCHI_PROFILE_MENU_SELECT_BASE + (uint32_t)i;
        }
    }

    submenu_add_item(
        app->profiles_submenu,
        "Add profile",
        FLIPPERGOTCHI_PROFILE_MENU_ADD,
        flippergotchi_profiles_menu_callback,
        app);
    submenu_add_item(
        app->profiles_submenu,
        "Edit selected",
        FLIPPERGOTCHI_PROFILE_MENU_EDIT,
        flippergotchi_profiles_menu_callback,
        app);
    submenu_add_item(
        app->profiles_submenu,
        "Delete selected",
        FLIPPERGOTCHI_PROFILE_MENU_DELETE,
        flippergotchi_profiles_menu_callback,
        app);
    submenu_set_selected_item(app->profiles_submenu, selected_item);
}

static void flippergotchi_profile_password_ready(void* context) {
    FlipperGotchiApp* app = context;
    bool ok = false;

    if(app->profile_edit_stage == FlipperGotchiProfileEditAddPassword) {
        ok = flippergotchi_wifi_profiles_add(
            app->wifi_profiles, app->profile_ssid_buf, app->profile_password_buf, true);
    } else if(app->profile_edit_stage == FlipperGotchiProfileEditEditPassword) {
        ok = flippergotchi_wifi_profiles_update(
            app->wifi_profiles,
            app->profile_edit_index,
            app->profile_ssid_buf,
            app->profile_password_buf);
    }

    app->profile_edit_stage = FlipperGotchiProfileEditNone;
    flippergotchi_profiles_refresh(app);
    flippergotchi_model_set_status(
        app, FlipperGotchiRunStateIdle, ok ? "Profile saved" : "Profile save failed");
    view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdProfiles);
}

static void flippergotchi_profile_ssid_ready(void* context) {
    FlipperGotchiApp* app = context;

    if(app->profile_edit_stage == FlipperGotchiProfileEditAddSsid) {
        app->profile_edit_stage = FlipperGotchiProfileEditAddPassword;
    } else if(app->profile_edit_stage == FlipperGotchiProfileEditEditSsid) {
        app->profile_edit_stage = FlipperGotchiProfileEditEditPassword;
    }

    text_input_reset(app->text_input);
    text_input_set_header_text(app->text_input, "WiFi Password");
    text_input_set_minimum_length(app->text_input, 0);
    text_input_set_validator(app->text_input, flippergotchi_profile_text_validator, app);
    text_input_set_result_callback(
        app->text_input,
        flippergotchi_profile_password_ready,
        app,
        app->profile_password_buf,
        sizeof(app->profile_password_buf),
        false);
    view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdTextInput);
}

static void flippergotchi_profiles_menu_callback(void* context, uint32_t index) {
    FlipperGotchiApp* app = context;

    if(index >= FLIPPERGOTCHI_PROFILE_MENU_SELECT_BASE &&
       index < FLIPPERGOTCHI_PROFILE_MENU_SELECT_BASE + FLIPPERGOTCHI_WIFI_PROFILE_MAX) {
        size_t profile_index = index - FLIPPERGOTCHI_PROFILE_MENU_SELECT_BASE;
        if(flippergotchi_wifi_profiles_select(app->wifi_profiles, profile_index)) {
            flippergotchi_profiles_refresh(app);
            flippergotchi_model_set_status(app, FlipperGotchiRunStateIdle, "Profile selected");
        }
        return;
    }

    if(index == FLIPPERGOTCHI_PROFILE_MENU_ADD) {
        memset(app->profile_ssid_buf, 0, sizeof(app->profile_ssid_buf));
        memset(app->profile_password_buf, 0, sizeof(app->profile_password_buf));
        app->profile_edit_stage = FlipperGotchiProfileEditAddSsid;
        text_input_reset(app->text_input);
        text_input_set_header_text(app->text_input, "WiFi SSID");
        text_input_set_minimum_length(app->text_input, 1);
        text_input_set_validator(app->text_input, flippergotchi_profile_text_validator, app);
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_profile_ssid_ready,
            app,
            app->profile_ssid_buf,
            sizeof(app->profile_ssid_buf),
            true);
        view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdTextInput);
        return;
    }

    int32_t selected_index = flippergotchi_wifi_profiles_selected_index(app->wifi_profiles);
    const FlipperGotchiWiFiProfile* selected_profile =
        flippergotchi_wifi_profiles_selected(app->wifi_profiles);
    if(!selected_profile || selected_index < 0) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "No profile selected");
        view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdMain);
        return;
    }

    if(index == FLIPPERGOTCHI_PROFILE_MENU_EDIT) {
        app->profile_edit_index = (size_t)selected_index;
        strlcpy(app->profile_ssid_buf, selected_profile->ssid, sizeof(app->profile_ssid_buf));
        strlcpy(app->profile_password_buf, selected_profile->password, sizeof(app->profile_password_buf));
        app->profile_edit_stage = FlipperGotchiProfileEditEditSsid;
        text_input_reset(app->text_input);
        text_input_set_header_text(app->text_input, "WiFi SSID");
        text_input_set_minimum_length(app->text_input, 1);
        text_input_set_validator(app->text_input, flippergotchi_profile_text_validator, app);
        text_input_set_result_callback(
            app->text_input,
            flippergotchi_profile_ssid_ready,
            app,
            app->profile_ssid_buf,
            sizeof(app->profile_ssid_buf),
            false);
        view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdTextInput);
        return;
    }

    if(index == FLIPPERGOTCHI_PROFILE_MENU_DELETE) {
        if(flippergotchi_wifi_profiles_remove(app->wifi_profiles, (size_t)selected_index)) {
            flippergotchi_profiles_refresh(app);
            flippergotchi_model_set_status(app, FlipperGotchiRunStateIdle, "Profile deleted");
        } else {
            flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Delete failed");
        }
    }
}

static void flippergotchi_draw_outer_menu(Canvas* canvas, FlipperGotchiViewModel* model) {
    char line[48];
    size_t visible = 5;
    size_t selected = flippergotchi_outer_mode_normalize(model->selected_outer_mode);
    size_t start = 0;

    if(FlipperGotchiOuterModeCount > visible) {
        if(selected > 1U) {
            start = selected - 1U;
        }
        if(start + visible > FlipperGotchiOuterModeCount) {
            start = FlipperGotchiOuterModeCount - visible;
        }
    } else {
        visible = FlipperGotchiOuterModeCount;
    }

    canvas_clear(canvas);
    canvas_set_color(canvas, ColorBlack);
    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str(canvas, 2, 10, "FlipperGotchi v" FLIPPERGOTCHI_APP_VERSION);

    canvas_set_font(canvas, FontSecondary);
    canvas_draw_str(canvas, 2, 21, model->status);

    for(size_t row = 0; row < visible; row++) {
        FlipperGotchiOuterMode mode = (FlipperGotchiOuterMode)(start + row);
        snprintf(
            line,
            sizeof(line),
            "%c %s",
            mode == model->selected_outer_mode ? '>' : ' ',
            flippergotchi_outer_mode_name(mode));
        canvas_draw_str(canvas, 4, (int32_t)(29 + row * 8U), line);
    }

    elements_button_center(canvas, "Open");
}

static void flippergotchi_draw_callback(Canvas* canvas, void* context) {
    FlipperGotchiViewModel* model = context;
    FlipperGotchiActionKind action =
        (model->state == FlipperGotchiRunStateRunning || model->state == FlipperGotchiRunStateStopping) ?
            model->running_action :
            model->selected_action;
    const FlipperGotchiActionDescriptor* descriptor = flippergotchi_action_descriptor(action);
    const char* risk = "low";
    if(descriptor->risk_level == FlipperGotchiActionRiskMedium) {
        risk = "med";
    } else if(descriptor->risk_level == FlipperGotchiActionRiskHigh) {
        risk = "high";
    }

    if(model->outer_menu_visible &&
       model->state != FlipperGotchiRunStateRunning &&
       model->state != FlipperGotchiRunStateStopping) {
        flippergotchi_draw_outer_menu(canvas, model);
        return;
    }

    canvas_clear(canvas);
    canvas_set_color(canvas, ColorBlack);

    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str(canvas, 2, 10, "FlipperGotchi v" FLIPPERGOTCHI_APP_VERSION);

    canvas_set_font(canvas, FontSecondary);
    canvas_draw_str(canvas, 2, 21, model->status);

    char line[96];
    snprintf(
        line,
        sizeof(line),
        "%s %s %s/%s ch:%u",
        flippergotchi_outer_mode_tag(model->selected_outer_mode),
        model->module,
        flippergotchi_transport_tag(descriptor->transport_kind),
        risk,
        model->active_channel);
    canvas_draw_str(canvas, 2, 32, line);

    if(model->params_visible && model->state == FlipperGotchiRunStateIdle) {
        for(size_t row = 0; row < FLIPPERGOTCHI_PARAM_LINE_COUNT; row++) {
            if(model->param_lines[row][0] == '\0') continue;
            canvas_draw_str(canvas, 2, (int32_t)(43 + row * 8U), model->param_lines[row]);
        }
    } else if(
        model->state == FlipperGotchiRunStateRunning ||
       model->state == FlipperGotchiRunStateStopping ||
       (model->state == FlipperGotchiRunStateError && model->lab_view_active)) {
        if(model->lab_view_active) {
            if(model->lab_line1[0] != '\0') canvas_draw_str(canvas, 2, 43, model->lab_line1);
            if(model->lab_line2[0] != '\0') canvas_draw_str(canvas, 2, 54, model->lab_line2);
            if(model->lab_line3[0] != '\0') canvas_draw_str(canvas, 2, 64, model->lab_line3);
        } else if(descriptor->transport_kind == FlipperGotchiActionTransportRouter) {
            if(model->throughput_valid) {
                snprintf(
                    line,
                    sizeof(line),
                    "LR:%d P:%u/%u T:%lu.%02lu",
                    model->link_rssi_valid ? model->link_rssi : 0,
                    model->ping_valid ? model->ping_rtt_ms : 0,
                    model->ping_valid ? model->ping_loss_pct : 0,
                    (unsigned long)(model->throughput_mbps_x100 / 100U),
                    (unsigned long)(model->throughput_mbps_x100 % 100U));
            } else {
                snprintf(
                    line,
                    sizeof(line),
                    "LR:%d Ping:%u/%u Thr:--",
                    model->link_rssi_valid ? model->link_rssi : 0,
                    model->ping_valid ? model->ping_rtt_ms : 0,
                    model->ping_valid ? model->ping_loss_pct : 0);
            }
            canvas_draw_str(canvas, 2, 43, line);
        } else if(
            descriptor->output_kind == FlipperGotchiActionOutputCsiSummary ||
            descriptor->output_kind == FlipperGotchiActionOutputCsiRaw) {
            snprintf(
                line,
                sizeof(line),
                "CSI:%s/%s LR:%d",
                flippergotchi_transport_tag(descriptor->transport_kind),
                descriptor->output_kind == FlipperGotchiActionOutputCsiRaw ? "raw" : "sum",
                model->link_rssi_valid ? model->link_rssi : 0);
            canvas_draw_str(canvas, 2, 43, line);
        } else {
            if(model->window_rssi_valid) {
                snprintf(
                    line,
                    sizeof(line),
                    "M:%u D:%u E:%u R:%d..%d",
                    model->mgmt_frames,
                    model->data_frames,
                    model->eapol_frames,
                    model->window_rssi_min,
                    model->window_rssi_max);
            } else {
                snprintf(
                    line,
                    sizeof(line),
                    "M:%u D:%u E:%u TX:%u",
                    model->mgmt_frames,
                    model->data_frames,
                    model->eapol_frames,
                    model->unique_transmitters);
            }
            canvas_draw_str(canvas, 2, 43, line);
        }
    } else {
        snprintf(
            line,
            sizeof(line),
            "prof:%s rout:%s allow:%s tx:%s",
            flippergotchi_yes_no(descriptor->requires_profile),
            flippergotchi_yes_no(descriptor->requires_router_session),
            flippergotchi_yes_no(descriptor->requires_allowlist),
            flippergotchi_yes_no(
                flippergotchi_action_transport_transmits_rf(descriptor->transport_kind)));
        canvas_draw_str(canvas, 2, 43, line);
    }
    if(!model->lab_view_active &&
       (model->state == FlipperGotchiRunStateRunning ||
        model->state == FlipperGotchiRunStateStopping)) {
        snprintf(
            line,
            sizeof(line),
            "%s  RX:%lu AP:%lu",
            model->profile,
            (unsigned long)model->rx_bytes,
            (unsigned long)model->telemetry_events);
        canvas_draw_str(canvas, 2, 54, line);

        snprintf(
            line,
            sizeof(line),
            "Cycle:%lu Win:%lu Score:%lu.%02lu",
            (unsigned long)model->cycle_count,
            (unsigned long)model->windows,
            (unsigned long)(model->last_score_x100 / 100U),
            (unsigned long)(model->last_score_x100 % 100U));
        canvas_draw_str(canvas, 2, 64, line);
    } else if(
        !model->params_visible &&
        (descriptor->requires_profile || descriptor->transport_kind == FlipperGotchiActionTransportRouter ||
         action == FlipperGotchiActionKindWiFiProfiles)) {
        strlcpy(line, model->profile, sizeof(line));
        canvas_draw_str(canvas, 2, 54, line);
    }

    if(model->state == FlipperGotchiRunStateRunning ||
       model->state == FlipperGotchiRunStateStopping) {
        elements_button_center(canvas, "Stop");
    } else if(model->params_visible) {
        FlipperGotchiUiParamKind selected_kind = flippergotchi_action_parameter_kind(
            NULL, model->selected_action, model->selected_param_index);
        elements_button_left(canvas, "-");
        elements_button_center(canvas, flippergotchi_parameter_kind_is_text(selected_kind) ? "Edit" :
                                                                                         "Start");
        elements_button_right(canvas, "+");
    } else {
        elements_button_left(canvas, "Prev");
        elements_button_center(canvas, "Start");
        elements_button_right(canvas, "Next");
    }
}

static void flippergotchi_parameter_selection_clamp(FlipperGotchiApp* app) {
    if(!app) return;
    app->selected_param_index = (uint8_t)flippergotchi_action_parameter_index_clamp(
        app, app->selected_action, app->selected_param_index);
}

static bool flippergotchi_adjust_selected_parameter(FlipperGotchiApp* app, int8_t delta) {
    if(!app || delta == 0) return false;

    size_t count = flippergotchi_action_parameter_count(app, app->selected_action);
    if(count == 0) return false;

    app->selected_param_index = (uint8_t)flippergotchi_action_parameter_index_clamp(
        app, app->selected_action, app->selected_param_index);
    FlipperGotchiUiParamKind kind = flippergotchi_action_parameter_kind(
        app, app->selected_action, app->selected_param_index);

    if(kind == FlipperGotchiUiParamChannel) {
        if(app->selected_action == FlipperGotchiActionKindWifiLabSoftAp) {
            uint8_t* ch = &app->lab_config.softap_channel;
            *ch = (delta > 0) ? (uint8_t)MIN(*ch + 1U, 13U) : (uint8_t)MAX(*ch - 1U, 1U);
            flippergotchi_lab_config_save(app->storage, &app->lab_config);
        } else if(app->selected_action == FlipperGotchiActionKindEspNowPeer) {
            uint8_t* ch = &app->lab_config.espnow_channel;
            *ch = (delta > 0) ? (uint8_t)MIN(*ch + 1U, 13U) : (uint8_t)MAX(*ch - 1U, 1U);
            flippergotchi_lab_config_save(app->storage, &app->lab_config);
        } else if(flippergotchi_action_uses_primary_target_channel(app->selected_action)) {
            uint8_t* channel = &app->active_targets_config.primary.channel;
            *channel = (delta > 0) ? (uint8_t)MIN(*channel + 1U, 14U) :
                                     (uint8_t)MAX(*channel - 1U, 1U);
            flippergotchi_active_targets_config_save(app->storage, &app->active_targets_config);
        } else if(flippergotchi_action_uses_secondary_target_channel(app->selected_action)) {
            uint8_t* channel = &app->active_targets_config.secondary.channel;
            *channel = (delta > 0) ? (uint8_t)MIN(*channel + 1U, 14U) :
                                     (uint8_t)MAX(*channel - 1U, 1U);
            flippergotchi_active_targets_config_save(app->storage, &app->active_targets_config);
        } else {
            uint8_t* channel = &app->channel_override_by_action[app->selected_action];
            if(delta > 0) {
                *channel = (*channel >= 14U) ? 0U : (uint8_t)(*channel + 1U);
            } else {
                *channel = (*channel == 0U) ? 14U : (uint8_t)(*channel - 1U);
            }
        }
        return true;
    }

    if(kind == FlipperGotchiUiParamDuration) {
        if(app->selected_action == FlipperGotchiActionKindLabTxArm) {
            uint32_t current = app->lab_config.arm_duration_ms;
            if(current < 5000U) current = 5000U;
            if(delta > 0) {
                current = MIN(current + 5000U, FLIPPERGOTCHI_LAB_ARM_MAX_MS);
            } else if(current > 5000U) {
                current -= 5000U;
            }
            app->lab_config.arm_duration_ms = current;
            app->dwell_override_ms[app->selected_action] = 0U;
            flippergotchi_lab_config_save(app->storage, &app->lab_config);
            return true;
        }
        if(app->selected_action == FlipperGotchiActionKindRouterSpeedTest) {
            uint32_t current = app->speed_test_config.duration_ms > 0 ? app->speed_test_config.duration_ms :
                                                                     5000U;
            uint32_t max_ms = flippergotchi_action_duration_max_ms(app->selected_action);
            if(delta > 0) {
                current = MIN(current + 1000U, max_ms);
            } else if(current > 1000U) {
                current -= 1000U;
            }
            app->speed_test_config.duration_ms = current;
            flippergotchi_router_speed_test_config_save(app->storage, &app->speed_test_config);
            return true;
        }

        uint32_t default_ms =
            flippergotchi_action_default_duration_ms(app, app->selected_action);
        uint32_t max_ms = flippergotchi_action_duration_max_ms(app->selected_action);
        uint32_t current = app->dwell_override_ms[app->selected_action] > 0 ?
                               app->dwell_override_ms[app->selected_action] :
                               default_ms;
        if(delta > 0) {
            current = MIN(current + 1000U, max_ms);
        } else if(current > 1000U) {
            current -= 1000U;
        }
        app->dwell_override_ms[app->selected_action] =
            (current == default_ms) ? 0U : current;
        return true;
    }

    if(kind == FlipperGotchiUiParamTcpEnabled) {
        app->speed_test_config.tcp_enabled = !app->speed_test_config.tcp_enabled;
        flippergotchi_router_speed_test_config_save(app->storage, &app->speed_test_config);
        return true;
    }

    if(kind == FlipperGotchiUiParamLabArmScope) {
        size_t sc_count = flippergotchi_lab_selectable_scope_count();
        if(sc_count > 0) {
            if(delta > 0) {
                app->lab_config.arm_scope_index =
                    (uint8_t)((app->lab_config.arm_scope_index + 1U) % sc_count);
            } else {
                app->lab_config.arm_scope_index =
                    (app->lab_config.arm_scope_index == 0U) ?
                        (uint8_t)(sc_count - 1U) :
                        (uint8_t)(app->lab_config.arm_scope_index - 1U);
            }
            flippergotchi_lab_config_save(app->storage, &app->lab_config);
        }
        return true;
    }
    if(kind == FlipperGotchiUiParamLabStaProto) {
        app->lab_config.sta_use_tcp = !app->lab_config.sta_use_tcp;
        flippergotchi_lab_config_save(app->storage, &app->lab_config);
        return true;
    }
    if(kind == FlipperGotchiUiParamLabStaCount) {
        uint8_t* c = &app->lab_config.sta_echo_count;
        *c = (delta > 0) ? (uint8_t)MIN(*c + 1U, 10U) : (uint8_t)MAX(*c - 1U, 1U);
        flippergotchi_lab_config_save(app->storage, &app->lab_config);
        return true;
    }
    if(kind == FlipperGotchiUiParamLabBleAuth) {
        app->lab_config.ble_auth_mitm = !app->lab_config.ble_auth_mitm;
        flippergotchi_lab_config_save(app->storage, &app->lab_config);
        return true;
    }
    if(kind == FlipperGotchiUiParamLabBleAddrType) {
        app->lab_config.ble_addr_type = app->lab_config.ble_addr_type ? 0U : 1U;
        flippergotchi_lab_config_save(app->storage, &app->lab_config);
        return true;
    }
    if(kind == FlipperGotchiUiParamLabEspNowEnabled) {
        app->lab_config.espnow_enabled = !app->lab_config.espnow_enabled;
        flippergotchi_lab_config_save(app->storage, &app->lab_config);
        return true;
    }
    if(kind == FlipperGotchiUiParamLabEspNowMode) {
        app->lab_config.espnow_listen = !app->lab_config.espnow_listen;
        flippergotchi_lab_config_save(app->storage, &app->lab_config);
        return true;
    }
    if(kind == FlipperGotchiUiParamLabEspNowCount) {
        uint8_t* c = &app->lab_config.espnow_count;
        *c = (delta > 0) ? (uint8_t)MIN(*c + 1U, 10U) : (uint8_t)MAX(*c - 1U, 1U);
        flippergotchi_lab_config_save(app->storage, &app->lab_config);
        return true;
    }

    return false;
}

static bool flippergotchi_move_selected_parameter(FlipperGotchiApp* app, int8_t delta) {
    if(!app || delta == 0) return false;

    size_t count = flippergotchi_action_parameter_count(app, app->selected_action);
    if(count == 0) return false;

    size_t selected = flippergotchi_action_parameter_index_clamp(
        app, app->selected_action, app->selected_param_index);
    if(delta > 0) {
        selected = (selected + 1U) % count;
    } else {
        selected = (selected == 0U) ? (count - 1U) : (selected - 1U);
    }
    app->selected_param_index = (uint8_t)selected;
    return true;
}

static void flippergotchi_select_action(FlipperGotchiApp* app, FlipperGotchiActionKind action) {
    FlipperGotchiOuterMode outer_mode = flippergotchi_action_outer_mode(action);
    app->selected_outer_mode = outer_mode;
    app->selected_action = action;
    app->selected_action_by_mode[outer_mode] = action;
    flippergotchi_action_config_init(&app->action_config, action);
    flippergotchi_parameter_selection_clamp(app);
    flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
}

static void flippergotchi_select_outer_mode(
    FlipperGotchiApp* app,
    FlipperGotchiOuterMode outer_mode) {
    outer_mode = flippergotchi_outer_mode_normalize(outer_mode);
    app->selected_outer_mode = outer_mode;

    FlipperGotchiActionKind action = app->selected_action_by_mode[outer_mode];
    if(!flippergotchi_action_in_outer_mode(action, outer_mode)) {
        action = flippergotchi_outer_mode_first_action(outer_mode);
        app->selected_action_by_mode[outer_mode] = action;
    }

    app->selected_action = action;
    flippergotchi_action_config_init(&app->action_config, action);
    flippergotchi_parameter_selection_clamp(app);
    flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
}

static void flippergotchi_set_outer_menu_visible(FlipperGotchiApp* app, bool visible) {
    app->outer_menu_visible = visible;
    if(visible) {
        app->params_visible = false;
    }
    flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
}

static void flippergotchi_start_selected_action(FlipperGotchiApp* app) {
    app->outer_menu_visible = false;
    app->params_visible = false;
    if(flippergotchi_action_opens_profiles(app->selected_action)) {
        flippergotchi_profiles_refresh(app);
        view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdProfiles);
        return;
    }

    if(app->selected_action == FlipperGotchiActionKindHelp) {
        text_box_reset(app->help_text_box);
        text_box_set_font(app->help_text_box, TextBoxFontText);
        text_box_set_focus(app->help_text_box, TextBoxFocusStart);
        text_box_set_text(app->help_text_box, flippergotchi_help_text);
        view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdHelp);
        return;
    }

    if(flippergotchi_action_opens_logs(app->selected_action)) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateIdle, "See apps_data/flippergotchi");
        return;
    }

    flippergotchi_start_selected_module(app);
}

static bool flippergotchi_stop_too_early(const FlipperGotchiApp* app) {
    return app->running &&
           (furi_get_tick() - app->run_start_tick) < FLIPPERGOTCHI_RUN_STOP_DEBOUNCE_MS;
}

static bool flippergotchi_input_callback(InputEvent* event, void* context) {
    FlipperGotchiApp* app = context;

    if(event->type == InputTypeLong && event->key == InputKeyOk && !app->running &&
       !app->outer_menu_visible) {
        app->params_visible = !app->params_visible;
        flippergotchi_parameter_selection_clamp(app);
        flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
        return true;
    }

    if(event->type == InputTypeShort && event->key == InputKeyOk) {
        if(app->running) {
            if(!flippergotchi_stop_too_early(app)) {
                flippergotchi_stop_run(app);
            }
        } else if(app->outer_menu_visible) {
            app->outer_menu_visible = false;
            flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
        } else if(app->params_visible &&
                  flippergotchi_parameter_kind_is_text(flippergotchi_selected_parameter_kind(app))) {
            FlipperGotchiUiParamKind kind = flippergotchi_selected_parameter_kind(app);
            if(kind == FlipperGotchiUiParamTargetIp || kind == FlipperGotchiUiParamUdpPort ||
               kind == FlipperGotchiUiParamTcpPort) {
                flippergotchi_open_router_speed_param_editor(app, kind);
            } else if(
                kind == FlipperGotchiUiParamLabStaPeerIp ||
                kind == FlipperGotchiUiParamLabEchoPort ||
                kind == FlipperGotchiUiParamLabBlePasskey ||
                kind == FlipperGotchiUiParamLabBlePeerMac ||
                kind == FlipperGotchiUiParamLabEspNowPeerMac ||
                kind == FlipperGotchiUiParamLabEspNowKey) {
                flippergotchi_open_lab_param_editor(app, kind);
            } else {
                flippergotchi_open_active_target_param_editor(app, kind);
            }
        } else {
            flippergotchi_start_selected_action(app);
        }
        return true;
    }

    /* Walk Survey: Up = MARK while running, without stopping collection. */
    if(event->type == InputTypeShort && event->key == InputKeyUp && app->running &&
       app->walk.active) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_write_walk_mark_locked(app, "button");
        furi_mutex_release(app->io_mutex);
        return true;
    }

    if(event->type == InputTypeShort && event->key == InputKeyUp && !app->running) {
        if(app->outer_menu_visible) {
            flippergotchi_select_outer_mode(
                app, flippergotchi_outer_mode_previous(app->selected_outer_mode));
        } else if(app->params_visible && flippergotchi_move_selected_parameter(app, -1)) {
            flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
        }
        return true;
    }

    if(event->type == InputTypeShort && event->key == InputKeyDown && !app->running) {
        if(app->outer_menu_visible) {
            flippergotchi_select_outer_mode(
                app, flippergotchi_outer_mode_next(app->selected_outer_mode));
        } else if(app->params_visible && flippergotchi_move_selected_parameter(app, 1)) {
            flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
        }
        return true;
    }

    if(event->type == InputTypeShort && event->key == InputKeyRight && !app->running) {
        if(app->params_visible) {
            if(flippergotchi_adjust_selected_parameter(app, 1)) {
                flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
            }
        } else if(!app->outer_menu_visible) {
            flippergotchi_select_action(
                app,
                flippergotchi_outer_mode_adjacent_action(
                    app->selected_outer_mode, app->selected_action, 1));
        }
        return true;
    }

    if(event->type == InputTypeShort && event->key == InputKeyLeft && !app->running) {
        if(app->params_visible) {
            if(flippergotchi_adjust_selected_parameter(app, -1)) {
                flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
            }
        } else if(!app->outer_menu_visible) {
            flippergotchi_select_action(
                app,
                flippergotchi_outer_mode_adjacent_action(
                    app->selected_outer_mode, app->selected_action, -1));
        }
        return true;
    }

    if(event->type == InputTypeShort && event->key == InputKeyBack) {
        if(app->running) {
            if(!flippergotchi_stop_too_early(app)) {
                flippergotchi_stop_run(app);
            }
        } else if(app->params_visible) {
            app->params_visible = false;
            flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
        } else if(!app->outer_menu_visible) {
            flippergotchi_set_outer_menu_visible(app, true);
        } else {
            view_dispatcher_stop(app->view_dispatcher);
        }
        return true;
    }

    return false;
}

static bool flippergotchi_navigation_callback(void* context) {
    FlipperGotchiApp* app = context;

    if(app->running) {
        flippergotchi_stop_run(app);
    }
    view_dispatcher_stop(app->view_dispatcher);
    return true;
}

static FlipperGotchiApp* flippergotchi_app_alloc(void) {
    FlipperGotchiApp* app = malloc(sizeof(FlipperGotchiApp));
    if(!app) return NULL;
    memset(app, 0, sizeof(FlipperGotchiApp));

    app->gui = furi_record_open(RECORD_GUI);
    app->storage = furi_record_open(RECORD_STORAGE);
    app->view_dispatcher = view_dispatcher_alloc();
    app->view = view_alloc();
    app->profiles_submenu = submenu_alloc();
    app->help_text_box = text_box_alloc();
    app->text_input = text_input_alloc();
    app->io_mutex = furi_mutex_alloc(FuriMutexTypeNormal);
    app->json_mutex = furi_mutex_alloc(FuriMutexTypeNormal);
#if FLIPPERGOTCHI_HOST_STREAM_ENABLED
    app->host_stream = flippergotchi_host_stream_alloc();
#else
    app->host_stream = NULL;
#endif
    app->raw_log = flippergotchi_storage_log_alloc(app->storage);
    app->raw_frame_log = flippergotchi_storage_log_alloc(app->storage);
    app->telemetry_log = flippergotchi_storage_log_alloc(app->storage);
    app->windows_log = flippergotchi_storage_log_alloc(app->storage);
    app->action_log = flippergotchi_storage_log_alloc(app->storage);
    app->wifi_profiles = flippergotchi_wifi_profiles_alloc(app->storage);
    app->running = false;
    app->stop_requested = false;
    app->outer_menu_visible = true;
    app->params_visible = false;
    app->selected_outer_mode = FlipperGotchiOuterModeAuto;
    app->selected_action = FlipperGotchiActionKindAutoAgent;
    app->running_action = FlipperGotchiActionKindAutoAgent;
    app->passive_csi_channel = FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;
    app->selected_param_index = 0;
    app->profile_edit_stage = FlipperGotchiProfileEditNone;
    for(size_t i = 0; i < FlipperGotchiOuterModeCount; i++) {
        app->selected_action_by_mode[i] =
            flippergotchi_outer_mode_first_action((FlipperGotchiOuterMode)i);
    }
    flippergotchi_action_config_init(&app->action_config, app->selected_action);
    flippergotchi_auto_policy_reset(&app->auto_policy);
    flippergotchi_belief_reset(&app->belief);
    flippergotchi_capability_state_reset(&app->capabilities);
    flippergotchi_channel_scheduler_init(&app->scheduler);
    if(app->wifi_profiles) {
        flippergotchi_wifi_profiles_load(app->wifi_profiles);
    }
    flippergotchi_active_targets_config_reset(&app->active_targets_config);
    flippergotchi_active_targets_config_load(app->storage, &app->active_targets_config);
    flippergotchi_router_speed_test_config_reset(&app->speed_test_config);
    flippergotchi_router_speed_test_config_load(app->storage, &app->speed_test_config);
    flippergotchi_lab_config_reset(&app->lab_config);
    flippergotchi_lab_config_load(app->storage, &app->lab_config);
    flippergotchi_lab_state_reset(&app->lab_state);
    app->active_channel = flippergotchi_channel_scheduler_current(&app->scheduler);
    app->dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
        strlcpy(app->active_mode, flippergotchi_outer_mode_name(app->selected_outer_mode), sizeof(app->active_mode));
        strlcpy(
            app->active_strategy,
            flippergotchi_action_strategy(app->selected_action),
            sizeof(app->active_strategy));
    app->active_policy_reason[0] = '\0';
    app->decision_value_x100 = 0;
    app->decision_runner_up_x100 = 0;
    app->decision_candidate_count = 0;
    app->decision_channel = 0;
    app->decision_runner_up_action[0] = '\0';

    view_set_draw_callback(app->view, flippergotchi_draw_callback);
    view_set_input_callback(app->view, flippergotchi_input_callback);
    view_set_context(app->view, app);
    view_allocate_model(app->view, ViewModelTypeLocking, sizeof(FlipperGotchiViewModel));
    view_set_previous_callback(
        submenu_get_view(app->profiles_submenu), flippergotchi_profiles_previous_callback);
    view_set_previous_callback(
        text_box_get_view(app->help_text_box), flippergotchi_help_previous_callback);
    view_set_previous_callback(
        text_input_get_view(app->text_input), flippergotchi_text_input_previous_callback);
    flippergotchi_callback_app = app;
    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->state = FlipperGotchiRunStateIdle;
            model->rx_bytes = 0;
            model->rx_chunks = 0;
            model->telemetry_events = 0;
            model->unique_bssids = 0;
            model->windows = 0;
            model->last_score_x100 = 0;
            model->cycle_count = 0;
            model->dwell_ms = app->dwell_ms;
            model->active_channel = app->active_channel;
            flippergotchi_model_apply_selection(app, model, NULL, NULL);
            flippergotchi_model_apply_parameter_preview(app, model);
            model->raw_label[0] = '\0';
            model->json_label[0] = '\0';
            flippergotchi_profile_preview(app->wifi_profiles, model->profile, sizeof(model->profile));
            model->last_rx[0] = '\0';
        },
        true);

    flippergotchi_profiles_refresh(app);

    view_dispatcher_attach_to_gui(app->view_dispatcher, app->gui, ViewDispatcherTypeFullscreen);
    view_dispatcher_set_navigation_event_callback(
        app->view_dispatcher, flippergotchi_navigation_callback);
    view_dispatcher_set_event_callback_context(app->view_dispatcher, app);
    view_dispatcher_add_view(app->view_dispatcher, FlipperGotchiViewIdMain, app->view);
    view_dispatcher_add_view(
        app->view_dispatcher,
        FlipperGotchiViewIdProfiles,
        submenu_get_view(app->profiles_submenu));
    view_dispatcher_add_view(
        app->view_dispatcher, FlipperGotchiViewIdHelp, text_box_get_view(app->help_text_box));
    view_dispatcher_add_view(
        app->view_dispatcher,
        FlipperGotchiViewIdTextInput,
        text_input_get_view(app->text_input));
    view_dispatcher_switch_to_view(app->view_dispatcher, FlipperGotchiViewIdMain);

    app->uart =
        flippergotchi_uart_link_alloc(FuriHalSerialIdUsart, FLIPPERGOTCHI_UART_BAUD);
    if(app->uart) {
        flippergotchi_uart_link_set_rx_callback(app->uart, flippergotchi_uart_rx_callback, app);
    } else {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "UART busy");
    }

    return app;
}

static void flippergotchi_app_free(FlipperGotchiApp* app) {
    if(!app) return;

    if(flippergotchi_callback_app == app) {
        flippergotchi_callback_app = NULL;
    }

    if(app->running) {
        flippergotchi_write_start_debug(app, "cleanup: app_free stop requested\n");
        flippergotchi_stop_run(app);
        flippergotchi_write_start_debug(
            app, "cleanup: app_free worker idle, radio stop event recorded\n");
    } else {
        flippergotchi_write_start_debug(app, "cleanup: app_free no active run\n");
    }

    if(app->uart) {
#if FLIPPERGOTCHI_PUBLIC_RELEASE
        /* RC1 / TX-A: leaving the app MUST leave the public backend disarmed
           (except when deliberately entering ESP32 ROM download mode). */
        if(!app->keep_otg_on_exit) {
            flippergotchi_tx_line(app, "UTX_DISARM");
        }
#endif
        flippergotchi_uart_link_set_rx_callback(app->uart, NULL, NULL);
        flippergotchi_uart_link_free(app->uart);
    }
    memset(app->lab_ble_passkey, 0, sizeof(app->lab_ble_passkey));
    memset(app->lab_espnow_key, 0, sizeof(app->lab_espnow_key));
    memset(app->lab_text_buf, 0, sizeof(app->lab_text_buf));
    if(app->host_stream) {
        flippergotchi_host_stream_free(app->host_stream);
    }

    flippergotchi_storage_log_free(app->raw_log);
    flippergotchi_storage_log_free(app->raw_frame_log);
    flippergotchi_storage_log_free(app->telemetry_log);
    flippergotchi_storage_log_free(app->windows_log);
    flippergotchi_storage_log_free(app->action_log);
    flippergotchi_wifi_profiles_free(app->wifi_profiles);

    view_dispatcher_remove_view(app->view_dispatcher, FlipperGotchiViewIdTextInput);
    view_dispatcher_remove_view(app->view_dispatcher, FlipperGotchiViewIdHelp);
    view_dispatcher_remove_view(app->view_dispatcher, FlipperGotchiViewIdProfiles);
    view_dispatcher_remove_view(app->view_dispatcher, FlipperGotchiViewIdMain);
    view_dispatcher_free(app->view_dispatcher);
    text_box_free(app->help_text_box);
    text_input_free(app->text_input);
    submenu_free(app->profiles_submenu);
    view_free(app->view);

    furi_mutex_free(app->json_mutex);
    furi_mutex_free(app->io_mutex);

    furi_record_close(RECORD_STORAGE);
    furi_record_close(RECORD_GUI);

    free(app);
}

typedef struct {
    ViewDispatcher* vd;
    Widget* widget;
    FlipperGotchiUartBridge* bridge;
} FlipperGotchiBridgeUi;

static uint32_t flippergotchi_bridge_exit_cb(void* context) {
    UNUSED(context);
    return VIEW_NONE;
}

static void flippergotchi_bridge_tick_cb(void* context) {
    FlipperGotchiBridgeUi* ui = context;
    if(!ui || !ui->widget || !ui->bridge) return;
    FlipperGotchiUartBridgeStats st;
    flippergotchi_uart_bridge_get_stats(ui->bridge, &st);
    char text[128];
    snprintf(
        text,
        sizeof(text),
        "Baud: %lu (%s)\nTX: %lu B\nRX: %lu B\nBack / loader close",
        (unsigned long)st.baud,
        st.connected ? "open" : "idle",
        (unsigned long)st.tx_bytes,
        (unsigned long)st.rx_bytes);
    widget_reset(ui->widget);
    widget_add_string_element(
        ui->widget, 64, 4, AlignCenter, AlignTop, FontPrimary, "UART Bridge (CDC1)");
    widget_add_string_multiline_element(
        ui->widget, 4, 20, AlignLeft, AlignTop, FontSecondary, text);
}

static void flippergotchi_run_uart_bridge(uint32_t baud) {
    Gui* gui = furi_record_open(RECORD_GUI);
    FlipperGotchiBridgeUi ui;
    memset(&ui, 0, sizeof(ui));
    ui.vd = view_dispatcher_alloc();
    ui.widget = widget_alloc();
    ui.bridge = flippergotchi_uart_bridge_alloc(baud);

    view_set_previous_callback(widget_get_view(ui.widget), flippergotchi_bridge_exit_cb);
    view_dispatcher_add_view(ui.vd, 0, widget_get_view(ui.widget));
    view_dispatcher_attach_to_gui(ui.vd, gui, ViewDispatcherTypeFullscreen);
    view_dispatcher_set_tick_event_callback(ui.vd, flippergotchi_bridge_tick_cb, 250);
    view_dispatcher_set_event_callback_context(ui.vd, &ui);
    flippergotchi_bridge_tick_cb(&ui);
    view_dispatcher_switch_to_view(ui.vd, 0);
    view_dispatcher_run(ui.vd);

    flippergotchi_uart_bridge_free(ui.bridge);
    view_dispatcher_remove_view(ui.vd, 0);
    widget_free(ui.widget);
    view_dispatcher_free(ui.vd);
    furi_record_close(RECORD_GUI);
}

int32_t flippergotchi_app(void* p) {
    const char* launch_args = p;
    FlipperGotchiLaunchConfig launch_config = flippergotchi_parse_launch_config(launch_args);

    Expansion* expansion = furi_record_open(RECORD_EXPANSION);
    expansion_disable(expansion);

    bool otg_was_enabled = furi_hal_power_is_otg_enabled();
    uint8_t attempts = 0;
    while(!furi_hal_power_is_otg_enabled() && attempts++ < 5) {
        furi_hal_power_enable_otg();
        furi_delay_ms(10);
    }
    furi_delay_ms(200);

    bool keep_otg = launch_config.keep_otg_on_exit;
    if(launch_config.has_bridge) {
        /* Bridge mode: skip app_alloc() and startup stopscan so CDC1 is a clean
           transparent UART0 pipe suitable for UBOOTLOADER + esptool. */
        flippergotchi_run_uart_bridge(launch_config.bridge_baud);
    } else {
        FlipperGotchiApp* app = flippergotchi_app_alloc();
        if(app) {
            /* A previous session may have ended without app_free (crash, reboot,
             * power cut). Put the ESP32 radio back to a known idle state before
             * any new action is allowed to drive it. */
            bool preserve_lab_tx_gate =
                launch_config.has_action &&
                (launch_config.action == FlipperGotchiActionKindActiveScan ||
                 launch_config.action == FlipperGotchiActionKindDirectedActiveScan ||
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
                 launch_config.action == FlipperGotchiActionKindSdrTxTrial ||
#endif
                 launch_config.action == FlipperGotchiActionKindLabTxStatus ||
                 launch_config.action == FlipperGotchiActionKindLabTxArm ||
                 launch_config.action == FlipperGotchiActionKindLabTxDisarm ||
                 launch_config.action == FlipperGotchiActionKindWifiLabSta ||
                 launch_config.action == FlipperGotchiActionKindWifiLabSoftAp ||
                 launch_config.action == FlipperGotchiActionKindBleLabAdv ||
                 launch_config.action == FlipperGotchiActionKindBleLabGattServer ||
                 launch_config.action == FlipperGotchiActionKindBleLabGattClient ||
                 launch_config.action == FlipperGotchiActionKindEspNowPeer);
            if(!launch_config.has_stream && app->uart) {
                if(!preserve_lab_tx_gate) {
                    flippergotchi_write_start_debug(app, "startup: radio recovery stopscan\n");
                    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);
                    app->startup_recovery_sent = true;
                    furi_delay_ms(300);
                } else {
                    /* Read-only flush clears UART GPIO-init glitch bytes without
                       disarming fg_tx_gate. */
                    flippergotchi_write_start_debug(app, "startup: lab-tx read-only flush\n");
                    flippergotchi_tx_line(app, "");
                    furi_delay_ms(80);
                    flippergotchi_tx_line(app, "fgcap");
                    furi_delay_ms(120);
                }
            }

            if(launch_config.has_stream) {
                /* Let the host open the second CDC interface before the first
                 * protocol frame; otherwise HELLO/BEGIN can be lost while COM6 is
                 * still being enumerated. */
                if(launch_config.startup_delay_ms > 0) {
                    furi_delay_ms(launch_config.startup_delay_ms);
                }
                flippergotchi_file_stream_send(
                    app->storage,
                    app->host_stream,
                    launch_config.stream_path,
                    launch_config.stream_offset);
            } else {
                app->scripted_mark_count = launch_config.scripted_mark_count;
                memcpy(
                    app->scripted_marks_ms,
                    launch_config.scripted_marks_ms,
                    sizeof(app->scripted_marks_ms));

                if(launch_config.rejected_action) {
                    flippergotchi_write_start_debug(
                        app,
                        "launch: rejected non-admitted action in %s profile\n",
                        flippergotchi_build_profile_name());
                    flippergotchi_model_set_status(
                        app, FlipperGotchiRunStateError, "Action blocked (release)");
                } else if(launch_config.has_action) {
                    flippergotchi_select_action(app, launch_config.action);
                    app->outer_menu_visible = false;
                    flippergotchi_refresh_selection_model(app, FlipperGotchiRunStateIdle, NULL);
                }

                if(launch_config.has_channel) {
                    app->passive_csi_channel = launch_config.channel;
                    app->active_channel = launch_config.channel;
                    if(launch_config.has_action &&
                       flippergotchi_action_supports_channel_param(launch_config.action)) {
                        app->channel_override_by_action[launch_config.action] = launch_config.channel;
                    }
                    flippergotchi_channel_scheduler_init(&app->scheduler);
                    flippergotchi_channel_scheduler_add_candidate(&app->scheduler, launch_config.channel);
                }

                if(launch_config.has_dwell && launch_config.has_action) {
                    app->dwell_override_ms[launch_config.action] = launch_config.dwell_ms;
                }

                if(launch_config.autostart) {
                    furi_delay_ms(launch_config.startup_delay_ms);
                    flippergotchi_start_selected_action(app);
                }

                view_dispatcher_run(app->view_dispatcher);
            }
            /* Capture keep_otg BEFORE freeing app to avoid use-after-free. */
            keep_otg = app->keep_otg_on_exit || launch_config.keep_otg_on_exit;
            flippergotchi_app_free(app);
        } else {
            FURI_LOG_E(TAG, "Failed to allocate app");
        }
    }

    if(furi_hal_power_is_otg_enabled() && !otg_was_enabled && !keep_otg) {
        furi_hal_power_disable_otg();
    }

    expansion_enable(expansion);
    furi_record_close(RECORD_EXPANSION);

    return 0;
}
