#include "lab_radio.h"

#include "app_config.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char lab_ascii_lower(char c) {
    if(c >= 'A' && c <= 'Z') return (char)(c + ('a' - 'A'));
    return c;
}

static bool lab_ieq(const char* a, const char* b) {
    if(!a || !b) return false;
    while(*a && *b) {
        if(lab_ascii_lower(*a) != lab_ascii_lower(*b)) return false;
        a++;
        b++;
    }
    return *a == '\0' && *b == '\0';
}

#if FLIPPERGOTCHI_PUBLIC_RELEASE
static bool lab_istarts_with_word(const char* line, const char* prefix) {
    if(!line || !prefix) return false;
    size_t n = strlen(prefix);
    for(size_t i = 0; i < n; i++) {
        if(line[i] == '\0' || lab_ascii_lower(line[i]) != lab_ascii_lower(prefix[i])) {
            return false;
        }
    }
    char next = line[n];
    return next == '\0' || next == ' ' || next == '\t';
}
#endif

static const char* lab_skip_ws(const char* s) {
    if(!s) return "";
    while(*s == ' ' || *s == '\t' || *s == '>') s++;
    return s;
}

static const char* lab_find_record(const char* line, const char* marker) {
    if(!line || !marker) return NULL;
    size_t n = strlen(marker);
    const char* search = lab_skip_ws(line);
    while((search = strstr(search, marker)) != NULL) {
        bool trail_ok = (search[n] == ' ' || search[n] == '\0' || search[n] == '\t');
        bool lead_ok =
            (search == line) ||
            (search[-1] != '_' && !(search[-1] >= 'A' && search[-1] <= 'Z'));
        if(trail_ok && lead_ok) return search;
        search++;
    }
    return NULL;
}

static const char* lab_find_kv_value(const char* rec, const char* key_with_sep) {
    if(!rec || !key_with_sep) return NULL;
    size_t klen = strlen(key_with_sep);
    const char* p = rec;
    while((p = strstr(p, key_with_sep)) != NULL) {
        bool lead_ok = (p == rec) || (p[-1] == ' ' || p[-1] == '\t');
        if(lead_ok) {
            return p + klen;
        }
        p += 1;
    }
    return NULL;
}

static bool lab_read_str(const char* rec, const char* key_with_sep, char* out, size_t out_size) {
    if(!out || out_size == 0) return false;
    const char* v = lab_find_kv_value(rec, key_with_sep);
    if(!v) return false;
    size_t len = 0;
    while(v[len] != '\0' && v[len] != ' ' && v[len] != '\t' && v[len] != '\r' && v[len] != '\n') {
        len++;
    }
    if(len == 0) return false;
    if(len >= out_size) len = out_size - 1U;
    memcpy(out, v, len);
    out[len] = '\0';
    return true;
}

static bool lab_read_u32(const char* rec, const char* key_with_sep, uint32_t* out) {
    if(!out) return false;
    const char* v = lab_find_kv_value(rec, key_with_sep);
    if(!v || *v == '\0') return false;
    char* end = NULL;
    unsigned long val = strtoul(v, &end, 0);
    if(end == v) return false;
    if(*end != '\0' && *end != ' ' && *end != '\t' && *end != '\r' && *end != '\n') return false;
    *out = (uint32_t)val;
    return true;
}

static bool lab_read_i32(const char* rec, const char* key_with_sep, int32_t* out) {
    if(!out) return false;
    const char* v = lab_find_kv_value(rec, key_with_sep);
    if(!v || *v == '\0') return false;
    char* end = NULL;
    long val = strtol(v, &end, 10);
    if(end == v) return false;
    if(*end != '\0' && *end != ' ' && *end != '\t' && *end != '\r' && *end != '\n') return false;
    *out = (int32_t)val;
    return true;
}

static bool lab_read_bool01(const char* rec, const char* key_with_sep, bool* out) {
    uint32_t v = 0;
    if(!lab_read_u32(rec, key_with_sep, &v)) return false;
    if(out) *out = (v != 0U);
    return true;
}

static FlipperGotchiBackendProfile lab_parse_profile(const char* name) {
    if(!name || name[0] == '\0') return FlipperGotchiBackendProfileUnknown;
    if(strcmp(name, "rx_only") == 0) return FlipperGotchiBackendProfileRxOnly;
    if(strcmp(name, "public_unified") == 0) return FlipperGotchiBackendProfilePublicUnified;
    if(strcmp(name, "private_lab") == 0) return FlipperGotchiBackendProfilePrivateLab;
    return FlipperGotchiBackendProfileUnknown;
}

static void lab_set_reason(char* reason, size_t reason_size, const char* text) {
    if(!reason || reason_size == 0) return;
    snprintf(reason, reason_size, "%s", text ? text : "");
}

static void lab_str_append(char* dst, size_t dst_size, const char* src) {
    if(!dst || dst_size == 0 || !src) return;
    size_t used = strlen(dst);
    if(used >= dst_size - 1U) return;
    snprintf(dst + used, dst_size - used, "%s", src);
}

void flippergotchi_lab_op_result_reset(FlipperGotchiLabOpResult* op) {
    if(!op) return;
    memset(op, 0, sizeof(*op));
}

void flippergotchi_lab_state_reset(FlipperGotchiLabState* state) {
    if(!state) return;
    memset(state, 0, sizeof(*state));
    state->profile = FlipperGotchiBackendProfileUnknown;
    snprintf(state->tx_scope_name, sizeof(state->tx_scope_name), "none");
    snprintf(state->rf_owner, sizeof(state->rf_owner), "UNKNOWN");
    state->wifi_min_qdbm = 8;
    state->wifi_cap_qdbm = 34;
    state->ble_min_dbm = -12;
    state->ble_cap_dbm = 0;
}

const char* flippergotchi_lab_profile_name(FlipperGotchiBackendProfile profile) {
    switch(profile) {
    case FlipperGotchiBackendProfileRxOnly:
        return "rx_only";
    case FlipperGotchiBackendProfilePublicUnified:
        return "public_unified";
    case FlipperGotchiBackendProfilePrivateLab:
        return "private_lab";
    case FlipperGotchiBackendProfileUnknown:
    default:
        return "unknown";
    }
}

static const uint32_t lab_selectable_scopes[] = {
    FLIPPERGOTCHI_LAB_SCOPE_STD_ALL,
    FLIPPERGOTCHI_LAB_SCOPE_WIFI_SCAN,
    FLIPPERGOTCHI_LAB_SCOPE_WIFI_STA,
    FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP,
    FLIPPERGOTCHI_LAB_SCOPE_BLE_ADV,
    FLIPPERGOTCHI_LAB_SCOPE_BLE_GATT,
    FLIPPERGOTCHI_LAB_SCOPE_ESPNOW,
};

size_t flippergotchi_lab_selectable_scope_count(void) {
    return sizeof(lab_selectable_scopes) / sizeof(lab_selectable_scopes[0]);
}

uint32_t flippergotchi_lab_selectable_scope_mask(size_t index) {
    size_t count = flippergotchi_lab_selectable_scope_count();
    if(index >= count) return FLIPPERGOTCHI_LAB_SCOPE_STD_ALL;
    return lab_selectable_scopes[index];
}

const char* flippergotchi_lab_scope_name(uint32_t scope_mask) {
    switch(scope_mask) {
    case FLIPPERGOTCHI_LAB_SCOPE_NONE:
        return "none";
    case FLIPPERGOTCHI_LAB_SCOPE_WIFI_SCAN:
        return "wifi_scan";
    case FLIPPERGOTCHI_LAB_SCOPE_WIFI_STA:
        return "wifi_sta";
    case FLIPPERGOTCHI_LAB_SCOPE_BLE_ADV:
        return "ble_adv";
    case FLIPPERGOTCHI_LAB_SCOPE_SDR_TX:
        return "sdr_tx";
    case FLIPPERGOTCHI_LAB_SCOPE_BLE_GATT:
        return "ble_gatt";
    case FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP:
        return "wifi_ap";
    case FLIPPERGOTCHI_LAB_SCOPE_ESPNOW:
        return "espnow";
    case FLIPPERGOTCHI_LAB_SCOPE_STD_ALL:
        return "std_all";
    case FLIPPERGOTCHI_LAB_SCOPE_ALL:
        return "all";
    default:
        return "mixed";
    }
}

bool flippergotchi_lab_parse_scope(const char* name, uint32_t* out_mask) {
    if(!name || !out_mask) return false;
    if(strcmp(name, "none") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_NONE;
        return true;
    }
    if(strcmp(name, "wifi_scan") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_WIFI_SCAN;
        return true;
    }
    if(strcmp(name, "wifi_sta") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_WIFI_STA;
        return true;
    }
    if(strcmp(name, "ble_adv") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_BLE_ADV;
        return true;
    }
    if(strcmp(name, "sdr_tx") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_SDR_TX;
        return true;
    }
    if(strcmp(name, "ble_gatt") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_BLE_GATT;
        return true;
    }
    if(strcmp(name, "wifi_ap") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP;
        return true;
    }
    if(strcmp(name, "espnow") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_ESPNOW;
        return true;
    }
    if(strcmp(name, "std_all") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_STD_ALL;
        return true;
    }
    if(strcmp(name, "all") == 0) {
        *out_mask = FLIPPERGOTCHI_LAB_SCOPE_ALL;
        return true;
    }
    return false;
}

uint32_t flippergotchi_lab_required_scope_for_action(FlipperGotchiActionKind action) {
    switch(action) {
    case FlipperGotchiActionKindActiveScan:
    case FlipperGotchiActionKindDirectedActiveScan:
        return FLIPPERGOTCHI_LAB_SCOPE_WIFI_SCAN;
    case FlipperGotchiActionKindWifiLabSta:
        return FLIPPERGOTCHI_LAB_SCOPE_WIFI_STA;
    case FlipperGotchiActionKindWifiLabSoftAp:
        return FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP;
    case FlipperGotchiActionKindBleLabAdv:
        return FLIPPERGOTCHI_LAB_SCOPE_BLE_ADV;
    case FlipperGotchiActionKindBleLabGattServer:
    case FlipperGotchiActionKindBleLabGattClient:
        return FLIPPERGOTCHI_LAB_SCOPE_BLE_GATT;
    case FlipperGotchiActionKindEspNowPeer:
        return FLIPPERGOTCHI_LAB_SCOPE_ESPNOW;
    case FlipperGotchiActionKindSdrTxTrial:
        return FLIPPERGOTCHI_LAB_SCOPE_SDR_TX;
    default:
        return FLIPPERGOTCHI_LAB_SCOPE_NONE;
    }
}

static void lab_sync_caps(const FlipperGotchiLabState* state, FlipperGotchiCapabilityState* caps) {
    if(!state || !caps) return;
    if(state->uinfo_seen || state->ble_enabled) {
        flippergotchi_capability_state_update_ble(caps, state->ble_enabled);
    }
    flippergotchi_capability_state_update_lab(
        caps,
        state->rx_only,
        state->lab_tx_enabled,
        state->gatt_enabled,
        state->wifi_ap_enabled,
        state->espnow_enabled);
}

static void lab_parse_common_tail(
    const char* rec,
    FlipperGotchiLabOpResult* op,
    FlipperGotchiLabState* state) {
    bool b = false;
    int32_t iv = 0;
    if(lab_read_bool01(rec, "ok=", &b)) op->ok = b;
    if(lab_read_bool01(rec, "guard_ok=", &b)) op->guard_ok = b;
    if(lab_read_i32(rec, "err=", &iv)) op->err = iv;
    (void)lab_read_str(rec, "step=", op->step, sizeof(op->step));
    (void)lab_read_str(rec, "stop_reason=", op->stop_reason, sizeof(op->stop_reason));
    if(lab_read_str(rec, "rf_owner=", op->rf_owner, sizeof(op->rf_owner))) {
        snprintf(state->rf_owner, sizeof(state->rf_owner), "%s", op->rf_owner);
    }
    if(lab_read_bool01(rec, "tx_armed=", &b)) {
        op->tx_armed = b;
        state->tx_armed = b;
    }
}

bool flippergotchi_lab_parse_line(
    const char* line,
    FlipperGotchiLabState* state,
    FlipperGotchiCapabilityState* caps) {
    if(!line || !state) return false;

    const char* rec = NULL;

    /* 1. FGCAP (RC1-1 unified capability line). */
    if((rec = lab_find_record(line, "FGCAP")) != NULL) {
        char prof[24] = "";
        bool parsed_rc1 = false;
        if(lab_read_str(rec, "PROFILE:", prof, sizeof(prof))) {
            state->profile = lab_parse_profile(prof);
            state->rx_only = (state->profile == FlipperGotchiBackendProfileRxOnly);
            parsed_rc1 = true;
        }
        bool b = false;
        if(lab_read_bool01(rec, "BLE:", &b)) {
            state->ble_enabled = b;
            parsed_rc1 = true;
        }
        if(lab_read_bool01(rec, "LAB_TX:", &b)) {
            state->lab_tx_enabled = b;
            if(!b && state->profile == FlipperGotchiBackendProfileRxOnly) {
                state->rx_only = true;
            }
            parsed_rc1 = true;
        }
        if(lab_read_bool01(rec, "TX_ARMED:", &b)) {
            state->tx_armed = b;
            parsed_rc1 = true;
        }
        if(lab_read_bool01(rec, "GATT:", &b)) {
            state->gatt_enabled = b;
            parsed_rc1 = true;
        }
        if(lab_read_bool01(rec, "WIFI_AP:", &b)) {
            state->wifi_ap_enabled = b;
            parsed_rc1 = true;
        }
        if(lab_read_bool01(rec, "ESPNOW:", &b)) {
            state->espnow_enabled = b;
            parsed_rc1 = true;
        }
        if(lab_read_bool01(rec, "SDR_TX:", &b)) {
            state->sdr_tx_enabled = b;
            parsed_rc1 = true;
        }
        state->fgcap_seen = true;
        if(parsed_rc1) {
            lab_sync_caps(state, caps);
        }
        return true;
    }

    /* 2. UINFO */
    if((rec = lab_find_record(line, "UINFO")) != NULL) {
        char prof[24] = "";
        (void)lab_read_str(rec, "fw=", state->fw_version, sizeof(state->fw_version));
        if(lab_read_str(rec, "profile=", prof, sizeof(prof))) {
            state->profile = lab_parse_profile(prof);
        }
        bool b = false;
        if(lab_read_bool01(rec, "rx_only=", &b)) state->rx_only = b;
        if(lab_read_bool01(rec, "lab_tx=", &b)) state->lab_tx_enabled = b;
        if(lab_read_bool01(rec, "sdr_tx=", &b)) state->sdr_tx_enabled = b;
        if(lab_read_bool01(rec, "auto_tx=", &b)) state->auto_tx_enabled = b;
        if(lab_read_bool01(rec, "ble=", &b)) state->ble_enabled = b;
        if(lab_read_bool01(rec, "gatt=", &b)) {
            state->gatt_enabled = b;
        } else if(!state->rx_only && state->lab_tx_enabled && state->ble_enabled) {
            /* Backward-compatible inference for RC1-0 UINFO if gatt= not present. */
            state->gatt_enabled = true;
        }
        if(lab_read_bool01(rec, "wifi_ap=", &b)) {
            state->wifi_ap_enabled = b;
        } else if(!state->rx_only && state->lab_tx_enabled) {
            state->wifi_ap_enabled = true;
        }
        if(lab_read_bool01(rec, "espnow=", &b)) {
            state->espnow_enabled = b;
        } else if(!state->rx_only && state->lab_tx_enabled) {
            state->espnow_enabled = true;
        }
        if(state->rx_only) {
            state->profile = FlipperGotchiBackendProfileRxOnly;
            state->lab_tx_enabled = false;
            state->gatt_enabled = false;
            state->wifi_ap_enabled = false;
            state->espnow_enabled = false;
        }
        state->uinfo_seen = true;
        lab_sync_caps(state, caps);
        return true;
    }

    /* 3. UTX_STATUS */
    if((rec = lab_find_record(line, "UTX_STATUS")) != NULL) {
        bool b = false;
        uint32_t u = 0;
        if(lab_read_bool01(rec, "build_enabled=", &b)) {
            state->tx_build_enabled = b;
            state->lab_tx_enabled = (!state->rx_only) && b;
        }
        if(lab_read_bool01(rec, "sdr_tx_enabled=", &b)) state->sdr_tx_enabled = b;
        if(lab_read_bool01(rec, "gatt_enabled=", &b)) state->gatt_enabled = b;
        if(lab_read_bool01(rec, "armed=", &b)) state->tx_armed = b;
        if(lab_read_bool01(rec, "auto_arm=", &b)) state->tx_auto_arm = b;
        if(lab_read_str(rec, "scope=", state->tx_scope_name, sizeof(state->tx_scope_name))) {
            uint32_t parsed_mask = 0;
            if(flippergotchi_lab_parse_scope(state->tx_scope_name, &parsed_mask)) {
                state->tx_scope_mask = parsed_mask;
            }
        }
        if(lab_read_u32(rec, "scope_mask=", &u)) state->tx_scope_mask = u;
        if(lab_read_u32(rec, "remaining_ms=", &u)) state->tx_remaining_ms = u;
        if(lab_read_u32(rec, "deny_count=", &u)) state->tx_deny_count = u;
        if(lab_read_u32(rec, "expiry_count=", &u)) state->tx_expiry_count = u;
        if(lab_read_u32(rec, "cancel_count=", &u)) state->tx_cancel_count = u;
        (void)lab_read_str(rec, "rf_owner=", state->rf_owner, sizeof(state->rf_owner));
        (void)lab_read_str(rec, "reason=", state->tx_reason, sizeof(state->tx_reason));
        state->tx_status_seen = true;
        lab_sync_caps(state, caps);
        return true;
    }

    /* 4. UTX_POWER */
    if((rec = lab_find_record(line, "UTX_POWER")) != NULL &&
       strncmp(rec, "UTX_POWER ", 10) == 0) {
        int32_t iv = 0;
        bool b = false;
        if(lab_read_i32(rec, "wifi_req_qdbm=", &iv)) state->wifi_req_qdbm = (int8_t)iv;
        if(lab_read_i32(rec, "wifi_actual_qdbm=", &iv)) state->wifi_actual_qdbm = (int8_t)iv;
        if(lab_read_bool01(rec, "wifi_applied=", &b)) state->wifi_applied = b;
        if(lab_read_i32(rec, "wifi_min_qdbm=", &iv)) state->wifi_min_qdbm = (int8_t)iv;
        if(lab_read_i32(rec, "wifi_cap_qdbm=", &iv)) state->wifi_cap_qdbm = (int8_t)iv;
        if(lab_read_i32(rec, "ble_req_dbm=", &iv)) state->ble_req_dbm = (int8_t)iv;
        if(lab_read_i32(rec, "ble_actual_dbm=", &iv)) state->ble_actual_dbm = (int8_t)iv;
        if(lab_read_bool01(rec, "ble_applied=", &b)) state->ble_applied = b;
        if(lab_read_i32(rec, "ble_min_dbm=", &iv)) state->ble_min_dbm = (int8_t)iv;
        if(lab_read_i32(rec, "ble_cap_dbm=", &iv)) state->ble_cap_dbm = (int8_t)iv;
        if(lab_read_bool01(rec, "sdr_calibrated=", &b)) state->sdr_calibrated = b;
        state->power_seen = true;
        return true;
    }

    /* 5. USTATUS */
    if((rec = lab_find_record(line, "USTATUS")) != NULL) {
        bool b = false;
        (void)lab_read_str(rec, "owner=", state->rf_owner, sizeof(state->rf_owner));
        if(lab_read_bool01(rec, "tx_armed=", &b)) state->tx_armed = b;
        if(lab_read_str(rec, "tx_scope=", state->tx_scope_name, sizeof(state->tx_scope_name))) {
            uint32_t m = 0;
            if(flippergotchi_lab_parse_scope(state->tx_scope_name, &m)) {
                state->tx_scope_mask = m;
            }
        }
        state->ustatus_seen = true;
        return true;
    }

    /* 6. UTX_ARM / UTX_DISARM / USTOP */
    if((rec = lab_find_record(line, "UTX_ARM")) != NULL) {
        FlipperGotchiLabOpResult* op = &state->last_op;
        flippergotchi_lab_op_result_reset(op);
        op->valid = true;
        snprintf(op->op, sizeof(op->op), "tx_arm");
        lab_parse_common_tail(rec, op, state);
        char sc[16] = "";
        uint32_t ms = 0;
        if(op->ok) {
            state->tx_armed = true;
            if(lab_read_str(rec, "scope=", sc, sizeof(sc))) {
                snprintf(state->tx_scope_name, sizeof(state->tx_scope_name), "%s", sc);
                uint32_t m = 0;
                if(flippergotchi_lab_parse_scope(sc, &m)) state->tx_scope_mask = m;
            }
            if(lab_read_u32(rec, "ms=", &ms)) state->tx_remaining_ms = ms;
            snprintf(op->stop_reason, sizeof(op->stop_reason), "armed");
        } else {
            snprintf(op->stop_reason, sizeof(op->stop_reason), "arm_denied");
        }
        return true;
    }

    if((rec = lab_find_record(line, "UTX_DISARM")) != NULL) {
        FlipperGotchiLabOpResult* op = &state->last_op;
        flippergotchi_lab_op_result_reset(op);
        op->valid = true;
        snprintf(op->op, sizeof(op->op), "tx_disarm");
        lab_parse_common_tail(rec, op, state);
        state->tx_armed = false;
        state->tx_scope_mask = FLIPPERGOTCHI_LAB_SCOPE_NONE;
        snprintf(state->tx_scope_name, sizeof(state->tx_scope_name), "none");
        state->tx_remaining_ms = 0;
        snprintf(op->stop_reason, sizeof(op->stop_reason), "disarmed");
        return true;
    }

    if((rec = lab_find_record(line, "USTOP")) != NULL) {
        bool b = false;
        (void)lab_read_str(rec, "rf_owner=", state->rf_owner, sizeof(state->rf_owner));
        if(lab_read_bool01(rec, "tx_armed=", &b)) state->tx_armed = b;
        return true;
    }

    if((rec = lab_find_record(line, "FGLAB")) != NULL) {
        if(strstr(rec, "DISARMED") != NULL) {
            state->tx_armed = false;
            state->tx_scope_mask = FLIPPERGOTCHI_LAB_SCOPE_NONE;
            snprintf(state->tx_scope_name, sizeof(state->tx_scope_name), "none");
            state->tx_remaining_ms = 0;
        } else if(strstr(rec, "ARMED") != NULL) {
            state->tx_armed = true;
            char sc[16] = "";
            uint32_t ms = 0;
            if(lab_read_str(rec, "SCOPE:", sc, sizeof(sc))) {
                snprintf(state->tx_scope_name, sizeof(state->tx_scope_name), "%s", sc);
                uint32_t m = 0;
                if(flippergotchi_lab_parse_scope(sc, &m)) state->tx_scope_mask = m;
            }
            if(lab_read_u32(rec, "MS:", &ms)) state->tx_remaining_ms = ms;
        }
        return true;
    }

    /* 7. UBLE_GATT_PASSKEY (ephemeral MITM PIN displayed on Flipper LCD). */
    if((rec = lab_find_record(line, "UBLE_GATT_PASSKEY")) != NULL) {
        char pin[8] = "";
        if(lab_read_str(rec, "pin=", pin, sizeof(pin)) && flippergotchi_lab_passkey_valid(pin)) {
            snprintf(state->gatt_passkey, sizeof(state->gatt_passkey), "%s", pin);
            state->gatt_passkey_seen = true;
        }
        return true;
    }

    /* 8. UWIFI_ACTIVE */
    if((rec = lab_find_record(line, "UWIFI_ACTIVE")) != NULL) {
        FlipperGotchiLabOpResult* op = &state->last_op;
        flippergotchi_lab_op_result_reset(op);
        op->valid = true;
        snprintf(op->op, sizeof(op->op), "wifi_active");
        uint32_t u = 0;
        int32_t iv = 0;
        if(lab_read_u32(rec, "channel=", &u)) op->channel = (uint8_t)u;
        if(lab_read_u32(rec, "ap_count=", &u)) op->ap_count = u;
        if(lab_read_i32(rec, "tx_pwr_qdbm=", &iv)) {
            op->wifi_pwr_qdbm = (int8_t)iv;
            op->wifi_pwr_valid = true;
            state->wifi_actual_qdbm = (int8_t)iv;
            state->wifi_applied = true;
        }
        lab_parse_common_tail(rec, op, state);
        return true;
    }

    /* 9. UWIFI_JOIN */
    if((rec = lab_find_record(line, "UWIFI_JOIN")) != NULL) {
        FlipperGotchiLabOpResult* op = &state->last_op;
        flippergotchi_lab_op_result_reset(op);
        op->valid = true;
        snprintf(op->op, sizeof(op->op), "wifi_sta");
        bool b = false;
        uint32_t u = 0;
        int32_t iv = 0;
        if(lab_read_bool01(rec, "connected=", &b)) op->connected = b;
        if(lab_read_bool01(rec, "ip_acquired=", &b)) op->ip_acquired = b;
        if(lab_read_u32(rec, "channel=", &u)) op->channel = (uint8_t)u;
        if(lab_read_i32(rec, "rssi=", &iv)) op->rssi = (int8_t)iv;
        if(lab_read_u32(rec, "rx_pkts=", &u)) op->rx_pkts = u;
        if(lab_read_u32(rec, "tx_pkts=", &u)) op->tx_pkts = u;
        if(lab_read_u32(rec, "rx_bytes=", &u)) op->rx_bytes = u;
        if(lab_read_u32(rec, "tx_bytes=", &u)) op->tx_bytes = u;
        if(lab_read_u32(rec, "crc_err=", &u)) op->crc_err = u;
        if(lab_read_bool01(rec, "integrity_ok=", &b)) op->integrity_ok = b;
        if(lab_read_i32(rec, "tx_pwr_qdbm=", &iv)) {
            op->wifi_pwr_qdbm = (int8_t)iv;
            op->wifi_pwr_valid = true;
            state->wifi_actual_qdbm = (int8_t)iv;
            state->wifi_applied = true;
        }
        lab_parse_common_tail(rec, op, state);
        return true;
    }

    /* 10. UWIFI_AP */
    if((rec = lab_find_record(line, "UWIFI_AP")) != NULL) {
        FlipperGotchiLabOpResult* op = &state->last_op;
        flippergotchi_lab_op_result_reset(op);
        op->valid = true;
        snprintf(op->op, sizeof(op->op), "wifi_ap");
        bool b = false;
        uint32_t u = 0;
        int32_t iv = 0;
        if(lab_read_u32(rec, "ch=", &u)) op->channel = (uint8_t)u;
        if(lab_read_u32(rec, "sta_joined=", &u)) op->sta_joined = u;
        if(lab_read_u32(rec, "clients_connected=", &u)) {
            op->clients_connected = u;
        } else {
            op->clients_connected = op->sta_joined;
        }
        op->connected = (op->clients_connected > 0U || op->sta_joined > 0U);
        if(lab_read_u32(rec, "rx_pkts=", &u)) op->rx_pkts = u;
        if(lab_read_u32(rec, "tx_pkts=", &u)) op->tx_pkts = u;
        if(lab_read_u32(rec, "rx_bytes=", &u)) op->rx_bytes = u;
        if(lab_read_u32(rec, "tx_bytes=", &u)) op->tx_bytes = u;
        if(lab_read_u32(rec, "crc_err=", &u)) op->crc_err = u;
        if(lab_read_bool01(rec, "integrity_ok=", &b)) op->integrity_ok = b;
        if(lab_read_i32(rec, "tx_pwr_qdbm=", &iv)) {
            op->wifi_pwr_qdbm = (int8_t)iv;
            op->wifi_pwr_valid = true;
            state->wifi_actual_qdbm = (int8_t)iv;
            state->wifi_applied = true;
        }
        lab_parse_common_tail(rec, op, state);
        return true;
    }

    /* 11. UBLE_ADV */
    if((rec = lab_find_record(line, "UBLE_ADV")) != NULL) {
        FlipperGotchiLabOpResult* op = &state->last_op;
        flippergotchi_lab_op_result_reset(op);
        op->valid = true;
        snprintf(op->op, sizeof(op->op), "ble_adv");
        int32_t iv = 0;
        if(lab_read_i32(rec, "ble_pwr_dbm=", &iv)) {
            op->ble_pwr_dbm = (int8_t)iv;
            op->ble_pwr_valid = true;
            state->ble_actual_dbm = (int8_t)iv;
            state->ble_applied = true;
        }
        lab_parse_common_tail(rec, op, state);
        return true;
    }

    /* 12. UBLE_GATT_SRV */
    if((rec = lab_find_record(line, "UBLE_GATT_SRV")) != NULL) {
        FlipperGotchiLabOpResult* op = &state->last_op;
        flippergotchi_lab_op_result_reset(op);
        op->valid = true;
        snprintf(op->op, sizeof(op->op), "ble_gatt_srv");
        bool b = false;
        uint32_t u = 0;
        int32_t iv = 0;
        if(lab_read_bool01(rec, "connected=", &b)) op->connected = b;
        if(lab_read_bool01(rec, "authenticated=", &b)) op->authenticated = b;
        (void)lab_read_str(rec, "auth_mode=", op->auth_mode, sizeof(op->auth_mode));
        if(lab_read_u32(rec, "unauth_rejects=", &u)) op->unauth_rejects = u;
        if(lab_read_u32(rec, "writes=", &u)) op->writes = u;
        if(lab_read_u32(rec, "reads=", &u)) op->reads = u;
        if(lab_read_u32(rec, "notifies=", &u)) op->notifies = u;
        if(lab_read_u32(rec, "rx_pkts=", &u)) op->rx_pkts = u;
        if(lab_read_u32(rec, "tx_pkts=", &u)) op->tx_pkts = u;
        if(lab_read_u32(rec, "rx_bytes=", &u)) op->rx_bytes = u;
        if(lab_read_u32(rec, "tx_bytes=", &u)) op->tx_bytes = u;
        if(lab_read_u32(rec, "crc_err=", &u)) op->crc_err = u;
        if(lab_read_bool01(rec, "integrity_ok=", &b)) op->integrity_ok = b;
        if(lab_read_i32(rec, "ble_pwr_dbm=", &iv)) {
            op->ble_pwr_dbm = (int8_t)iv;
            op->ble_pwr_valid = true;
            state->ble_actual_dbm = (int8_t)iv;
            state->ble_applied = true;
        }
        lab_parse_common_tail(rec, op, state);
        return true;
    }

    /* 13. UBLE_GATT_CLI */
    if((rec = lab_find_record(line, "UBLE_GATT_CLI")) != NULL) {
        FlipperGotchiLabOpResult* op = &state->last_op;
        flippergotchi_lab_op_result_reset(op);
        op->valid = true;
        snprintf(op->op, sizeof(op->op), "ble_gatt_cli");
        bool b = false;
        uint32_t u = 0;
        int32_t iv = 0;
        if(lab_read_bool01(rec, "connected=", &b)) op->connected = b;
        if(lab_read_bool01(rec, "authenticated=", &b)) op->authenticated = b;
        (void)lab_read_str(rec, "auth_mode=", op->auth_mode, sizeof(op->auth_mode));
        if(lab_read_bool01(rec, "svc=", &b)) op->svc_found = b;
        if(lab_read_bool01(rec, "chr=", &b)) op->chr_found = b;
        if(lab_read_bool01(rec, "subscribed=", &b)) op->subscribed = b;
        if(lab_read_bool01(rec, "wrote=", &b)) op->wrote = b;
        if(lab_read_bool01(rec, "notify_ok=", &b)) op->notify_ok = b;
        if(lab_read_bool01(rec, "read_ok=", &b)) op->read_ok = b;
        if(lab_read_bool01(rec, "echo_match=", &b)) op->echo_match = b;
        if(lab_read_bool01(rec, "integrity_ok=", &b)) op->integrity_ok = b;
        if(lab_read_u32(rec, "rx_bytes=", &u)) op->rx_bytes = u;
        if(lab_read_u32(rec, "tx_bytes=", &u)) op->tx_bytes = u;
        if(lab_read_i32(rec, "ble_pwr_dbm=", &iv)) {
            op->ble_pwr_dbm = (int8_t)iv;
            op->ble_pwr_valid = true;
            state->ble_actual_dbm = (int8_t)iv;
            state->ble_applied = true;
        }
        lab_parse_common_tail(rec, op, state);
        return true;
    }

    /* 14. UESPNOW */
    if((rec = lab_find_record(line, "UESPNOW")) != NULL) {
        FlipperGotchiLabOpResult* op = &state->last_op;
        flippergotchi_lab_op_result_reset(op);
        op->valid = true;
        snprintf(op->op, sizeof(op->op), "espnow");
        bool b = false;
        uint32_t u = 0;
        int32_t iv = 0;
        if(lab_read_bool01(rec, "peer_bound=", &b)) op->peer_bound = b;
        if(lab_read_bool01(rec, "encrypted=", &b)) op->encrypted = b;
        if(lab_read_u32(rec, "ch=", &u)) op->channel = (uint8_t)u;
        if(lab_read_u32(rec, "sent=", &u)) op->sent = u;
        if(lab_read_u32(rec, "req=", &u)) op->req = u;
        if(lab_read_u32(rec, "send_acked=", &u)) op->send_acked = u;
        if(lab_read_u32(rec, "rx_pkts=", &u)) op->rx_pkts = u;
        if(lab_read_u32(rec, "acks_ok=", &u)) op->acks_ok = u;
        if(lab_read_u32(rec, "rx_bytes=", &u)) op->rx_bytes = u;
        if(lab_read_u32(rec, "tx_bytes=", &u)) op->tx_bytes = u;
        if(lab_read_u32(rec, "crc_err=", &u)) op->crc_err = u;
        if(lab_read_u32(rec, "auth_err=", &u)) op->auth_err = u;
        if(lab_read_bool01(rec, "integrity_ok=", &b)) op->integrity_ok = b;
        op->authenticated = op->peer_bound && op->encrypted && (op->auth_err == 0U);
        op->connected = op->peer_bound && (op->acks_ok > 0U || op->rx_pkts > 0U);
        if(lab_read_i32(rec, "tx_pwr_qdbm=", &iv)) {
            op->wifi_pwr_qdbm = (int8_t)iv;
            op->wifi_pwr_valid = true;
            state->wifi_actual_qdbm = (int8_t)iv;
            state->wifi_applied = true;
        }
        lab_parse_common_tail(rec, op, state);
        return true;
    }

    /* 15. UERR */
    if((rec = lab_find_record(line, "UERR")) != NULL) {
        (void)lab_read_str(rec, "code=", state->uerr_code, sizeof(state->uerr_code));
        (void)lab_read_str(rec, "msg=", state->uerr_msg, sizeof(state->uerr_msg));
        state->uerr_seen = true;
        return true;
    }

    return false;
}

bool flippergotchi_lab_command_is_admitted(const char* line) {
    if(!line) return false;
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    return true;
#else
    const char* s = lab_skip_ws(line);
    if(s[0] == '\0') return true;

    /* Reject legacy intrusive / credential / injection / spam commands. */
    if(lab_istarts_with_word(s, "attack")) return false;
    if(lab_istarts_with_word(s, "sniffpmkid")) return false;
    if(lab_istarts_with_word(s, "sniffeapol")) return false;
    if(lab_istarts_with_word(s, "evilportal")) return false;
    if(lab_istarts_with_word(s, "portal")) return false;
    if(lab_istarts_with_word(s, "rickroll")) return false;
    if(lab_istarts_with_word(s, "clearlist")) return false;
    if(lab_istarts_with_word(s, "add")) return false;

    /* Reject uncontrolled experimental SDR TX commands. */
    if(lab_istarts_with_word(s, "USDR_TX")) return false;
    if(lab_istarts_with_word(s, "fgsdr")) {
        const char* rest = lab_skip_ws(s + 5);
        if(lab_istarts_with_word(rest, "tx")) return false;
    }

    /* Reject auto-arm or SDR-TX / all-scope arming in public release. */
    if(lab_istarts_with_word(s, "fglab")) {
        const char* rest = lab_skip_ws(s + 5);
        if(lab_istarts_with_word(rest, "auto")) return false;
        if(lab_istarts_with_word(rest, "arm")) {
            if(strstr(rest, "sdr_tx") != NULL) return false;
            if(strstr(rest, " all") != NULL) return false;
        }
    }
    if(lab_istarts_with_word(s, "UTX_ARM")) {
        if(strstr(s, "auto=1") != NULL) return false;
        if(strstr(s, "scope=sdr_tx") != NULL) return false;
        if(strstr(s, "scope=all") != NULL) return false;
        if(strstr(s, "confirm=1") == NULL) return false;
    }

    return true;
#endif
}

void flippergotchi_lab_redact_command(const char* line, char* out, size_t out_size) {
    if(!out || out_size == 0) return;
    out[0] = '\0';
    if(!line) return;

    static const char* const kv_secret_keys[] = {
        "pass=",
        "key=",
        "pmk=",
        "lmk=",
        "passkey=",
        "-p=",
    };

    const char* p = line;
    while(*p != '\0') {
        bool at_boundary = (p == line) || (p[-1] == ' ' || p[-1] == '\t');
        if(at_boundary) {
            /* Check key=secret forms (pass=, key=, pmk=, lmk=, passkey=, -p=). */
            bool matched_kv = false;
            for(size_t i = 0; i < sizeof(kv_secret_keys) / sizeof(kv_secret_keys[0]); i++) {
                const char* key = kv_secret_keys[i];
                size_t klen = strlen(key);
                bool eq = true;
                for(size_t j = 0; j < klen; j++) {
                    if(p[j] == '\0' || lab_ascii_lower(p[j]) != lab_ascii_lower(key[j])) {
                        eq = false;
                        break;
                    }
                }
                if(!eq) continue;

                lab_str_append(out, out_size, key);
                lab_str_append(out, out_size, "<redacted>");
                p += klen;
                if(*p == '"' || *p == '\'') {
                    char q = *p++;
                    while(*p != '\0' && *p != q) p++;
                    if(*p == q) p++;
                } else {
                    while(*p != '\0' && *p != ' ' && *p != '\t') p++;
                }
                matched_kv = true;
                break;
            }
            if(matched_kv) continue;

            /* Check Marauder "-p <value>" form (without matching "-ping"). */
            if(p[0] == '-' && (p[1] == 'p' || p[1] == 'P') &&
               (p[2] == ' ' || p[2] == '\t' || p[2] == '\0')) {
                lab_str_append(out, out_size, "-p <redacted>");
                p += 2;
                while(*p == ' ' || *p == '\t') p++;
                if(*p == '"' || *p == '\'') {
                    char q = *p++;
                    while(*p != '\0' && *p != q) p++;
                    if(*p == q) p++;
                } else {
                    while(*p != '\0' && *p != ' ' && *p != '\t') p++;
                }
                continue;
            }
        }

        size_t used = strlen(out);
        if(used + 1U < out_size) {
            out[used] = *p;
            out[used + 1U] = '\0';
        }
        p++;
    }
}

bool flippergotchi_lab_check_backend_admission(
    FlipperGotchiActionKind action,
    const FlipperGotchiCapabilityState* caps,
    const FlipperGotchiLabState* lab,
    uint32_t requested_arm_scope,
    char* reason,
    size_t reason_size) {
    if(!flippergotchi_action_is_admitted(action)) {
        lab_set_reason(reason, reason_size, "Excluded in release");
        return false;
    }

    if(!lab || (!lab->fgcap_seen && !lab->uinfo_seen && (!caps || !caps->seen))) {
        lab_set_reason(reason, reason_size, "No S3 backend response");
        return false;
    }

    /* Fail-closed on RX-only profile or missing compiled Lab TX support. */
    if(lab->profile == FlipperGotchiBackendProfileRxOnly || lab->rx_only ||
       (caps && caps->rx_only)) {
        lab_set_reason(reason, reason_size, "RX-only: TX unsupported");
        return false;
    }

    if(lab->profile == FlipperGotchiBackendProfileUnknown) {
        lab_set_reason(reason, reason_size, "Unsupported backend");
        return false;
    }

    if(!lab->lab_tx_enabled || (caps && !caps->lab_tx)) {
        lab_set_reason(reason, reason_size, "Backend Lab TX disabled");
        return false;
    }

    if(action == FlipperGotchiActionKindLabTxArm) {
#if FLIPPERGOTCHI_PUBLIC_RELEASE
        if(requested_arm_scope == FLIPPERGOTCHI_LAB_SCOPE_NONE ||
           (requested_arm_scope & FLIPPERGOTCHI_LAB_SCOPE_SDR_TX) != 0U ||
           (requested_arm_scope & ~FLIPPERGOTCHI_LAB_SCOPE_STD_ALL) != 0U) {
            lab_set_reason(reason, reason_size, "Scope denied in release");
            return false;
        }
#else
        if(requested_arm_scope == FLIPPERGOTCHI_LAB_SCOPE_NONE ||
           (requested_arm_scope & ~FLIPPERGOTCHI_LAB_SCOPE_ALL) != 0U) {
            lab_set_reason(reason, reason_size, "Invalid arm scope");
            return false;
        }
#endif
        lab_set_reason(reason, reason_size, "ready");
        return true;
    }

    if(action == FlipperGotchiActionKindLabTxStatus ||
       action == FlipperGotchiActionKindLabTxDisarm) {
        lab_set_reason(reason, reason_size, "ready");
        return true;
    }

    /* Per-service compiled capability checks. */
    const FlipperGotchiActionDescriptor* desc = flippergotchi_action_descriptor(action);
    if(caps && !flippergotchi_capability_state_supports(caps, desc->capability_flags)) {
        if((desc->capability_flags & FlipperGotchiActionCapBleGatt) && !caps->ble_gatt) {
            lab_set_reason(reason, reason_size, "BLE GATT unsupported");
        } else if((desc->capability_flags & FlipperGotchiActionCapBle) && !caps->ble) {
            lab_set_reason(reason, reason_size, "BLE unsupported");
        } else if((desc->capability_flags & FlipperGotchiActionCapWifiSoftAp) &&
                  !caps->wifi_softap) {
            lab_set_reason(reason, reason_size, "SoftAP unsupported");
        } else if((desc->capability_flags & FlipperGotchiActionCapEspNow) && !caps->espnow) {
            lab_set_reason(reason, reason_size, "ESP-NOW unsupported");
        } else {
            lab_set_reason(reason, reason_size, "Backend cap missing");
        }
        return false;
    }

    /* Fail-closed low-power policy sanity when UTX_POWER was observed. */
    if(lab->power_seen) {
        if(lab->wifi_req_qdbm < lab->wifi_min_qdbm || lab->wifi_req_qdbm > lab->wifi_cap_qdbm ||
           lab->ble_req_dbm < lab->ble_min_dbm || lab->ble_req_dbm > lab->ble_cap_dbm) {
            lab_set_reason(reason, reason_size, "Power policy out of cap");
            return false;
        }
    }

    /* Fail-closed explicit authorization check (never auto-arm). */
    uint32_t req_scope = flippergotchi_lab_required_scope_for_action(action);
    if(req_scope != FLIPPERGOTCHI_LAB_SCOPE_NONE) {
        if(!lab->tx_armed) {
            lab_set_reason(reason, reason_size, "Disarmed: run LabArm");
            return false;
        }
        if(lab->tx_status_seen && (lab->tx_scope_mask & req_scope) != req_scope) {
            lab_set_reason(reason, reason_size, "Wrong TX arm scope");
            return false;
        }
    }

    lab_set_reason(reason, reason_size, "ready");
    return true;
}

bool flippergotchi_lab_token_safe(const char* text, size_t min_len, size_t max_len) {
    if(!text) return false;
    size_t len = strlen(text);
    if(len < min_len || len > max_len) return false;
    for(size_t i = 0; i < len; i++) {
        unsigned char c = (unsigned char)text[i];
        if(c <= 0x20U || c > 0x7EU || c == '"' || c == '\'' || c == ';') {
            return false;
        }
    }
    return true;
}

bool flippergotchi_lab_mac_valid(const char* mac, bool require_unicast) {
    if(!mac || strlen(mac) != 17U) return false;
    unsigned int b[6] = {0};
    for(size_t i = 0; i < 17U; i++) {
        bool colon = (i == 2U || i == 5U || i == 8U || i == 11U || i == 14U);
        char c = mac[i];
        bool hex = ((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'));
        if(colon && c != ':') return false;
        if(!colon && !hex) return false;
    }
    if(sscanf(mac, "%2x:%2x:%2x:%2x:%2x:%2x", &b[0], &b[1], &b[2], &b[3], &b[4], &b[5]) != 6) {
        return false;
    }
    bool all_zero = true;
    bool all_ff = true;
    for(size_t i = 0; i < 6U; i++) {
        if(b[i] != 0x00U) all_zero = false;
        if(b[i] != 0xFFU) all_ff = false;
    }
    if(all_zero || all_ff) return false;
    if(require_unicast && (b[0] & 0x01U) != 0U) return false;
    return true;
}

bool flippergotchi_lab_ipv4_valid(const char* ip) {
    if(!ip || ip[0] == '\0') return false;
    unsigned int a = 0, b = 0, c = 0, d = 0;
    char extra = '\0';
    if(sscanf(ip, "%u.%u.%u.%u%c", &a, &b, &c, &d, &extra) != 4) return false;
    return a <= 255U && b <= 255U && c <= 255U && d <= 255U;
}

bool flippergotchi_lab_passkey_valid(const char* pin) {
    if(!pin || strlen(pin) != 6U) return false;
    for(size_t i = 0; i < 6U; i++) {
        if(pin[i] < '0' || pin[i] > '9') return false;
    }
    return true;
}

bool flippergotchi_lab_build_arm_cmd(
    char* out,
    size_t out_size,
    uint32_t scope_mask,
    uint32_t duration_ms) {
    if(!out || out_size == 0) return false;
    if(duration_ms < FLIPPERGOTCHI_LAB_ARM_MIN_MS || duration_ms > FLIPPERGOTCHI_LAB_ARM_MAX_MS) {
        return false;
    }
#if FLIPPERGOTCHI_PUBLIC_RELEASE
    if(scope_mask == FLIPPERGOTCHI_LAB_SCOPE_NONE ||
       (scope_mask & FLIPPERGOTCHI_LAB_SCOPE_SDR_TX) != 0U ||
       (scope_mask & ~FLIPPERGOTCHI_LAB_SCOPE_STD_ALL) != 0U) {
        return false;
    }
#else
    if(scope_mask == FLIPPERGOTCHI_LAB_SCOPE_NONE ||
       (scope_mask & ~FLIPPERGOTCHI_LAB_SCOPE_ALL) != 0U) {
        return false;
    }
#endif
    const char* sc = flippergotchi_lab_scope_name(scope_mask);
    if(lab_ieq(sc, "none") || lab_ieq(sc, "mixed")) return false;
    int n = snprintf(
        out, out_size, "UTX_ARM confirm=1 scope=%s ms=%lu", sc, (unsigned long)duration_ms);
    return n > 0 && (size_t)n < out_size && flippergotchi_lab_command_is_admitted(out);
}

bool flippergotchi_lab_build_disarm_cmd(char* out, size_t out_size) {
    if(!out || out_size == 0) return false;
    int n = snprintf(out, out_size, "UTX_DISARM");
    return n > 0 && (size_t)n < out_size;
}

bool flippergotchi_lab_build_wifi_active_cmd(char* out, size_t out_size, uint8_t channel) {
    if(!out || out_size == 0 || channel > 14U) return false;
    int n = snprintf(out, out_size, "UWIFI_ACTIVE channel=%u", (unsigned int)channel);
    return n > 0 && (size_t)n < out_size;
}

bool flippergotchi_lab_build_wifi_join_cmd(
    char* out,
    size_t out_size,
    const char* ssid,
    const char* pass,
    uint32_t duration_ms,
    const char* peer_ip,
    uint16_t port,
    uint8_t count,
    bool use_tcp) {
    if(!out || out_size == 0) return false;
    if(!flippergotchi_lab_token_safe(ssid, 1U, 32U)) return false;
    if(pass && pass[0] != '\0' && !flippergotchi_lab_token_safe(pass, 1U, 64U)) return false;
    if(duration_ms < 1000U || duration_ms > 30000U) return false;

    int n = 0;
    if(pass && pass[0] != '\0') {
        n = snprintf(
            out, out_size, "UWIFI_JOIN ssid=%s pass=%s ms=%lu", ssid, pass, (unsigned long)duration_ms);
    } else {
        n = snprintf(out, out_size, "UWIFI_JOIN ssid=%s ms=%lu", ssid, (unsigned long)duration_ms);
    }
    if(n <= 0 || (size_t)n >= out_size) return false;

    if(peer_ip && peer_ip[0] != '\0') {
        if(!flippergotchi_lab_ipv4_valid(peer_ip)) return false;
        uint16_t p = (port >= 1024U) ? port : FLIPPERGOTCHI_LAB_DEFAULT_PORT;
        uint8_t c = (count >= 1U && count <= 10U) ? count : 3U;
        char extra[64];
        snprintf(
            extra,
            sizeof(extra),
            " peer_ip=%s port=%u count=%u proto=%s",
            peer_ip,
            (unsigned int)p,
            (unsigned int)c,
            use_tcp ? "tcp" : "udp");
        if(strlen(out) + strlen(extra) >= out_size) return false;
        lab_str_append(out, out_size, extra);
    }
    return flippergotchi_lab_command_is_admitted(out);
}

bool flippergotchi_lab_build_wifi_ap_cmd(
    char* out,
    size_t out_size,
    const char* ssid,
    const char* pass,
    uint8_t channel,
    uint32_t duration_ms,
    uint16_t port) {
    if(!out || out_size == 0) return false;
    if(!flippergotchi_lab_token_safe(ssid, 1U, 32U)) return false;
    if(!flippergotchi_lab_token_safe(pass, 8U, 32U)) return false;
    if(channel < 1U || channel > 13U) return false;
    if(duration_ms < 1000U || duration_ms > 30000U) return false;
    uint16_t p = (port >= 1024U) ? port : FLIPPERGOTCHI_LAB_DEFAULT_PORT;
    int n = snprintf(
        out,
        out_size,
        "UWIFI_AP ssid=%s pass=%s ch=%u ms=%lu port=%u",
        ssid,
        pass,
        (unsigned int)channel,
        (unsigned long)duration_ms,
        (unsigned int)p);
    return n > 0 && (size_t)n < out_size && flippergotchi_lab_command_is_admitted(out);
}

bool flippergotchi_lab_build_ble_adv_cmd(char* out, size_t out_size, uint32_t duration_ms) {
    if(!out || out_size == 0) return false;
    if(duration_ms < 100U || duration_ms > 5000U) return false;
    int n = snprintf(out, out_size, "UBLE_ADV ms=%lu", (unsigned long)duration_ms);
    return n > 0 && (size_t)n < out_size && flippergotchi_lab_command_is_admitted(out);
}

bool flippergotchi_lab_build_ble_gatt_srv_cmd(
    char* out,
    size_t out_size,
    uint32_t duration_ms,
    bool mitm_auth,
    const char* passkey) {
    if(!out || out_size == 0) return false;
    if(duration_ms < 1000U || duration_ms > 30000U) return false;
    int n = snprintf(
        out,
        out_size,
        "UBLE_GATT_SRV ms=%lu auth=%s",
        (unsigned long)duration_ms,
        mitm_auth ? "mitm" : "enc");
    if(n <= 0 || (size_t)n >= out_size) return false;
    if(mitm_auth && passkey && passkey[0] != '\0') {
        if(!flippergotchi_lab_passkey_valid(passkey)) return false;
        char extra[24];
        snprintf(extra, sizeof(extra), " passkey=%s", passkey);
        if(strlen(out) + strlen(extra) >= out_size) return false;
        lab_str_append(out, out_size, extra);
    }
    return flippergotchi_lab_command_is_admitted(out);
}

bool flippergotchi_lab_build_ble_gatt_cli_cmd(
    char* out,
    size_t out_size,
    const char* peer_mac,
    uint8_t addr_type,
    uint32_t duration_ms,
    const char* msg,
    bool mitm_auth,
    const char* passkey) {
    if(!out || out_size == 0) return false;
    if(!flippergotchi_lab_mac_valid(peer_mac, false)) return false;
    if(addr_type > 1U) return false;
    if(duration_ms < 1000U || duration_ms > 15000U) return false;
    const char* payload = (msg && msg[0] != '\0') ? msg : "fg-lab-ping";
    if(!flippergotchi_lab_token_safe(payload, 1U, 24U)) return false;

    int n = snprintf(
        out,
        out_size,
        "UBLE_GATT_CLI addr=%s addr_type=%u ms=%lu msg=%s auth=%s",
        peer_mac,
        (unsigned int)addr_type,
        (unsigned long)duration_ms,
        payload,
        mitm_auth ? "mitm" : "enc");
    if(n <= 0 || (size_t)n >= out_size) return false;
    if(mitm_auth && passkey && passkey[0] != '\0') {
        if(!flippergotchi_lab_passkey_valid(passkey)) return false;
        char extra[24];
        snprintf(extra, sizeof(extra), " passkey=%s", passkey);
        if(strlen(out) + strlen(extra) >= out_size) return false;
        lab_str_append(out, out_size, extra);
    }
    return flippergotchi_lab_command_is_admitted(out);
}

bool flippergotchi_lab_build_espnow_cmd(
    char* out,
    size_t out_size,
    uint8_t channel,
    uint8_t count,
    bool listen_mode,
    const char* peer_mac,
    const char* key,
    uint32_t duration_ms,
    const char* msg) {
    if(!out || out_size == 0) return false;
    if(channel < 1U || channel > 13U) return false;
    if(count < 1U || count > 10U) return false;
    if(duration_ms < 500U || duration_ms > 30000U) return false;
    /* Explicitly gated: require unicast owned peer MAC + 8..32 char auth key. */
    if(!flippergotchi_lab_mac_valid(peer_mac, true)) return false;
    if(!flippergotchi_lab_token_safe(key, 8U, 32U)) return false;
    const char* payload = (msg && msg[0] != '\0') ? msg : "FG-LAB-EN";
    if(!flippergotchi_lab_token_safe(payload, 1U, 32U)) return false;

    int n = snprintf(
        out,
        out_size,
        "UESPNOW ch=%u count=%u msg=%s mode=%s peer=%s key=%s ms=%lu",
        (unsigned int)channel,
        (unsigned int)count,
        payload,
        listen_mode ? "listen" : "ping",
        peer_mac,
        key,
        (unsigned long)duration_ms);
    return n > 0 && (size_t)n < out_size && flippergotchi_lab_command_is_admitted(out);
}
