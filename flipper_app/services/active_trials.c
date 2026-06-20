#include "active_trials.h"

#include <stdio.h>
#include <string.h>

typedef struct {
    const char* ssid;
    const char* bssid;
    const char* client_mac;
    uint8_t channel;
} FlipperGotchiConfiguredTarget;

static void flippergotchi_active_trials_reason(
    char* reason,
    size_t reason_size,
    const char* text) {
    if(reason_size == 0) return;
    snprintf(reason, reason_size, "%s", text ? text : "");
}

static bool flippergotchi_active_trials_parse_bssid(const char* value, uint8_t out[6]) {
    if(!value || value[0] == '\0') return false;
    if(strlen(value) != 17) return false;
    for(size_t i = 0; i < 17; i++) {
        bool colon_pos = (i == 2 || i == 5 || i == 8 || i == 11 || i == 14);
        bool hex_pos =
            ((value[i] >= '0' && value[i] <= '9') || (value[i] >= 'A' && value[i] <= 'F') ||
             (value[i] >= 'a' && value[i] <= 'f'));
        if(colon_pos) {
            if(value[i] != ':') return false;
        } else if(!hex_pos) {
            return false;
        }
    }

    unsigned int part[6] = {0};
    char tail = '\0';
    int matched = sscanf(
        value,
        "%2x:%2x:%2x:%2x:%2x:%2x%c",
        &part[0],
        &part[1],
        &part[2],
        &part[3],
        &part[4],
        &part[5],
        &tail);
    if(matched != 6) return false;

    bool all_zero = true;
    bool all_ff = true;
    for(size_t i = 0; i < 6; i++) {
        if(part[i] > 0xffU) return false;
        out[i] = (uint8_t)part[i];
        if(out[i] != 0x00U) all_zero = false;
        if(out[i] != 0xffU) all_ff = false;
    }

    if(all_zero || all_ff) return false;
    if(out[0] & 0x01U) return false;
    return true;
}

static uint32_t flippergotchi_active_trials_capped_ms(void) {
    uint32_t configured_ms = FLIPPERGOTCHI_ACTIVE_TRIAL_MS;
    if(configured_ms == 0) configured_ms = 500;
    if(configured_ms > FLIPPERGOTCHI_ACTIVE_TRIAL_MAX_MS) {
        configured_ms = FLIPPERGOTCHI_ACTIVE_TRIAL_MAX_MS;
    }
    return configured_ms;
}

static uint32_t flippergotchi_active_validation_capped_ms(void) {
    uint32_t configured_ms = FLIPPERGOTCHI_ACTIVE_VALIDATION_DWELL_MS;
    if(configured_ms == 0) configured_ms = 5000;
    if(configured_ms > FLIPPERGOTCHI_ACTIVE_VALIDATION_MAX_MS) {
        configured_ms = FLIPPERGOTCHI_ACTIVE_VALIDATION_MAX_MS;
    }
    return configured_ms;
}

static bool flippergotchi_active_trials_ssid_configured(const char* value) {
    return value && value[0] != '\0';
}

static void flippergotchi_active_trials_load_target(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    size_t index,
    FlipperGotchiConfiguredTarget* target) {
    if(!target) return;

    const FlipperGotchiActiveTargetConfig* source = NULL;
    if(targets_config) {
        source = (index == 1U) ? &targets_config->secondary : &targets_config->primary;
    }

    if(source) {
        target->ssid = source->ssid;
        target->bssid = source->bssid;
        target->client_mac = source->client_mac;
        target->channel = source->channel;
    } else if(index == 1U) {
        target->ssid = FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID_2;
        target->bssid = FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID_2;
        target->client_mac = FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC_2;
        target->channel = FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL_2;
    } else {
        target->ssid = FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID;
        target->bssid = FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID;
        target->client_mac = FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC;
        target->channel = FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL;
    }
}

static bool flippergotchi_active_trials_select_target(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    FlipperGotchiConfiguredTarget* target,
    bool require_ssid,
    bool require_client_mac,
    bool prefer_secondary) {
    const size_t order[2] = {prefer_secondary ? 1U : 0U, prefer_secondary ? 0U : 1U};

    for(size_t i = 0; i < 2; i++) {
        FlipperGotchiConfiguredTarget candidate;
        uint8_t bssid_bytes[6] = {0};
        uint8_t client_bytes[6] = {0};
        flippergotchi_active_trials_load_target(targets_config, order[i], &candidate);

        if(require_ssid && !flippergotchi_active_trials_ssid_configured(candidate.ssid)) {
            continue;
        }
        if(!flippergotchi_active_trials_parse_bssid(candidate.bssid, bssid_bytes)) {
            continue;
        }
        if(candidate.channel < 1 || candidate.channel > 14) {
            continue;
        }
        if(require_client_mac &&
           !flippergotchi_active_trials_parse_bssid(candidate.client_mac, client_bytes)) {
            continue;
        }

        if(target) {
            *target = candidate;
        }
        return true;
    }

    return false;
}

static uint32_t flippergotchi_eapol_manual_capped_ms(void) {
    uint32_t configured_ms = FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_DWELL_MS;
    if(configured_ms == 0) configured_ms = 15000;
    if(configured_ms > FLIPPERGOTCHI_EAPOL_CAPTURE_MAX_MS) {
        configured_ms = FLIPPERGOTCHI_EAPOL_CAPTURE_MAX_MS;
    }
    return configured_ms;
}

bool flippergotchi_active_trials_build_plan(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    FlipperGotchiActiveTrialPlan* plan,
    char* reason,
    size_t reason_size) {
    if(!plan) {
        flippergotchi_active_trials_reason(reason, reason_size, "missing plan");
        return false;
    }

    memset(plan, 0, sizeof(FlipperGotchiActiveTrialPlan));

    if(!FLIPPERGOTCHI_ACTIVE_TRIALS_ENABLED) {
        flippergotchi_active_trials_reason(reason, reason_size, "active trials disabled");
        return false;
    }

    FlipperGotchiConfiguredTarget target;
    if(!flippergotchi_active_trials_select_target(
           targets_config, &target, false, false, true)) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure owned lab target");
        return false;
    }

    plan->channel = target.channel;
    plan->trial_ms = flippergotchi_active_trials_capped_ms();
    snprintf(plan->bssid, sizeof(plan->bssid), "%s", target.bssid);
    snprintf(plan->channel_command, sizeof(plan->channel_command), "channel -s %u", plan->channel);
    snprintf(
        plan->trial_command,
        sizeof(plan->trial_command),
        "attack -t deauth -s %s -d ff:ff:ff:ff:ff:ff",
        plan->bssid);
    flippergotchi_active_trials_reason(reason, reason_size, "ready");
    return true;
}

bool flippergotchi_active_trials_target_configured(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    char* reason,
    size_t reason_size) {
    if(!FLIPPERGOTCHI_ACTIVE_TRIALS_ENABLED) {
        flippergotchi_active_trials_reason(reason, reason_size, "active modules disabled");
        return false;
    }

    if(!flippergotchi_active_trials_select_target(
           targets_config, NULL, false, false, true)) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure owned lab target");
        return false;
    }

    flippergotchi_active_trials_reason(reason, reason_size, "ready");
    return true;
}

bool flippergotchi_active_validation_target_configured(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    bool require_configured_target,
    char* reason,
    size_t reason_size) {
    if(!FLIPPERGOTCHI_ACTIVE_VALIDATION_COMMAND[0]) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure validation command");
        return false;
    }

    if(!require_configured_target) {
        flippergotchi_active_trials_reason(reason, reason_size, "ready");
        return true;
    }

    if(!flippergotchi_active_trials_select_target(
           targets_config, NULL, true, false, false)) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure owned AP target");
        return false;
    }

    flippergotchi_active_trials_reason(reason, reason_size, "ready");
    return true;
}

bool flippergotchi_active_validation_build_plan(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    FlipperGotchiActiveValidationPlan* plan,
    bool require_configured_target,
    uint8_t fallback_channel,
    char* reason,
    size_t reason_size) {
    if(!plan) {
        flippergotchi_active_trials_reason(reason, reason_size, "missing plan");
        return false;
    }

    memset(plan, 0, sizeof(FlipperGotchiActiveValidationPlan));
    if(!flippergotchi_active_validation_target_configured(
           targets_config, require_configured_target, reason, reason_size)) {
        return false;
    }

    plan->dwell_ms = flippergotchi_active_validation_capped_ms();
    if(require_configured_target) {
        FlipperGotchiConfiguredTarget target;
        if(!flippergotchi_active_trials_select_target(
               targets_config, &target, true, false, false)) {
            flippergotchi_active_trials_reason(reason, reason_size, "configure owned AP target");
            return false;
        }
        plan->channel = target.channel;
        snprintf(plan->ssid, sizeof(plan->ssid), "%s", target.ssid);
        snprintf(plan->bssid, sizeof(plan->bssid), "%s", target.bssid);
    } else {
        plan->channel =
            (fallback_channel >= 1 && fallback_channel <= 14) ? fallback_channel :
                                                                 FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;
        plan->ssid[0] = '\0';
        plan->bssid[0] = '\0';
    }
    snprintf(plan->channel_command, sizeof(plan->channel_command), "channel -s %u", plan->channel);
    snprintf(
        plan->validation_command,
        sizeof(plan->validation_command),
        "%s",
        FLIPPERGOTCHI_ACTIVE_VALIDATION_COMMAND);
    flippergotchi_active_trials_reason(reason, reason_size, "ready");
    return true;
}

bool flippergotchi_eapol_manual_build_plan(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    FlipperGotchiEapolCapturePlan* plan,
    uint8_t fallback_channel,
    char* reason,
    size_t reason_size) {
    if(!plan) {
        flippergotchi_active_trials_reason(reason, reason_size, "missing plan");
        return false;
    }

    memset(plan, 0, sizeof(FlipperGotchiEapolCapturePlan));
    if(!FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_COMMAND[0]) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure manual EAPOL command");
        return false;
    }

    plan->requires_allowlist = false;
    plan->dwell_ms = flippergotchi_eapol_manual_capped_ms();

    FlipperGotchiConfiguredTarget target;
    bool have_target =
        flippergotchi_active_trials_select_target(targets_config, &target, true, false, false);

    if(have_target) {
        plan->channel =
            (fallback_channel >= 1 && fallback_channel <= 14) ? fallback_channel : target.channel;
        snprintf(plan->ssid, sizeof(plan->ssid), "%s", target.ssid);
        snprintf(plan->bssid, sizeof(plan->bssid), "%s", target.bssid);
        snprintf(plan->clear_ap_command, sizeof(plan->clear_ap_command), "clearlist -a");
        snprintf(plan->clear_sta_command, sizeof(plan->clear_sta_command), "clearlist -c");
        snprintf(
            plan->add_ap_command,
            sizeof(plan->add_ap_command),
            "add -a -b %s -ch %u",
            plan->bssid,
            plan->channel);
        snprintf(
            plan->capture_command,
            sizeof(plan->capture_command),
            "%s -l -c %u",
            FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_COMMAND,
            plan->channel);
    } else {
        plan->channel =
            (fallback_channel >= 1 && fallback_channel <= 14) ? fallback_channel :
                                                                 FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL;
        plan->clear_ap_command[0] = '\0';
        plan->clear_sta_command[0] = '\0';
        plan->add_ap_command[0] = '\0';
        snprintf(
            plan->capture_command,
            sizeof(plan->capture_command),
            "%s -c %u",
            FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_COMMAND,
            plan->channel);
    }

    snprintf(plan->channel_command, sizeof(plan->channel_command), "channel -s %u", plan->channel);
    flippergotchi_active_trials_reason(
        reason, reason_size, have_target ? "ready-targeted" : "ready-fallback");
    return true;
}

bool flippergotchi_eapol_deauth_target_configured(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    char* reason,
    size_t reason_size) {
    if(!FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_COMMAND[0]) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure deauth EAPOL command");
        return false;
    }

    if(!flippergotchi_active_trials_select_target(
           targets_config, NULL, false, true, true)) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure lab AP/client target");
        return false;
    }

    flippergotchi_active_trials_reason(reason, reason_size, "ready");
    return true;
}

bool flippergotchi_eapol_deauth_build_plan(
    const FlipperGotchiActiveTargetsConfig* targets_config,
    FlipperGotchiEapolCapturePlan* plan,
    char* reason,
    size_t reason_size) {
    if(!plan) {
        flippergotchi_active_trials_reason(reason, reason_size, "missing plan");
        return false;
    }

    memset(plan, 0, sizeof(FlipperGotchiEapolCapturePlan));
    if(!flippergotchi_eapol_deauth_target_configured(targets_config, reason, reason_size)) {
        return false;
    }

    FlipperGotchiConfiguredTarget target;
    if(!flippergotchi_active_trials_select_target(
           targets_config, &target, false, true, true)) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure lab AP/client target");
        return false;
    }

    plan->requires_allowlist = true;
    plan->dwell_ms = FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_DWELL_MS;
    if(plan->dwell_ms == 0U) {
        plan->dwell_ms = 8000U;
    }
    if(plan->dwell_ms > FLIPPERGOTCHI_EAPOL_CAPTURE_MAX_MS) {
        plan->dwell_ms = FLIPPERGOTCHI_EAPOL_CAPTURE_MAX_MS;
    }

    plan->channel = target.channel;
    snprintf(plan->ssid, sizeof(plan->ssid), "%s", target.ssid);
    snprintf(plan->bssid, sizeof(plan->bssid), "%s", target.bssid);
    snprintf(plan->client_mac, sizeof(plan->client_mac), "%s", target.client_mac);
    snprintf(plan->channel_command, sizeof(plan->channel_command), "channel -s %u", plan->channel);
    snprintf(plan->clear_ap_command, sizeof(plan->clear_ap_command), "clearlist -a");
    snprintf(plan->clear_sta_command, sizeof(plan->clear_sta_command), "clearlist -c");
    snprintf(
        plan->add_ap_command,
        sizeof(plan->add_ap_command),
        "add -a -b %s -ch %u",
        plan->bssid,
        plan->channel);
    snprintf(
        plan->add_sta_command,
        sizeof(plan->add_sta_command),
        "add -c %s",
        plan->client_mac);
    snprintf(
        plan->capture_command,
        sizeof(plan->capture_command),
        "%s -d -l -c %u",
        FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_COMMAND,
        plan->channel);
    flippergotchi_active_trials_reason(reason, reason_size, "ready");
    return true;
}

static void flippergotchi_active_trials_json_escape(
    char* dest,
    size_t dest_size,
    const char* src) {
    if(dest_size == 0) return;

    size_t out = 0;
    for(size_t i = 0; src && src[i] != '\0' && out + 1 < dest_size; i++) {
        char c = src[i];
        if((c == '"' || c == '\\') && out + 2 < dest_size) {
            dest[out++] = '\\';
            dest[out++] = c;
        } else if(c >= ' ' && c <= '~') {
            dest[out++] = c;
        } else {
            dest[out++] = '_';
        }
    }

    dest[out] = '\0';
}

void flippergotchi_active_trials_write_log(
    FlipperGotchiStorageLog* log,
    const FlipperGotchiActiveTrialPlan* plan,
    const char* phase,
    uint32_t cycle,
    uint32_t tick,
    const char* note) {
    if(!log || !plan || !flippergotchi_storage_log_is_open(log)) return;

    char escaped_note[96];
    char line[320];
    flippergotchi_active_trials_json_escape(escaped_note, sizeof(escaped_note), note ? note : "");

    int len = snprintf(
        line,
        sizeof(line),
        "{\"type\":\"active_deauth_trial\",\"module\":\"Active Deauth\","
        "\"phase\":\"%s\",\"tick\":%lu,\"cycle\":%lu,"
        "\"ch\":%u,\"trial_ms\":%lu,\"bssid\":\"%s\",\"note\":\"%s\"}\n",
        phase ? phase : "",
        (unsigned long)tick,
        (unsigned long)cycle,
        plan->channel,
        (unsigned long)plan->trial_ms,
        plan->bssid,
        escaped_note);
    if(len <= 0) return;

    size_t to_write = (size_t)len;
    if(to_write >= sizeof(line)) to_write = sizeof(line) - 1;
    flippergotchi_storage_log_write(log, (const uint8_t*)line, to_write);
}

void flippergotchi_active_validation_write_log(
    FlipperGotchiStorageLog* log,
    const FlipperGotchiActiveValidationPlan* plan,
    const char* phase,
    uint32_t cycle,
    uint32_t tick,
    int observed_rssi,
    const char* note) {
    if(!log || !plan || !flippergotchi_storage_log_is_open(log)) return;

    char escaped_note[96];
    char escaped_ssid[FLIPPERGOTCHI_TELEMETRY_SSID_SIZE];
    char line[352];
    flippergotchi_active_trials_json_escape(escaped_note, sizeof(escaped_note), note ? note : "");
    flippergotchi_active_trials_json_escape(escaped_ssid, sizeof(escaped_ssid), plan->ssid);

    int len = snprintf(
        line,
        sizeof(line),
        "{\"type\":\"active_validation\",\"module\":\"Active Validation\","
        "\"phase\":\"%s\",\"tick\":%lu,\"cycle\":%lu,\"ch\":%u,\"dwell_ms\":%lu,"
        "\"bssid\":\"%s\",\"ssid\":\"%s\",\"observed_rssi\":%d,\"note\":\"%s\"}\n",
        phase ? phase : "",
        (unsigned long)tick,
        (unsigned long)cycle,
        plan->channel,
        (unsigned long)plan->dwell_ms,
        plan->bssid,
        escaped_ssid,
        observed_rssi,
        escaped_note);
    if(len <= 0) return;

    size_t to_write = (size_t)len;
    if(to_write >= sizeof(line)) to_write = sizeof(line) - 1;
    flippergotchi_storage_log_write(log, (const uint8_t*)line, to_write);
}

void flippergotchi_eapol_capture_write_log(
    FlipperGotchiStorageLog* log,
    const FlipperGotchiEapolCapturePlan* plan,
    const char* module_name,
    const char* phase,
    uint32_t cycle,
    uint32_t tick,
    int observed_eapol,
    const char* note) {
    if(!log || !plan || !flippergotchi_storage_log_is_open(log)) return;

    char escaped_note[96];
    char escaped_ssid[FLIPPERGOTCHI_TELEMETRY_SSID_SIZE];
    char line[480];
    flippergotchi_active_trials_json_escape(escaped_note, sizeof(escaped_note), note ? note : "");
    flippergotchi_active_trials_json_escape(escaped_ssid, sizeof(escaped_ssid), plan->ssid);

    int len = snprintf(
        line,
        sizeof(line),
        "{\"type\":\"eapol_capture\",\"module\":\"%s\",\"phase\":\"%s\","
        "\"tick\":%lu,\"cycle\":%lu,\"ch\":%u,\"dwell_ms\":%lu,"
        "\"requires_allowlist\":%s,"
        "\"bssid\":\"%s\",\"ssid\":\"%s\",\"client_mac\":\"%s\","
        "\"observed_eapol\":%d,\"note\":\"%s\"}\n",
        module_name ? module_name : "EAPOL Capture",
        phase ? phase : "",
        (unsigned long)tick,
        (unsigned long)cycle,
        plan->channel,
        (unsigned long)plan->dwell_ms,
        plan->requires_allowlist ? "true" : "false",
        plan->bssid,
        escaped_ssid,
        plan->client_mac,
        observed_eapol,
        escaped_note);
    if(len <= 0) return;

    size_t to_write = (size_t)len;
    if(to_write >= sizeof(line)) to_write = sizeof(line) - 1;
    flippergotchi_storage_log_write(log, (const uint8_t*)line, to_write);
}
