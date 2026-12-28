#include "lab_radio.h"

#include "app_config.h"

#include <stddef.h>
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
        if(lead_ok) return p + klen;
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

static bool lab_read_num(
    const char* rec,
    const char* key_with_sep,
    bool is_signed,
    uint32_t* out) {
    if(!out) return false;
    const char* v = lab_find_kv_value(rec, key_with_sep);
    if(!v || *v == '\0') return false;
    char* end = NULL;
    uint32_t val = is_signed ? (uint32_t)(int32_t)strtol(v, &end, 10) : (uint32_t)strtoul(v, &end, 0);
    if(end == v) return false;
    if(*end != '\0' && *end != ' ' && *end != '\t' && *end != '\r' && *end != '\n') return false;
    *out = val;
    return true;
}

static bool lab_read_u32(const char* rec, const char* key_with_sep, uint32_t* out) {
    return lab_read_num(rec, key_with_sep, false, out);
}

static bool lab_read_i32(const char* rec, const char* key_with_sep, int32_t* out) {
    uint32_t raw = 0;
    if(!lab_read_num(rec, key_with_sep, true, &raw)) return false;
    if(out) *out = (int32_t)raw;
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
    strlcpy(reason, text ? text : "", reason_size);
}

static void lab_str_append(char* dst, size_t dst_size, const char* src) {
    if(!dst || dst_size == 0 || !src) return;
    size_t used = strlen(dst);
    if(used >= dst_size - 1U) return;
    strlcpy(dst + used, src, dst_size - used);
}

void flippergotchi_lab_op_result_reset(FlipperGotchiLabOpResult* op) {
    if(!op) return;
    memset(op, 0, sizeof(*op));
}

void flippergotchi_lab_state_reset(FlipperGotchiLabState* state) {
    if(!state) return;
    memset(state, 0, sizeof(*state));
    state->profile = FlipperGotchiBackendProfileUnknown;
    strlcpy(state->tx_scope_name, "none", sizeof(state->tx_scope_name));
    strlcpy(state->rf_owner, "UNKNOWN", sizeof(state->rf_owner));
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

typedef struct {
    uint8_t mask;
    const char* name;
} LabScopeEntry;

static const LabScopeEntry lab_scopes[] = {
    {FLIPPERGOTCHI_LAB_SCOPE_NONE, "none"},
    {FLIPPERGOTCHI_LAB_SCOPE_WIFI_SCAN, "wifi_scan"},
    {FLIPPERGOTCHI_LAB_SCOPE_WIFI_STA, "wifi_sta"},
    {FLIPPERGOTCHI_LAB_SCOPE_BLE_ADV, "ble_adv"},
    {FLIPPERGOTCHI_LAB_SCOPE_SDR_TX, "sdr_tx"},
    {FLIPPERGOTCHI_LAB_SCOPE_BLE_GATT, "ble_gatt"},
    {FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP, "wifi_ap"},
    {FLIPPERGOTCHI_LAB_SCOPE_ESPNOW, "espnow"},
    {FLIPPERGOTCHI_LAB_SCOPE_STD_ALL, "std_all"},
    {FLIPPERGOTCHI_LAB_SCOPE_ALL, "all"},
};

static const uint8_t lab_selectable_scopes[] = {
    FLIPPERGOTCHI_LAB_SCOPE_STD_ALL,
    FLIPPERGOTCHI_LAB_SCOPE_WIFI_SCAN,
    FLIPPERGOTCHI_LAB_SCOPE_WIFI_STA,
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP,
#endif
    FLIPPERGOTCHI_LAB_SCOPE_BLE_ADV,
    FLIPPERGOTCHI_LAB_SCOPE_BLE_GATT,
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
    FLIPPERGOTCHI_LAB_SCOPE_ESPNOW,
#endif
};

size_t flippergotchi_lab_selectable_scope_count(void) {
    return COUNT_OF(lab_selectable_scopes);
}

uint32_t flippergotchi_lab_selectable_scope_mask(size_t index) {
    if(index >= COUNT_OF(lab_selectable_scopes)) return FLIPPERGOTCHI_LAB_SCOPE_STD_ALL;
    return lab_selectable_scopes[index];
}

const char* flippergotchi_lab_scope_name(uint32_t scope_mask) {
    for(size_t i = 0; i < COUNT_OF(lab_scopes); i++) {
        if(lab_scopes[i].mask == scope_mask) return lab_scopes[i].name;
    }
    return "mixed";
}

bool flippergotchi_lab_parse_scope(const char* name, uint32_t* out_mask) {
    if(!name || !out_mask) return false;
    for(size_t i = 0; i < COUNT_OF(lab_scopes); i++) {
        if(strcmp(name, lab_scopes[i].name) == 0) {
            *out_mask = lab_scopes[i].mask;
            return true;
        }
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

/* Compact table-driven KV parser: replaces 110+ repetitive if(lab_read_*) blocks
   with 8-byte descriptors, saving >4 KB of .text while preserving exact semantics. */
typedef enum {
    LabKvBool = 0,
    LabKvU8,
    LabKvI8,
    LabKvU32,
    LabKvI32,
    LabKvStr,
} LabKvType;

typedef struct {
    const char* key;
    uint16_t offset;
    uint8_t type;
    uint8_t size;
} LabKvField;

#define KV_BOOL(T, f, k) {k, (uint16_t)offsetof(T, f), LabKvBool, 0}
#define KV_U8(T, f, k)   {k, (uint16_t)offsetof(T, f), LabKvU8, 0}
#define KV_I8(T, f, k)   {k, (uint16_t)offsetof(T, f), LabKvI8, 0}
#define KV_U32(T, f, k)  {k, (uint16_t)offsetof(T, f), LabKvU32, 0}
#define KV_I32(T, f, k)  {k, (uint16_t)offsetof(T, f), LabKvI32, 0}
#define KV_STR(T, f, k)  {k, (uint16_t)offsetof(T, f), LabKvStr, (uint8_t)sizeof(((T*)0)->f)}

static bool lab_apply_kv_table(
    const char* rec,
    void* base,
    const LabKvField* fields,
    size_t count) {
    bool any = false;
    uint8_t* dst = base;
    for(size_t i = 0; i < count; i++) {
        const LabKvField* f = &fields[i];
        uint8_t* p = dst + f->offset;
        if(f->type == LabKvBool) {
            bool b = false;
            if(lab_read_bool01(rec, f->key, &b)) {
                memcpy(p, &b, sizeof(b));
                any = true;
            }
        } else if(f->type == LabKvU8 || f->type == LabKvU32) {
            uint32_t u = 0;
            if(lab_read_u32(rec, f->key, &u)) {
                if(f->type == LabKvU8) {
                    uint8_t v8 = (uint8_t)u;
                    memcpy(p, &v8, sizeof(v8));
                } else {
                    memcpy(p, &u, sizeof(u));
                }
                any = true;
            }
        } else if(f->type == LabKvI8 || f->type == LabKvI32) {
            int32_t iv = 0;
            if(lab_read_i32(rec, f->key, &iv)) {
                if(f->type == LabKvI8) {
                    int8_t s8 = (int8_t)iv;
                    memcpy(p, &s8, sizeof(s8));
                } else {
                    memcpy(p, &iv, sizeof(iv));
                }
                any = true;
            }
        } else if(f->type == LabKvStr) {
            if(lab_read_str(rec, f->key, (char*)p, f->size)) {
                any = true;
            }
        }
    }
    return any;
}

static FlipperGotchiLabOpResult* lab_op_begin(FlipperGotchiLabState* state, const char* op_name) {
    FlipperGotchiLabOpResult* op = &state->last_op;
    flippergotchi_lab_op_result_reset(op);
    op->valid = true;
    strlcpy(op->op, op_name, sizeof(op->op));
    return op;
}

static void lab_parse_common_tail(
    const char* rec,
    FlipperGotchiLabOpResult* op,
    FlipperGotchiLabState* state) {
    static const LabKvField tail_fields[] = {
        KV_BOOL(FlipperGotchiLabOpResult, ok, "ok="),
        KV_BOOL(FlipperGotchiLabOpResult, guard_ok, "guard_ok="),
        KV_I32(FlipperGotchiLabOpResult, err, "err="),
        KV_STR(FlipperGotchiLabOpResult, step, "step="),
        KV_STR(FlipperGotchiLabOpResult, stop_reason, "stop_reason="),
    };
    lab_apply_kv_table(rec, op, tail_fields, COUNT_OF(tail_fields));
    if(lab_read_str(rec, "rf_owner=", op->rf_owner, sizeof(op->rf_owner))) {
        strlcpy(state->rf_owner, op->rf_owner, sizeof(state->rf_owner));
    }
    bool b = false;
    if(lab_read_bool01(rec, "tx_armed=", &b)) {
        op->tx_armed = b;
        state->tx_armed = b;
    }
    int32_t iv = 0;
    if(lab_read_i32(rec, "tx_pwr_qdbm=", &iv)) {
        op->wifi_pwr_qdbm = (int8_t)iv;
        op->wifi_pwr_valid = true;
        state->wifi_actual_qdbm = (int8_t)iv;
        state->wifi_applied = true;
    }
    if(lab_read_i32(rec, "ble_pwr_dbm=", &iv)) {
        op->ble_pwr_dbm = (int8_t)iv;
        op->ble_pwr_valid = true;
        state->ble_actual_dbm = (int8_t)iv;
        state->ble_applied = true;
    }
}

static void lab_set_scope_from_str(FlipperGotchiLabState* state, const char* sc) {
    strlcpy(state->tx_scope_name, sc, sizeof(state->tx_scope_name));
    uint32_t m = 0;
    if(flippergotchi_lab_parse_scope(sc, &m)) {
        state->tx_scope_mask = m;
    }
}

static void lab_clear_armed_state(FlipperGotchiLabState* state) {
    state->tx_armed = false;
    state->tx_scope_mask = FLIPPERGOTCHI_LAB_SCOPE_NONE;
    strlcpy(state->tx_scope_name, "none", sizeof(state->tx_scope_name));
    state->tx_remaining_ms = 0;
}

bool flippergotchi_lab_parse_line(
    const char* line,
    FlipperGotchiLabState* state,
    FlipperGotchiCapabilityState* caps) {
    if(!line || !state) return false;

    const char* rec = NULL;

    /* 1. FGCAP (RC1-1 unified capability line). */
    if((rec = lab_find_record(line, "FGCAP")) != NULL) {
        static const LabKvField fgcap_fields[] = {
            KV_BOOL(FlipperGotchiLabState, ble_enabled, "BLE:"),
            KV_BOOL(FlipperGotchiLabState, lab_tx_enabled, "LAB_TX:"),
            KV_BOOL(FlipperGotchiLabState, tx_armed, "TX_ARMED:"),
            KV_BOOL(FlipperGotchiLabState, gatt_enabled, "GATT:"),
            KV_BOOL(FlipperGotchiLabState, wifi_ap_enabled, "WIFI_AP:"),
            KV_BOOL(FlipperGotchiLabState, espnow_enabled, "ESPNOW:"),
            KV_BOOL(FlipperGotchiLabState, sdr_tx_enabled, "SDR_TX:"),
        };
        char prof[24] = "";
        bool parsed_rc1 = false;
        if(lab_read_str(rec, "PROFILE:", prof, sizeof(prof))) {
            state->profile = lab_parse_profile(prof);
            state->rx_only = (state->profile == FlipperGotchiBackendProfileRxOnly);
            parsed_rc1 = true;
        }
        if(lab_apply_kv_table(rec, state, fgcap_fields, COUNT_OF(fgcap_fields))) {
            parsed_rc1 = true;
        }
        if(!state->lab_tx_enabled && state->profile == FlipperGotchiBackendProfileRxOnly) {
            state->rx_only = true;
        }
        state->fgcap_seen = true;
        if(parsed_rc1) lab_sync_caps(state, caps);
        return true;
    }

    /* 2. UINFO */
    if((rec = lab_find_record(line, "UINFO")) != NULL) {
        static const LabKvField uinfo_fields[] = {
            KV_STR(FlipperGotchiLabState, fw_version, "fw="),
            KV_BOOL(FlipperGotchiLabState, rx_only, "rx_only="),
            KV_BOOL(FlipperGotchiLabState, lab_tx_enabled, "lab_tx="),
            KV_BOOL(FlipperGotchiLabState, sdr_tx_enabled, "sdr_tx="),
            KV_BOOL(FlipperGotchiLabState, auto_tx_enabled, "auto_tx="),
            KV_BOOL(FlipperGotchiLabState, ble_enabled, "ble="),
        };
        char prof[24] = "";
        if(lab_read_str(rec, "profile=", prof, sizeof(prof))) {
            state->profile = lab_parse_profile(prof);
        }
        lab_apply_kv_table(rec, state, uinfo_fields, COUNT_OF(uinfo_fields));
        bool b = false;
        if(lab_read_bool01(rec, "gatt=", &b)) {
            state->gatt_enabled = b;
        } else if(!state->rx_only && state->lab_tx_enabled && state->ble_enabled) {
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
        static const LabKvField tx_status_fields[] = {
            KV_BOOL(FlipperGotchiLabState, sdr_tx_enabled, "sdr_tx_enabled="),
            KV_BOOL(FlipperGotchiLabState, gatt_enabled, "gatt_enabled="),
            KV_BOOL(FlipperGotchiLabState, tx_armed, "armed="),
            KV_BOOL(FlipperGotchiLabState, tx_auto_arm, "auto_arm="),
            KV_U32(FlipperGotchiLabState, tx_remaining_ms, "remaining_ms="),
            KV_U32(FlipperGotchiLabState, tx_deny_count, "deny_count="),
            KV_U32(FlipperGotchiLabState, tx_expiry_count, "expiry_count="),
            KV_U32(FlipperGotchiLabState, tx_cancel_count, "cancel_count="),
            KV_STR(FlipperGotchiLabState, rf_owner, "rf_owner="),
            KV_STR(FlipperGotchiLabState, tx_reason, "reason="),
        };
        bool b = false;
        if(lab_read_bool01(rec, "build_enabled=", &b)) {
            state->tx_build_enabled = b;
            state->lab_tx_enabled = (!state->rx_only) && b;
        }
        lab_apply_kv_table(rec, state, tx_status_fields, COUNT_OF(tx_status_fields));
        char sc[16] = "";
        if(lab_read_str(rec, "scope=", sc, sizeof(sc))) {
            lab_set_scope_from_str(state, sc);
        }
        uint32_t u = 0;
        if(lab_read_u32(rec, "scope_mask=", &u)) state->tx_scope_mask = u;
        state->tx_status_seen = true;
        lab_sync_caps(state, caps);
        return true;
    }

    /* 4. UTX_POWER */
    if((rec = lab_find_record(line, "UTX_POWER")) != NULL &&
       strncmp(rec, "UTX_POWER ", 10) == 0) {
        static const LabKvField power_fields[] = {
            KV_I8(FlipperGotchiLabState, wifi_req_qdbm, "wifi_req_qdbm="),
            KV_I8(FlipperGotchiLabState, wifi_actual_qdbm, "wifi_actual_qdbm="),
            KV_BOOL(FlipperGotchiLabState, wifi_applied, "wifi_applied="),
            KV_I8(FlipperGotchiLabState, wifi_min_qdbm, "wifi_min_qdbm="),
            KV_I8(FlipperGotchiLabState, wifi_cap_qdbm, "wifi_cap_qdbm="),
            KV_I8(FlipperGotchiLabState, ble_req_dbm, "ble_req_dbm="),
            KV_I8(FlipperGotchiLabState, ble_actual_dbm, "ble_actual_dbm="),
            KV_BOOL(FlipperGotchiLabState, ble_applied, "ble_applied="),
            KV_I8(FlipperGotchiLabState, ble_min_dbm, "ble_min_dbm="),
            KV_I8(FlipperGotchiLabState, ble_cap_dbm, "ble_cap_dbm="),
            KV_BOOL(FlipperGotchiLabState, sdr_calibrated, "sdr_calibrated="),
        };
        lab_apply_kv_table(rec, state, power_fields, COUNT_OF(power_fields));
        state->power_seen = true;
        return true;
    }

    /* 5. USTATUS */
    if((rec = lab_find_record(line, "USTATUS")) != NULL) {
        bool b = false;
        (void)lab_read_str(rec, "owner=", state->rf_owner, sizeof(state->rf_owner));
        if(lab_read_bool01(rec, "tx_armed=", &b)) state->tx_armed = b;
        char sc[16] = "";
        if(lab_read_str(rec, "tx_scope=", sc, sizeof(sc))) lab_set_scope_from_str(state, sc);
        state->ustatus_seen = true;
        return true;
    }

    /* 6. UTX_ARM / UTX_DISARM / USTOP / FGLAB */
    if((rec = lab_find_record(line, "UTX_ARM")) != NULL) {
        FlipperGotchiLabOpResult* op = lab_op_begin(state, "tx_arm");
        lab_parse_common_tail(rec, op, state);
        if(op->ok) {
            state->tx_armed = true;
            char sc[16] = "";
            if(lab_read_str(rec, "scope=", sc, sizeof(sc))) lab_set_scope_from_str(state, sc);
            (void)lab_read_u32(rec, "ms=", &state->tx_remaining_ms);
            strlcpy(op->stop_reason, "armed", sizeof(op->stop_reason));
        } else {
            strlcpy(op->stop_reason, "arm_denied", sizeof(op->stop_reason));
        }
        return true;
    }

    if((rec = lab_find_record(line, "UTX_DISARM")) != NULL) {
        FlipperGotchiLabOpResult* op = lab_op_begin(state, "tx_disarm");
        lab_parse_common_tail(rec, op, state);
        lab_clear_armed_state(state);
        strlcpy(op->stop_reason, "disarmed", sizeof(op->stop_reason));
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
            lab_clear_armed_state(state);
        } else if(strstr(rec, "ARMED") != NULL) {
            state->tx_armed = true;
            char sc[16] = "";
            if(lab_read_str(rec, "SCOPE:", sc, sizeof(sc))) lab_set_scope_from_str(state, sc);
            (void)lab_read_u32(rec, "MS:", &state->tx_remaining_ms);
        }
        return true;
    }

    /* 7. UBLE_GATT_PASSKEY */
    if((rec = lab_find_record(line, "UBLE_GATT_PASSKEY")) != NULL) {
        char pin[8] = "";
        if(lab_read_str(rec, "pin=", pin, sizeof(pin)) && flippergotchi_lab_passkey_valid(pin)) {
            strlcpy(state->gatt_passkey, pin, sizeof(state->gatt_passkey));
            state->gatt_passkey_seen = true;
        }
        return true;
    }

    /* 8..14. Lab operation result lines share one compact KV table. */
    static const LabKvField op_fields[] = {
        KV_BOOL(FlipperGotchiLabOpResult, connected, "connected="),
        KV_BOOL(FlipperGotchiLabOpResult, ip_acquired, "ip_acquired="),
        KV_BOOL(FlipperGotchiLabOpResult, authenticated, "authenticated="),
        KV_STR(FlipperGotchiLabOpResult, auth_mode, "auth_mode="),
        KV_U8(FlipperGotchiLabOpResult, channel, "channel="),
        KV_U8(FlipperGotchiLabOpResult, channel, "ch="),
        KV_I8(FlipperGotchiLabOpResult, rssi, "rssi="),
        KV_U32(FlipperGotchiLabOpResult, ap_count, "ap_count="),
        KV_U32(FlipperGotchiLabOpResult, sta_joined, "sta_joined="),
        KV_U32(FlipperGotchiLabOpResult, clients_connected, "clients_connected="),
        KV_U32(FlipperGotchiLabOpResult, unauth_rejects, "unauth_rejects="),
        KV_U32(FlipperGotchiLabOpResult, writes, "writes="),
        KV_U32(FlipperGotchiLabOpResult, reads, "reads="),
        KV_U32(FlipperGotchiLabOpResult, notifies, "notifies="),
        KV_U32(FlipperGotchiLabOpResult, rx_pkts, "rx_pkts="),
        KV_U32(FlipperGotchiLabOpResult, tx_pkts, "tx_pkts="),
        KV_U32(FlipperGotchiLabOpResult, rx_bytes, "rx_bytes="),
        KV_U32(FlipperGotchiLabOpResult, tx_bytes, "tx_bytes="),
        KV_U32(FlipperGotchiLabOpResult, crc_err, "crc_err="),
        KV_U32(FlipperGotchiLabOpResult, auth_err, "auth_err="),
        KV_U32(FlipperGotchiLabOpResult, sent, "sent="),
        KV_U32(FlipperGotchiLabOpResult, req, "req="),
        KV_U32(FlipperGotchiLabOpResult, send_acked, "send_acked="),
        KV_U32(FlipperGotchiLabOpResult, acks_ok, "acks_ok="),
        KV_BOOL(FlipperGotchiLabOpResult, peer_bound, "peer_bound="),
        KV_BOOL(FlipperGotchiLabOpResult, encrypted, "encrypted="),
        KV_BOOL(FlipperGotchiLabOpResult, svc_found, "svc="),
        KV_BOOL(FlipperGotchiLabOpResult, chr_found, "chr="),
        KV_BOOL(FlipperGotchiLabOpResult, subscribed, "subscribed="),
        KV_BOOL(FlipperGotchiLabOpResult, wrote, "wrote="),
        KV_BOOL(FlipperGotchiLabOpResult, notify_ok, "notify_ok="),
        KV_BOOL(FlipperGotchiLabOpResult, read_ok, "read_ok="),
        KV_BOOL(FlipperGotchiLabOpResult, echo_match, "echo_match="),
        KV_BOOL(FlipperGotchiLabOpResult, integrity_ok, "integrity_ok="),
    };

    static const struct {
        const char* marker;
        const char* op_name;
    } op_records[] = {
        {"UWIFI_ACTIVE", "wifi_active"},
        {"UWIFI_JOIN", "wifi_sta"},
        {"UWIFI_AP", "wifi_ap"},
        {"UBLE_ADV", "ble_adv"},
        {"UBLE_GATT_SRV", "ble_gatt_srv"},
        {"UBLE_GATT_CLI", "ble_gatt_cli"},
        {"UESPNOW", "espnow"},
    };

    for(size_t i = 0; i < COUNT_OF(op_records); i++) {
        if((rec = lab_find_record(line, op_records[i].marker)) != NULL) {
            FlipperGotchiLabOpResult* op = lab_op_begin(state, op_records[i].op_name);
            lab_apply_kv_table(rec, op, op_fields, COUNT_OF(op_fields));
            if(i == 2U) { /* UWIFI_AP */
                if(op->clients_connected == 0U) op->clients_connected = op->sta_joined;
                op->connected = (op->clients_connected > 0U || op->sta_joined > 0U);
            } else if(i == 6U) { /* UESPNOW */
                op->authenticated = op->peer_bound && op->encrypted && (op->auth_err == 0U);
                op->connected = op->peer_bound && (op->acks_ok > 0U || op->rx_pkts > 0U);
            }
            lab_parse_common_tail(rec, op, state);
            return true;
        }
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

    /* Reject legacy intrusive / credential / injection / spam / uncontrolled SDR TX
       and deferred public-alpha lab commands (`UWIFI_AP`, `UBLE_GATT_CLI`, `UESPNOW`). */
    static const char* const blocked_cmds[] = {
        "attack",
        "sniffpmkid",
        "sniffeapol",
        "evilportal",
        "portal",
        "rickroll",
        "clearlist",
        "add",
        "USDR_TX",
        "UWIFI_AP",
        "UBLE_GATT_CLI",
        "UESPNOW",
    };
    for(size_t i = 0; i < COUNT_OF(blocked_cmds); i++) {
        if(lab_istarts_with_word(s, blocked_cmds[i])) return false;
    }

    if(lab_istarts_with_word(s, "fgsdr")) {
        const char* rest = lab_skip_ws(s + 5);
        if(lab_istarts_with_word(rest, "tx")) return false;
    }

    /* Reject auto-arm, SDR-TX / all-scope, or standalone deferred-scope arming in public release.
       `std_all` remains permitted because S3 fg_tx_gate has no narrower combined Wi-Fi+BLE scope,
       and the FAP blocks UWIFI_AP / UBLE_GATT_CLI / UESPNOW across menu, CLI, dispatch, and UART. */
    if(lab_istarts_with_word(s, "fglab")) {
        const char* rest = lab_skip_ws(s + 5);
        if(lab_istarts_with_word(rest, "auto")) return false;
        if(lab_istarts_with_word(rest, "arm")) {
            if(strstr(rest, "sdr_tx") != NULL || strstr(rest, " all") != NULL ||
               strstr(rest, "wifi_ap") != NULL || strstr(rest, "espnow") != NULL) {
                return false;
            }
        }
    }
    if(lab_istarts_with_word(s, "UTX_ARM")) {
        if(strstr(s, "auto=1") != NULL || strstr(s, "scope=sdr_tx") != NULL ||
           strstr(s, "scope=all") != NULL || strstr(s, "scope=wifi_ap") != NULL ||
           strstr(s, "scope=espnow") != NULL || strstr(s, "confirm=1") == NULL) {
            return false;
        }
    }

    return true;
#endif
}

static const char* lab_skip_secret_value(const char* p) {
    if(*p == '"' || *p == '\'') {
        char q = *p++;
        while(*p != '\0' && *p != q) p++;
        if(*p == q) p++;
    } else {
        while(*p != '\0' && *p != ' ' && *p != '\t') p++;
    }
    return p;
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
            bool matched_kv = false;
            for(size_t i = 0; i < COUNT_OF(kv_secret_keys); i++) {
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
                p = lab_skip_secret_value(p + klen);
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
                p = lab_skip_secret_value(p);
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
        const uint32_t qual_mask = FLIPPERGOTCHI_LAB_SCOPE_WIFI_SCAN |
                                   FLIPPERGOTCHI_LAB_SCOPE_WIFI_STA |
                                   FLIPPERGOTCHI_LAB_SCOPE_BLE_ADV |
                                   FLIPPERGOTCHI_LAB_SCOPE_BLE_GATT;
        bool scope_ok = (requested_arm_scope == FLIPPERGOTCHI_LAB_SCOPE_STD_ALL) ||
                        (requested_arm_scope != FLIPPERGOTCHI_LAB_SCOPE_NONE &&
                         (requested_arm_scope & ~qual_mask) == 0U);
        if(!scope_ok) {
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

    const FlipperGotchiActionDescriptor* desc = flippergotchi_action_descriptor(action);
    if(caps && !flippergotchi_capability_state_supports(caps, desc->capability_flags)) {
        static const struct {
            uint16_t flag;
            uint8_t cap_off;
            const char* msg;
        } cap_denials[] = {
            {FlipperGotchiActionCapBleGatt, (uint8_t)offsetof(FlipperGotchiCapabilityState, ble_gatt), "BLE GATT unsupported"},
            {FlipperGotchiActionCapBle, (uint8_t)offsetof(FlipperGotchiCapabilityState, ble), "BLE unsupported"},
#if !FLIPPERGOTCHI_PUBLIC_RELEASE
            {FlipperGotchiActionCapWifiSoftAp, (uint8_t)offsetof(FlipperGotchiCapabilityState, wifi_softap), "SoftAP unsupported"},
            {FlipperGotchiActionCapEspNow, (uint8_t)offsetof(FlipperGotchiCapabilityState, espnow), "ESP-NOW unsupported"},
#endif
        };
        const char* msg = "Backend cap missing";
        for(size_t i = 0; i < COUNT_OF(cap_denials); i++) {
            if((desc->capability_flags & cap_denials[i].flag) &&
               !*((const bool*)((const uint8_t*)caps + cap_denials[i].cap_off))) {
                msg = cap_denials[i].msg;
                break;
            }
        }
        lab_set_reason(reason, reason_size, msg);
        return false;
    }

    if(lab->power_seen) {
        if(lab->wifi_req_qdbm < lab->wifi_min_qdbm || lab->wifi_req_qdbm > lab->wifi_cap_qdbm ||
           lab->ble_req_dbm < lab->ble_min_dbm || lab->ble_req_dbm > lab->ble_cap_dbm) {
            lab_set_reason(reason, reason_size, "Power policy out of cap");
            return false;
        }
    }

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
        bool colon = (i % 3U == 2U);
        char c = mac[i];
        bool hex = ((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'));
        if(colon ? (c != ':') : !hex) return false;
    }
    if(sscanf(mac, "%2x:%2x:%2x:%2x:%2x:%2x", &b[0], &b[1], &b[2], &b[3], &b[4], &b[5]) != 6) {
        return false;
    }
    bool all_zero = true, all_ff = true;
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

static bool lab_append_passkey_opt(char* out, size_t out_size, bool mitm_auth, const char* passkey) {
    if(!mitm_auth || !passkey || passkey[0] == '\0') return true;
    if(!flippergotchi_lab_passkey_valid(passkey)) return false;
    if(strlen(out) + 15U >= out_size) return false;
    lab_str_append(out, out_size, " passkey=");
    lab_str_append(out, out_size, passkey);
    return true;
}

static bool lab_cmd_finalize(const char* out, size_t out_size, int n) {
    return n > 0 && (size_t)n < out_size && flippergotchi_lab_command_is_admitted(out);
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
    const uint32_t qual_mask = FLIPPERGOTCHI_LAB_SCOPE_WIFI_SCAN |
                               FLIPPERGOTCHI_LAB_SCOPE_WIFI_STA |
                               FLIPPERGOTCHI_LAB_SCOPE_BLE_ADV |
                               FLIPPERGOTCHI_LAB_SCOPE_BLE_GATT;
    bool scope_ok = (scope_mask == FLIPPERGOTCHI_LAB_SCOPE_STD_ALL) ||
                    (scope_mask != FLIPPERGOTCHI_LAB_SCOPE_NONE &&
                     (scope_mask & ~qual_mask) == 0U);
    if(!scope_ok) {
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
    return lab_cmd_finalize(
        out,
        out_size,
        snprintf(out, out_size, "UTX_ARM confirm=1 scope=%s ms=%lu", sc, (unsigned long)duration_ms));
}

bool flippergotchi_lab_build_disarm_cmd(char* out, size_t out_size) {
    if(!out || out_size < 11U) return false;
    strlcpy(out, "UTX_DISARM", out_size);
    return true;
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
    if(!out || out_size == 0 || !flippergotchi_lab_token_safe(ssid, 1U, 32U)) return false;
    if(pass && pass[0] != '\0' && !flippergotchi_lab_token_safe(pass, 1U, 64U)) return false;
    if(duration_ms < 1000U || duration_ms > 30000U) return false;

    int n = snprintf(
        out,
        out_size,
        "UWIFI_JOIN ssid=%s%s%s ms=%lu",
        ssid,
        (pass && pass[0] != '\0') ? " pass=" : "",
        (pass && pass[0] != '\0') ? pass : "",
        (unsigned long)duration_ms);
    if(n <= 0 || (size_t)n >= out_size) return false;

    if(peer_ip && peer_ip[0] != '\0') {
        if(!flippergotchi_lab_ipv4_valid(peer_ip)) return false;
        uint16_t p = (port >= 1024U) ? port : FLIPPERGOTCHI_LAB_DEFAULT_PORT;
        uint8_t c = (count >= 1U && count <= 10U) ? count : 3U;
        int m = snprintf(
            out + n,
            out_size - (size_t)n,
            " peer_ip=%s port=%u count=%u proto=%s",
            peer_ip,
            (unsigned int)p,
            (unsigned int)c,
            use_tcp ? "tcp" : "udp");
        if(m <= 0 || (size_t)(n + m) >= out_size) return false;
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
#if FLIPPERGOTCHI_PUBLIC_RELEASE
    if(out && out_size > 0) out[0] = '\0';
    UNUSED(ssid);
    UNUSED(pass);
    UNUSED(channel);
    UNUSED(duration_ms);
    UNUSED(port);
    return false;
#else
    if(!out || out_size == 0 || !flippergotchi_lab_token_safe(ssid, 1U, 32U) ||
       !flippergotchi_lab_token_safe(pass, 8U, 32U) || channel < 1U || channel > 13U ||
       duration_ms < 1000U || duration_ms > 30000U) {
        return false;
    }
    uint16_t p = (port >= 1024U) ? port : FLIPPERGOTCHI_LAB_DEFAULT_PORT;
    return lab_cmd_finalize(
        out,
        out_size,
        snprintf(
            out,
            out_size,
            "UWIFI_AP ssid=%s pass=%s ch=%u ms=%lu port=%u",
            ssid,
            pass,
            (unsigned int)channel,
            (unsigned long)duration_ms,
            (unsigned int)p));
#endif
}

bool flippergotchi_lab_build_ble_adv_cmd(char* out, size_t out_size, uint32_t duration_ms) {
    if(!out || out_size == 0 || duration_ms < 100U || duration_ms > 5000U) return false;
    return lab_cmd_finalize(
        out, out_size, snprintf(out, out_size, "UBLE_ADV ms=%lu", (unsigned long)duration_ms));
}

bool flippergotchi_lab_build_ble_gatt_srv_cmd(
    char* out,
    size_t out_size,
    uint32_t duration_ms,
    bool mitm_auth,
    const char* passkey) {
    if(!out || out_size == 0 || duration_ms < 1000U || duration_ms > 30000U) return false;
    int n = snprintf(
        out,
        out_size,
        "UBLE_GATT_SRV ms=%lu auth=%s",
        (unsigned long)duration_ms,
        mitm_auth ? "mitm" : "enc");
    if(n <= 0 || (size_t)n >= out_size) return false;
    return lab_append_passkey_opt(out, out_size, mitm_auth, passkey) &&
           flippergotchi_lab_command_is_admitted(out);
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
#if FLIPPERGOTCHI_PUBLIC_RELEASE
    if(out && out_size > 0) out[0] = '\0';
    UNUSED(peer_mac);
    UNUSED(addr_type);
    UNUSED(duration_ms);
    UNUSED(msg);
    UNUSED(mitm_auth);
    UNUSED(passkey);
    return false;
#else
    const char* payload = (msg && msg[0] != '\0') ? msg : "fg-lab-ping";
    if(!out || out_size == 0 || !flippergotchi_lab_mac_valid(peer_mac, false) || addr_type > 1U ||
       duration_ms < 1000U || duration_ms > 15000U ||
       !flippergotchi_lab_token_safe(payload, 1U, 24U)) {
        return false;
    }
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
    return lab_append_passkey_opt(out, out_size, mitm_auth, passkey) &&
           flippergotchi_lab_command_is_admitted(out);
#endif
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
#if FLIPPERGOTCHI_PUBLIC_RELEASE
    if(out && out_size > 0) out[0] = '\0';
    UNUSED(channel);
    UNUSED(count);
    UNUSED(listen_mode);
    UNUSED(peer_mac);
    UNUSED(key);
    UNUSED(duration_ms);
    UNUSED(msg);
    return false;
#else
    const char* payload = (msg && msg[0] != '\0') ? msg : "FG-LAB-EN";
    if(!out || out_size == 0 || channel < 1U || channel > 13U || count < 1U || count > 10U ||
       duration_ms < 500U || duration_ms > 30000U ||
       !flippergotchi_lab_mac_valid(peer_mac, true) ||
       !flippergotchi_lab_token_safe(key, 8U, 32U) ||
       !flippergotchi_lab_token_safe(payload, 1U, 32U)) {
        return false;
    }
    return lab_cmd_finalize(
        out,
        out_size,
        snprintf(
            out,
            out_size,
            "UESPNOW ch=%u count=%u msg=%s mode=%s peer=%s key=%s ms=%lu",
            (unsigned int)channel,
            (unsigned int)count,
            payload,
            listen_mode ? "listen" : "ping",
            peer_mac,
            key,
            (unsigned long)duration_ms));
#endif
}
