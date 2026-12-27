#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "action_registry.h"
#include "capability_state.h"

/*
 * Unified ESP32-S3 Standard Low-Power Lab Radio protocol & fail-closed admission
 * service (RC1-1 / TX-A..TX-F).
 *
 * Pure protocol formatting, UART reply parsing, command admission filtering,
 * secret redaction, and fail-closed backend capability negotiation. Keeps no
 * GUI or Storage dependencies so every guard is auditable and host-testable.
 */

#define FLIPPERGOTCHI_LAB_SCOPE_NONE      (0U)
#define FLIPPERGOTCHI_LAB_SCOPE_WIFI_SCAN (1U << 0)
#define FLIPPERGOTCHI_LAB_SCOPE_WIFI_STA  (1U << 1)
#define FLIPPERGOTCHI_LAB_SCOPE_BLE_ADV   (1U << 2)
#define FLIPPERGOTCHI_LAB_SCOPE_SDR_TX    (1U << 3)
#define FLIPPERGOTCHI_LAB_SCOPE_BLE_GATT  (1U << 4)
#define FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP   (1U << 5)
#define FLIPPERGOTCHI_LAB_SCOPE_ESPNOW    (1U << 6)
#define FLIPPERGOTCHI_LAB_SCOPE_STD_ALL   (0x77U)
#define FLIPPERGOTCHI_LAB_SCOPE_ALL       (0x7FU)

#define FLIPPERGOTCHI_LAB_ARM_MIN_MS      (1000U)
#define FLIPPERGOTCHI_LAB_ARM_MAX_MS      (60000U)
#define FLIPPERGOTCHI_LAB_DEFAULT_PORT    (3333U)

typedef enum {
    FlipperGotchiBackendProfileUnknown = 0,
    FlipperGotchiBackendProfileRxOnly,
    FlipperGotchiBackendProfilePublicUnified,
    FlipperGotchiBackendProfilePrivateLab,
} FlipperGotchiBackendProfile;

typedef struct {
    bool valid;
    bool ok;
    char op[20];
    bool connected;
    bool ip_acquired;
    bool authenticated;
    char auth_mode[8];
    uint32_t clients_connected;
    uint32_t sta_joined;
    uint32_t unauth_rejects;
    uint32_t ap_count;
    uint32_t rx_pkts;
    uint32_t tx_pkts;
    uint32_t rx_bytes;
    uint32_t tx_bytes;
    uint32_t reads;
    uint32_t writes;
    uint32_t notifies;
    uint32_t sent;
    uint32_t req;
    uint32_t send_acked;
    uint32_t acks_ok;
    uint32_t crc_err;
    uint32_t auth_err;
    bool peer_bound;
    bool encrypted;
    bool svc_found;
    bool chr_found;
    bool subscribed;
    bool wrote;
    bool notify_ok;
    bool read_ok;
    bool echo_match;
    bool integrity_ok;
    uint8_t channel;
    int8_t rssi;
    int8_t wifi_pwr_qdbm;
    bool wifi_pwr_valid;
    int8_t ble_pwr_dbm;
    bool ble_pwr_valid;
    bool guard_ok;
    int32_t err;
    char step[24];
    char stop_reason[24];
    char rf_owner[16];
    bool tx_armed;
} FlipperGotchiLabOpResult;

typedef struct {
    bool fgcap_seen;
    bool uinfo_seen;
    bool tx_status_seen;
    bool power_seen;
    bool ustatus_seen;

    FlipperGotchiBackendProfile profile;
    char fw_version[24];
    bool rx_only;
    bool lab_tx_enabled;
    bool sdr_tx_enabled;
    bool auto_tx_enabled;
    bool ble_enabled;
    bool gatt_enabled;
    bool wifi_ap_enabled;
    bool espnow_enabled;

    bool tx_build_enabled;
    bool tx_armed;
    bool tx_auto_arm;
    char tx_scope_name[16];
    uint32_t tx_scope_mask;
    uint32_t tx_remaining_ms;
    uint32_t tx_deny_count;
    uint32_t tx_expiry_count;
    uint32_t tx_cancel_count;
    char tx_reason[24];
    char rf_owner[16];

    int8_t wifi_req_qdbm;
    int8_t wifi_actual_qdbm;
    bool wifi_applied;
    int8_t wifi_min_qdbm;
    int8_t wifi_cap_qdbm;
    int8_t ble_req_dbm;
    int8_t ble_actual_dbm;
    bool ble_applied;
    int8_t ble_min_dbm;
    int8_t ble_cap_dbm;
    bool sdr_calibrated;

    /* Ephemeral BLE MITM passkey emitted by UBLE_GATT_SRV (`UBLE_GATT_PASSKEY pin=...`). */
    bool gatt_passkey_seen;
    char gatt_passkey[8];

    /* Last UERR response from backend. */
    bool uerr_seen;
    char uerr_code[16];
    char uerr_msg[32];

    /* Last completed TX / arm / disarm operation result. */
    FlipperGotchiLabOpResult last_op;
} FlipperGotchiLabState;

void flippergotchi_lab_state_reset(FlipperGotchiLabState* state);
void flippergotchi_lab_op_result_reset(FlipperGotchiLabOpResult* op);

const char* flippergotchi_lab_profile_name(FlipperGotchiBackendProfile profile);

/* Standard scope table for UI selector (excludes sdr_tx/all in public release). */
size_t flippergotchi_lab_selectable_scope_count(void);
uint32_t flippergotchi_lab_selectable_scope_mask(size_t index);
const char* flippergotchi_lab_scope_name(uint32_t scope_mask);
bool flippergotchi_lab_parse_scope(const char* name, uint32_t* out_mask);
uint32_t flippergotchi_lab_required_scope_for_action(FlipperGotchiActionKind action);

/* Parse one UART line from the S3 backend. Updates `state` and mirrors capability
 * bits into `caps` (when non-NULL). Returns true if the line matched a known
 * RC1-1 lab/identity/status record. */
bool flippergotchi_lab_parse_line(
    const char* line,
    FlipperGotchiLabState* state,
    FlipperGotchiCapabilityState* caps);

/* Fail-closed UART command admission guard enforced before any TX on UART0.
 * In FLIPPERGOTCHI_PUBLIC_RELEASE, blocks legacy intrusive/credential commands,
 * experimental SDR TX, and auto-arm / SDR-TX scope arming. */
bool flippergotchi_lab_command_is_admitted(const char* line);

/* Redact sensitive credentials (-p, pass=, key=, pmk=, lmk=, passkey=) before
 * writing any TX command to SD logs or host streams. */
void flippergotchi_lab_redact_command(const char* line, char* out, size_t out_size);

/* Fail-closed backend capability + authorization admission check for Lab TX UI
 * actions (`LabTxArm`, `ActiveScan`, `WifiLabSta`, `WifiLabSoftAp`, `BleLabAdv`,
 * `BleLabGattServer`, `BleLabGattClient`, `EspNowPeer`).
 * Returns true only if the connected S3 backend explicitly advertises support
 * (never rx_only or unknown) and, for TX actions, is armed with matching scope. */
bool flippergotchi_lab_check_backend_admission(
    FlipperGotchiActionKind action,
    const FlipperGotchiCapabilityState* caps,
    const FlipperGotchiLabState* lab,
    uint32_t requested_arm_scope,
    char* reason,
    size_t reason_size);

/* Pure input validators and safe UART command builders (no newline appended;
 * callers use uart_link_tx_line). Return false on invalid or unsafe inputs. */
bool flippergotchi_lab_token_safe(const char* text, size_t min_len, size_t max_len);
bool flippergotchi_lab_mac_valid(const char* mac, bool require_unicast);
bool flippergotchi_lab_ipv4_valid(const char* ip);
bool flippergotchi_lab_passkey_valid(const char* pin);

bool flippergotchi_lab_build_arm_cmd(
    char* out,
    size_t out_size,
    uint32_t scope_mask,
    uint32_t duration_ms);

bool flippergotchi_lab_build_disarm_cmd(char* out, size_t out_size);

bool flippergotchi_lab_build_wifi_active_cmd(char* out, size_t out_size, uint8_t channel);

bool flippergotchi_lab_build_wifi_join_cmd(
    char* out,
    size_t out_size,
    const char* ssid,
    const char* pass,
    uint32_t duration_ms,
    const char* peer_ip,
    uint16_t port,
    uint8_t count,
    bool use_tcp);

bool flippergotchi_lab_build_wifi_ap_cmd(
    char* out,
    size_t out_size,
    const char* ssid,
    const char* pass,
    uint8_t channel,
    uint32_t duration_ms,
    uint16_t port);

bool flippergotchi_lab_build_ble_adv_cmd(char* out, size_t out_size, uint32_t duration_ms);

bool flippergotchi_lab_build_ble_gatt_srv_cmd(
    char* out,
    size_t out_size,
    uint32_t duration_ms,
    bool mitm_auth,
    const char* passkey);

bool flippergotchi_lab_build_ble_gatt_cli_cmd(
    char* out,
    size_t out_size,
    const char* peer_mac,
    uint8_t addr_type,
    uint32_t duration_ms,
    const char* msg,
    bool mitm_auth,
    const char* passkey);

bool flippergotchi_lab_build_espnow_cmd(
    char* out,
    size_t out_size,
    uint8_t channel,
    uint8_t count,
    bool listen_mode,
    const char* peer_mac,
    const char* key,
    uint32_t duration_ms,
    const char* msg);
