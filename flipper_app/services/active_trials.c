#include "active_trials.h"

#include <stdio.h>
#include <string.h>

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

bool flippergotchi_active_trials_build_plan(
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

    uint8_t bssid_bytes[6] = {0};
    if(!flippergotchi_active_trials_parse_bssid(
           FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID, bssid_bytes)) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure lab BSSID");
        return false;
    }

    if(FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL < 1 ||
       FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL > 14) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure AP channel");
        return false;
    }

    plan->channel = FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL;
    plan->trial_ms = flippergotchi_active_trials_capped_ms();
    snprintf(plan->bssid, sizeof(plan->bssid), "%s", FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID);
    snprintf(plan->channel_command, sizeof(plan->channel_command), "channel -s %u", plan->channel);
    snprintf(
        plan->trial_command,
        sizeof(plan->trial_command),
        "attack -t deauth -s %s -d ff:ff:ff:ff:ff:ff",
        plan->bssid);
    flippergotchi_active_trials_reason(reason, reason_size, "ready");
    return true;
}

bool flippergotchi_active_trials_target_configured(char* reason, size_t reason_size) {
    uint8_t bssid_bytes[6] = {0};

    if(!FLIPPERGOTCHI_ACTIVE_TRIALS_ENABLED) {
        flippergotchi_active_trials_reason(reason, reason_size, "active modules disabled");
        return false;
    }

    if(!flippergotchi_active_trials_parse_bssid(
           FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID, bssid_bytes)) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure lab BSSID");
        return false;
    }

    flippergotchi_active_trials_reason(reason, reason_size, "ready");
    return true;
}

bool flippergotchi_active_validation_target_configured(
    bool require_configured_target,
    char* reason,
    size_t reason_size) {
    uint8_t bssid_bytes[6] = {0};

    if(!FLIPPERGOTCHI_ACTIVE_VALIDATION_COMMAND[0]) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure validation command");
        return false;
    }

    if(!require_configured_target) {
        flippergotchi_active_trials_reason(reason, reason_size, "ready");
        return true;
    }

    if(!flippergotchi_active_trials_ssid_configured(FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID)) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure lab SSID");
        return false;
    }

    if(!flippergotchi_active_trials_parse_bssid(
           FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID, bssid_bytes)) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure lab BSSID");
        return false;
    }

    if(FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL < 1 ||
       FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL > 14) {
        flippergotchi_active_trials_reason(reason, reason_size, "configure AP channel");
        return false;
    }

    flippergotchi_active_trials_reason(reason, reason_size, "ready");
    return true;
}

bool flippergotchi_active_validation_build_plan(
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
           require_configured_target, reason, reason_size)) {
        return false;
    }

    plan->dwell_ms = flippergotchi_active_validation_capped_ms();
    if(require_configured_target) {
        plan->channel = FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL;
        snprintf(plan->ssid, sizeof(plan->ssid), "%s", FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID);
        snprintf(plan->bssid, sizeof(plan->bssid), "%s", FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID);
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
        "{\"type\":\"active_deauth_trial\",\"module\":\"Active Deauth Trial\","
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
