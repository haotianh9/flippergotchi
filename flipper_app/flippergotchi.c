#include <furi.h>
#include <furi_hal.h>

#include <expansion/expansion.h>
#include <gui/canvas.h>
#include <gui/elements.h>
#include <gui/gui.h>
#include <gui/view.h>
#include <gui/view_dispatcher.h>
#include <storage/storage.h>

#include <stdio.h>
#include <string.h>

#include "services/active_trials.h"
#include "services/app_config.h"
#include "services/channel_scheduler.h"
#include "services/marauder_automation.h"
#include "services/module_catalog.h"
#include "services/storage_log.h"
#include "services/telemetry_parser.h"
#include "services/uart_link.h"

#define TAG "FlipperGotchi"

#define FLIPPERGOTCHI_UART_BAUD (115200)
#define FLIPPERGOTCHI_RAW_PREFIX "session"
#define FLIPPERGOTCHI_TELEMETRY_PREFIX "session"
#define FLIPPERGOTCHI_WINDOWS_PREFIX "windows"
#define FLIPPERGOTCHI_ACTIVE_TRIAL_PREFIX "trial"
#define FLIPPERGOTCHI_MODULE_PREFIX "module"
#define FLIPPERGOTCHI_PREVIEW_SIZE (64)
#define FLIPPERGOTCHI_STATUS_SIZE (40)
#define FLIPPERGOTCHI_LABEL_SIZE (48)
#define FLIPPERGOTCHI_MODE_SIZE (18)
#define FLIPPERGOTCHI_STRATEGY_SIZE (28)
#define FLIPPERGOTCHI_LINE_SIZE (192)
#define FLIPPERGOTCHI_SEEN_BSSID_HASH_COUNT (512)
#define FLIPPERGOTCHI_WINDOW_BSSID_HASH_COUNT (64)

typedef enum {
    FlipperGotchiRunStateIdle,
    FlipperGotchiRunStateRunning,
    FlipperGotchiRunStateStopping,
    FlipperGotchiRunStateError,
} FlipperGotchiRunState;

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
    uint16_t data_frames;
    uint16_t eapol;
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
    FlipperGotchiModuleKind selected_module;
    FlipperGotchiModuleKind running_module;
    char mode[FLIPPERGOTCHI_MODE_SIZE];
    char module[FLIPPERGOTCHI_MODE_SIZE];
    char strategy[FLIPPERGOTCHI_STRATEGY_SIZE];
    char status[FLIPPERGOTCHI_STATUS_SIZE];
    char raw_label[FLIPPERGOTCHI_LABEL_SIZE];
    char json_label[FLIPPERGOTCHI_LABEL_SIZE];
    char last_rx[FLIPPERGOTCHI_PREVIEW_SIZE];
} FlipperGotchiViewModel;

typedef struct {
    Gui* gui;
    Storage* storage;
    ViewDispatcher* view_dispatcher;
    View* view;
    FuriMutex* io_mutex;
    FuriThread* automation_thread;
    FlipperGotchiUartLink* uart;
    FlipperGotchiStorageLog* raw_log;
    FlipperGotchiStorageLog* telemetry_log;
    FlipperGotchiStorageLog* windows_log;
    FlipperGotchiStorageLog* module_log;
    FlipperGotchiChannelScheduler scheduler;
    FlipperGotchiModuleConfig module_config;
    FlipperGotchiWindowStats window;
    volatile bool stop_requested;
    bool running;
    FlipperGotchiModuleKind selected_module;
    FlipperGotchiModuleKind running_module;
    uint32_t telemetry_events;
    uint32_t unique_bssids;
    uint32_t windows;
    uint32_t last_score_x100;
    uint32_t cycle_count;
    uint32_t dwell_ms;
    uint8_t active_channel;
    char active_mode[FLIPPERGOTCHI_MODE_SIZE];
    char active_strategy[FLIPPERGOTCHI_STRATEGY_SIZE];
    char line_buf[FLIPPERGOTCHI_LINE_SIZE];
    char escaped_ssid[128];
    char escaped_bssid[40];
    char telemetry_json[768];
    char window_json[768];
    char module_json[512];
    size_t line_len;
    uint32_t seen_bssid_hashes[FLIPPERGOTCHI_SEEN_BSSID_HASH_COUNT];
    size_t seen_bssid_hash_count;
} FlipperGotchiApp;

static const char* flippergotchi_path_label(const char* path) {
    if(!path || path[0] == '\0') return "";
    const char* slash = strrchr(path, '/');
    return slash ? slash + 1 : path;
}

static void flippergotchi_model_set_status(
    FlipperGotchiApp* app,
    FlipperGotchiRunState state,
    const char* status) {
    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->state = state;
            snprintf(model->status, sizeof(model->status), "%s", status ? status : "");
            snprintf(
                model->raw_label,
                sizeof(model->raw_label),
                "%s",
                flippergotchi_path_label(flippergotchi_storage_log_path(app->raw_log)));
            snprintf(
                model->json_label,
                sizeof(model->json_label),
                "%s",
                flippergotchi_path_label(flippergotchi_storage_log_path(app->telemetry_log)));
        },
        true);
}

static void flippergotchi_model_reset_counts(FlipperGotchiApp* app) {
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
            model->selected_module = app->selected_module;
            model->running_module = app->running_module;
            snprintf(model->mode, sizeof(model->mode), "idle");
            snprintf(
                model->module,
                sizeof(model->module),
                "%s",
                flippergotchi_module_short_name(app->selected_module));
            snprintf(
                model->strategy,
                sizeof(model->strategy),
                "%s",
                flippergotchi_module_strategy(app->selected_module));
            model->last_rx[0] = '\0';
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

static void flippergotchi_json_escape(char* dest, size_t dest_size, const char* src) {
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

static const char*
    flippergotchi_telemetry_kind_name(FlipperGotchiTelemetryKind kind) {
    switch(kind) {
    case FlipperGotchiTelemetryKindBeacon:
        return "beacon";
    case FlipperGotchiTelemetryKindScanAp:
        return "scan_ap";
    case FlipperGotchiTelemetryKindCsiSummary:
        return "csi_summary";
    default:
        return "unknown";
    }
}

static bool flippergotchi_telemetry_is_ap_event(const FlipperGotchiTelemetry* telemetry) {
    if(!telemetry) return false;

    return telemetry->kind == FlipperGotchiTelemetryKindBeacon ||
           telemetry->kind == FlipperGotchiTelemetryKindScanAp;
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

static uint32_t flippergotchi_hash_bssid(const char* bssid) {
    uint32_t hash = 2166136261UL;
    for(size_t i = 0; bssid && bssid[i] != '\0'; i++) {
        char c = flippergotchi_ascii_lower(bssid[i]);
        if(c == ':') continue;
        hash ^= (uint8_t)c;
        hash *= 16777619UL;
    }
    return hash ? hash : 1UL;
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

static void flippergotchi_window_reset_locked(FlipperGotchiApp* app) {
    memset(&app->window, 0, sizeof(app->window));
}

static void flippergotchi_window_start_locked(
    FlipperGotchiApp* app,
    uint8_t channel,
    uint32_t dwell_ms,
    uint32_t cycle_count) {
    flippergotchi_window_reset_locked(app);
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

    if(flippergotchi_contains_case_insensitive(line, "probe")) {
        app->window.probes++;
    }
    if(flippergotchi_contains_case_insensitive(line, "data")) {
        app->window.data_frames++;
    }
    if(flippergotchi_contains_case_insensitive(line, "eapol")) {
        app->window.eapol++;
    }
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

static void flippergotchi_write_telemetry_locked(
    FlipperGotchiApp* app,
    const FlipperGotchiTelemetry* telemetry) {
    if(!flippergotchi_storage_log_is_open(app->telemetry_log)) return;

    flippergotchi_json_escape(app->escaped_ssid, sizeof(app->escaped_ssid), telemetry->ssid);
    flippergotchi_json_escape(app->escaped_bssid, sizeof(app->escaped_bssid), telemetry->bssid);

    int len = snprintf(
        app->telemetry_json,
        sizeof(app->telemetry_json),
        "{\"type\":\"event\",\"kind\":\"%s\",\"tick\":%lu,\"cycle\":%lu,"
        "\"module\":\"%s\",\"strategy\":\"%s\",\"stage\":\"%s\",\"active_channel\":%u,"
        "\"reported_channel\":%d,\"channel\":%d,\"channel_mismatch\":%s,"
        "\"rssi\":%d,\"bssid\":\"%s\",\"ssid\":\"%s\",\"dwell_ms\":%lu,"
        "\"csi_len\":%d,\"csi_amp_mean_x100\":%d,\"csi_amp_std_x100\":%d,"
        "\"noise_floor\":%d,\"first_word_invalid\":%s}\n",
        flippergotchi_telemetry_kind_name(telemetry->kind),
        (unsigned long)furi_get_tick(),
        (unsigned long)app->cycle_count,
        flippergotchi_module_name(app->running_module),
        app->active_strategy,
        app->active_mode,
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
        telemetry->csi_first_word_invalid ? "true" : "false");

    if(len > 0) {
        size_t to_write = (size_t)len;
        if(to_write >= sizeof(app->telemetry_json)) to_write = sizeof(app->telemetry_json) - 1;
        flippergotchi_storage_log_write(
            app->telemetry_log, (const uint8_t*)app->telemetry_json, to_write);
    }
}

static void flippergotchi_window_finish_locked(FlipperGotchiApp* app, const char* reason) {
    if(!app->window.active) return;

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
        .data_frames = app->window.data_frames,
        .eapol = app->window.eapol,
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

        int len = snprintf(
            app->window_json,
            sizeof(app->window_json),
            "{\"type\":\"window\",\"tick\":%lu,\"cycle\":%lu,\"module\":\"%s\","
            "\"strategy\":\"%s\",\"mode\":\"sniff\","
            "\"ch\":%u,\"active_channel\":%u,\"dwell_s\":%lu,\"aps_seen\":%u,"
            "\"new_aps\":%u,\"new_in_window\":%u,\"new_in_session\":%u,\"known_repeat\":%u,"
            "\"beacons\":%u,\"probes\":%u,\"data_frames\":%u,\"eapol\":%u,"
            "\"rssi_mean\":%d,\"rssi_min\":%d,\"rssi_max\":%d,"
            "\"score_yield_x100\":%lu,\"score_novelty_x100\":%lu,"
            "\"score_rssi_x100\":%lu,\"score_explore_x100\":%lu,"
            "\"score_coverage_x100\":%lu,\"penalty_recent_x100\":%lu,"
            "\"penalty_repeat_x100\":%lu,"
            "\"score\":%lu.%02lu,\"score_x100\":%lu,\"reason\":\"%s\","
            "\"choice_reason\":\"%s\"}\n",
            (unsigned long)furi_get_tick(),
            (unsigned long)app->window.cycle_count,
            flippergotchi_module_name(app->running_module),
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
            window.data_frames,
            window.eapol,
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
            flippergotchi_channel_scheduler_choice_reason(&app->scheduler));

        if(len > 0) {
            size_t to_write = (size_t)len;
            if(to_write >= sizeof(app->window_json)) to_write = sizeof(app->window_json) - 1;
            flippergotchi_storage_log_write(
                app->windows_log, (const uint8_t*)app->window_json, to_write);
        }
    }

    flippergotchi_window_reset_locked(app);
}

static void flippergotchi_process_line_locked(FlipperGotchiApp* app, const char* line) {
    flippergotchi_window_observe_line_hint_locked(app, line);

    FlipperGotchiTelemetry telemetry;
    if(!flippergotchi_telemetry_parse_line(line, &telemetry)) return;

    if(flippergotchi_telemetry_is_ap_event(&telemetry)) {
        flippergotchi_channel_scheduler_observe(&app->scheduler, &telemetry);
        bool globally_new_ap = flippergotchi_remember_bssid_locked(app, telemetry.bssid);
        flippergotchi_window_observe_locked(app, &telemetry, globally_new_ap);
    }
    app->telemetry_events++;
    flippergotchi_write_telemetry_locked(app, &telemetry);
}

static void flippergotchi_process_rx_lines_locked(
    FlipperGotchiApp* app,
    const uint8_t* data,
    size_t len) {
    for(size_t i = 0; i < len; i++) {
        char c = (char)data[i];

        if(c == '\r') continue;

        if(c == '\n') {
            if(app->line_len > 0) {
                app->line_buf[app->line_len] = '\0';
                flippergotchi_process_line_locked(app, app->line_buf);
                app->line_len = 0;
            }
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
    uint32_t telemetry_events = 0;
    uint32_t unique_bssids = 0;
    uint32_t windows = 0;
    uint32_t last_score_x100 = 0;
    uint32_t cycle_count = 0;
    uint32_t dwell_ms = 0;
    uint8_t active_channel = 0;
    FlipperGotchiModuleKind running_module = FlipperGotchiModuleKindAutoAgent;
    char active_mode[FLIPPERGOTCHI_MODE_SIZE];
    char active_strategy[FLIPPERGOTCHI_STRATEGY_SIZE];

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    if(app->running && flippergotchi_storage_log_is_open(app->raw_log)) {
        flippergotchi_storage_log_write(app->raw_log, data, len);
        wrote_raw = true;
    }
    if(app->running) {
        flippergotchi_process_rx_lines_locked(app, data, len);
    }
    telemetry_events = app->telemetry_events;
    unique_bssids = app->unique_bssids;
    windows = app->windows;
    last_score_x100 = app->last_score_x100;
    cycle_count = app->cycle_count;
    dwell_ms = app->dwell_ms;
    active_channel = app->active_channel;
    running_module = app->running_module;
    snprintf(active_mode, sizeof(active_mode), "%s", app->active_mode);
    snprintf(active_strategy, sizeof(active_strategy), "%s", app->active_strategy);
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
            model->running_module = running_module;
            snprintf(model->mode, sizeof(model->mode), "%s", active_mode);
            snprintf(
                model->module,
                sizeof(model->module),
                "%s",
                flippergotchi_module_short_name(running_module));
            snprintf(model->strategy, sizeof(model->strategy), "%s", active_strategy);
            flippergotchi_copy_printable_tail(
                model->last_rx, sizeof(model->last_rx), data, len);
            if(!wrote_raw && model->state == FlipperGotchiRunStateRunning) {
                snprintf(model->status, sizeof(model->status), "RX only, log closed");
            }
        },
        true);
}

static bool flippergotchi_tx_line(FlipperGotchiApp* app, const char* line) {
    bool sent = false;

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    if(app->uart) {
        sent = flippergotchi_uart_link_tx_line(app->uart, line);
    }
    furi_mutex_release(app->io_mutex);

    return sent;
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
    snprintf(app->active_mode, sizeof(app->active_mode), "%s", mode ? mode : "");
    furi_mutex_release(app->io_mutex);

    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->active_channel = channel;
            model->dwell_ms = dwell_ms;
            model->cycle_count = cycle_count;
            snprintf(model->mode, sizeof(model->mode), "%s", mode ? mode : "");
            snprintf(model->status, sizeof(model->status), "%s", status ? status : "");
        },
        true);
}

static void flippergotchi_write_module_metadata_locked(FlipperGotchiApp* app, const char* phase) {
    if(!flippergotchi_storage_log_is_open(app->module_log)) return;

    const FlipperGotchiModuleDescriptor* descriptor =
        flippergotchi_module_descriptor(app->running_module);
    int len = snprintf(
        app->module_json,
        sizeof(app->module_json),
        "{\"type\":\"module\",\"phase\":\"%s\",\"tick\":%lu,\"cycle\":%lu,"
        "\"module\":\"%s\",\"strategy\":\"%s\",\"active_rf\":%s,\"runnable\":%s,"
        "\"requires_allowlist\":%s,\"allowlist_ok\":%s,"
        "\"raw_log\":\"%s\",\"telemetry_log\":\"%s\",\"windows_log\":\"%s\"}\n",
        phase ? phase : "",
        (unsigned long)furi_get_tick(),
        (unsigned long)app->cycle_count,
        descriptor->name,
        descriptor->strategy,
        descriptor->active_rf ? "true" : "false",
        descriptor->runnable ? "true" : "false",
        descriptor->requires_allowlist ? "true" : "false",
        app->module_config.allowlist_ok ? "true" : "false",
        flippergotchi_storage_log_is_open(app->raw_log) ?
            flippergotchi_storage_log_path(app->raw_log) :
            "",
        flippergotchi_storage_log_is_open(app->telemetry_log) ?
            flippergotchi_storage_log_path(app->telemetry_log) :
            "",
        flippergotchi_storage_log_is_open(app->windows_log) ?
            flippergotchi_storage_log_path(app->windows_log) :
            "");

    if(len <= 0) return;

    size_t to_write = (size_t)len;
    if(to_write >= sizeof(app->module_json)) to_write = sizeof(app->module_json) - 1;
    flippergotchi_storage_log_write(app->module_log, (const uint8_t*)app->module_json, to_write);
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

static int32_t flippergotchi_active_trial_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiActiveTrialPlan plan;
    char reason[FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE];

    if(!flippergotchi_active_trials_build_plan(&plan, reason, sizeof(reason))) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, reason);
        return 0;
    }

    uint32_t cycle_count = 0;
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    furi_mutex_release(app->io_mutex);

    flippergotchi_active_trials_write_log(
        app->module_log, &plan, "armed", cycle_count, furi_get_tick(), "operator started");

    flippergotchi_set_stage(
        app, "trial-chan", plan.channel, plan.trial_ms, cycle_count, "Setting lab channel");
    flippergotchi_tx_line(app, plan.channel_command);
    if(flippergotchi_wait_or_stop(app, flippergotchi_automation_channel_settle_ms())) {
        flippergotchi_active_trials_write_log(
            app->module_log,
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
        app->module_log,
        &plan,
        "start",
        cycle_count,
        furi_get_tick(),
        "bounded lab AP trial");
    flippergotchi_tx_line(app, plan.trial_command);

    bool stop_waiting = flippergotchi_wait_or_stop(app, plan.trial_ms);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);
    flippergotchi_active_trials_write_log(
        app->module_log,
        &plan,
        stop_waiting ? "stopped" : "complete",
        cycle_count,
        furi_get_tick(),
        stop_waiting ? "operator stop" : "time limit reached");

    flippergotchi_model_set_status(
        app, FlipperGotchiRunStateRunning, stop_waiting ? "Trial stopped" : "Trial done, OK close");
    return 0;
}

static int32_t flippergotchi_module_command_worker(void* context) {
    FlipperGotchiApp* app = context;
    FlipperGotchiModuleKind module = app->running_module;
    const char* command = flippergotchi_module_command(module);

    if(!command || command[0] == '\0') {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "No UART command configured");
        return 0;
    }

    uint32_t cycle_count = 0;
    uint32_t dwell_ms = flippergotchi_module_dwell_ms(module);
    uint8_t channel = 0;

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->cycle_count++;
    cycle_count = app->cycle_count;
    if(flippergotchi_module_uses_scheduler(module)) {
        channel = flippergotchi_channel_scheduler_current(&app->scheduler);
        dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
    }
    furi_mutex_release(app->io_mutex);

    if(flippergotchi_module_uses_scheduler(module)) {
        if(channel == 0) {
            flippergotchi_model_set_status(
                app, FlipperGotchiRunStateError, "Run AP Scan for channels");
            return 0;
        }

        char channel_command[24];
        snprintf(channel_command, sizeof(channel_command), "channel -s %u", channel);
        flippergotchi_set_stage(app, "channel", channel, dwell_ms, cycle_count, "Setting channel");
        flippergotchi_tx_line(app, channel_command);
        if(flippergotchi_wait_or_stop(app, flippergotchi_automation_channel_settle_ms())) {
            return 0;
        }
    } else if(dwell_ms == 0) {
        dwell_ms = 5000;
    }

    flippergotchi_set_stage(app, command, channel, dwell_ms, cycle_count, command);
    if(flippergotchi_module_writes_windows(module)) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_channel_scheduler_mark_visit(&app->scheduler, channel);
        flippergotchi_window_start_locked(app, channel, dwell_ms, cycle_count);
        furi_mutex_release(app->io_mutex);
    }

    flippergotchi_tx_line(app, command);
    bool stop_waiting = flippergotchi_wait_or_stop(app, dwell_ms);
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);

    if(flippergotchi_module_writes_windows(module)) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        flippergotchi_window_finish_locked(app, stop_waiting ? "stop" : "module-complete");
        if(!stop_waiting) {
            uint8_t next_channel = flippergotchi_channel_scheduler_next(&app->scheduler);
            app->active_channel = next_channel;
            app->dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
        }
        furi_mutex_release(app->io_mutex);
    }

    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        stop_waiting ? "Module stopped" : "Module done, OK close");
    return 0;
}

static int32_t flippergotchi_automation_worker(void* context) {
    FlipperGotchiApp* app = context;
    if(app->running_module == FlipperGotchiModuleKindActiveDeauthTrial) {
        return flippergotchi_active_trial_worker(context);
    }

    if(app->running_module != FlipperGotchiModuleKindAutoAgent &&
       app->running_module != FlipperGotchiModuleKindSchedulerBenchmark) {
        return flippergotchi_module_command_worker(context);
    }

    size_t stage_count = 0;
    const FlipperGotchiAutomationStage* stages =
        flippergotchi_automation_default_sequence(&stage_count);

    while(!app->stop_requested) {
        uint32_t cycle_count = 0;

        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->cycle_count++;
        cycle_count = app->cycle_count;
        furi_mutex_release(app->io_mutex);

        for(size_t i = 0; i < stage_count && !app->stop_requested; i++) {
            const FlipperGotchiAutomationStage* stage = &stages[i];
            uint32_t dwell_ms = stage->dwell_ms;
            uint8_t channel = 0;
            bool is_sniff_stage =
                strcmp(stage->command, flippergotchi_automation_default_sniff_command()) == 0;

            if(is_sniff_stage) {
                furi_mutex_acquire(app->io_mutex, FuriWaitForever);
                channel = flippergotchi_channel_scheduler_current(&app->scheduler);
                dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
                if(channel > 0) {
                    flippergotchi_channel_scheduler_mark_visit(&app->scheduler, channel);
                }
                furi_mutex_release(app->io_mutex);

                if(channel == 0) {
                    flippergotchi_set_stage(
                        app, "wait-scan", 0, dwell_ms, cycle_count, "No channel candidates");
                    if(flippergotchi_wait_or_stop(app, 1000)) break;
                    continue;
                }

                char channel_command[24];
                snprintf(channel_command, sizeof(channel_command), "channel -s %u", channel);
                flippergotchi_set_stage(
                    app, "channel", channel, dwell_ms, cycle_count, "Setting channel");
                flippergotchi_tx_line(app, channel_command);
                if(flippergotchi_wait_or_stop(
                       app, flippergotchi_automation_channel_settle_ms())) {
                    break;
                }
            }

            flippergotchi_set_stage(
                app, stage->command, channel, dwell_ms, cycle_count, stage->command);
            if(is_sniff_stage) {
                furi_mutex_acquire(app->io_mutex, FuriWaitForever);
                flippergotchi_window_start_locked(app, channel, dwell_ms, cycle_count);
                furi_mutex_release(app->io_mutex);
            }
            flippergotchi_tx_line(app, stage->command);

            bool stop_waiting = flippergotchi_wait_or_stop(app, dwell_ms);
            if(is_sniff_stage) {
                uint8_t next_channel = channel;
                uint32_t next_dwell = dwell_ms;
                uint32_t windows = 0;
                uint32_t last_score_x100 = 0;
                furi_mutex_acquire(app->io_mutex, FuriWaitForever);
                flippergotchi_window_finish_locked(app, stop_waiting ? "stop" : "complete");
                if(!stop_waiting) {
                    next_channel = flippergotchi_channel_scheduler_next(&app->scheduler);
                    next_dwell = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
                    app->active_channel = next_channel;
                    app->dwell_ms = next_dwell;
                }
                windows = app->windows;
                last_score_x100 = app->last_score_x100;
                furi_mutex_release(app->io_mutex);

                with_view_model(
                    app->view,
                    FlipperGotchiViewModel * model,
                    {
                        model->windows = windows;
                        model->last_score_x100 = last_score_x100;
                        model->active_channel = next_channel;
                        model->dwell_ms = next_dwell;
                    },
                    true);
            }

            if(stop_waiting) break;
        }
    }

    return 0;
}

static bool flippergotchi_module_allowlist_ready(
    FlipperGotchiModuleKind module,
    char* reason,
    size_t reason_size) {
    if(!flippergotchi_module_requires_allowlist(module)) {
        if(reason_size) snprintf(reason, reason_size, "ready");
        return true;
    }

    if(module == FlipperGotchiModuleKindActiveDeauthTrial) {
        FlipperGotchiActiveTrialPlan plan;
        return flippergotchi_active_trials_build_plan(&plan, reason, reason_size);
    }

    return flippergotchi_active_trials_target_configured(reason, reason_size);
}

static void flippergotchi_start_run(FlipperGotchiApp* app, FlipperGotchiModuleKind module) {
    if(!app->uart) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "UART unavailable");
        return;
    }

    if(!flippergotchi_module_is_runnable(module)) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Module not configured");
        return;
    }

    if(!flippergotchi_automation_is_enabled()) {
        flippergotchi_model_set_status(app, FlipperGotchiRunStateError, "Automation disabled");
        return;
    }

    bool allowlist_ok = true;
    if(flippergotchi_module_requires_allowlist(module)) {
        char reason[FLIPPERGOTCHI_ACTIVE_TRIAL_REASON_SIZE];
        allowlist_ok = flippergotchi_module_allowlist_ready(module, reason, sizeof(reason));
        if(!allowlist_ok) {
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
    app->unique_bssids = 0;
    app->windows = 0;
    app->last_score_x100 = 0;
    app->cycle_count = 0;
    app->line_len = 0;
    app->running_module = module;
    flippergotchi_module_config_init(&app->module_config, module);
    app->module_config.allowlist_ok = allowlist_ok;
    app->seen_bssid_hash_count = 0;
    flippergotchi_window_reset_locked(app);
    app->active_channel = flippergotchi_channel_scheduler_current(&app->scheduler);
    app->dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
    snprintf(app->active_mode, sizeof(app->active_mode), "starting");
    snprintf(
        app->active_strategy,
        sizeof(app->active_strategy),
        "%s",
        flippergotchi_module_strategy(module));

    bool ready = flippergotchi_storage_log_ensure_dirs(app->raw_log) &&
                 flippergotchi_storage_log_open_unique_ext(
                     app->raw_log, FLIPPERGOTCHI_LOG_FOLDER, FLIPPERGOTCHI_RAW_PREFIX, "log") &&
                 flippergotchi_storage_log_open_unique_ext(
                     app->telemetry_log,
                     FLIPPERGOTCHI_TELEMETRY_FOLDER,
                     FLIPPERGOTCHI_TELEMETRY_PREFIX,
                     "jsonl");
    if(ready) {
        ready = flippergotchi_storage_log_open_unique_ext(
            app->module_log, FLIPPERGOTCHI_MODULES_FOLDER, FLIPPERGOTCHI_MODULE_PREFIX, "jsonl");
    }
    if(ready && flippergotchi_module_writes_windows(module)) {
        ready = flippergotchi_storage_log_open_unique_ext(
            app->windows_log, FLIPPERGOTCHI_WINDOWS_FOLDER, FLIPPERGOTCHI_WINDOWS_PREFIX, "jsonl");
    }

    if(ready) {
        flippergotchi_write_module_metadata_locked(app, "start");
        app->running = true;
    }
    furi_mutex_release(app->io_mutex);

    if(!ready) {
        flippergotchi_storage_log_close(app->raw_log);
        flippergotchi_storage_log_close(app->telemetry_log);
        flippergotchi_storage_log_close(app->windows_log);
        flippergotchi_storage_log_close(app->module_log);
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateError, "Cannot open SD logs");
        return;
    }

    flippergotchi_model_reset_counts(app);
    flippergotchi_model_set_status(
        app,
        FlipperGotchiRunStateRunning,
        flippergotchi_module_name(module));

    app->automation_thread =
        furi_thread_alloc_ex("FgAuto", 4096, flippergotchi_automation_worker, app);
    if(!app->automation_thread) {
        furi_mutex_acquire(app->io_mutex, FuriWaitForever);
        app->running = false;
        flippergotchi_storage_log_close(app->raw_log);
        flippergotchi_storage_log_close(app->telemetry_log);
        flippergotchi_storage_log_close(app->windows_log);
        flippergotchi_storage_log_close(app->module_log);
        furi_mutex_release(app->io_mutex);
        flippergotchi_model_set_status(
            app, FlipperGotchiRunStateError, "Worker alloc failed");
        return;
    }

    furi_thread_start(app->automation_thread);
}

static void flippergotchi_start_selected_module(FlipperGotchiApp* app) {
    flippergotchi_start_run(app, app->selected_module);
}

static void flippergotchi_stop_run(FlipperGotchiApp* app) {
    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    bool was_running = app->running;
    app->stop_requested = true;
    furi_mutex_release(app->io_mutex);

    if(!was_running) return;

    flippergotchi_model_set_status(
        app, FlipperGotchiRunStateStopping, "Stopping run");
    flippergotchi_tx_line(app, FLIPPERGOTCHI_STOP_COMMAND);

    if(app->automation_thread) {
        furi_thread_join(app->automation_thread);
        furi_thread_free(app->automation_thread);
        app->automation_thread = NULL;
    }

    furi_mutex_acquire(app->io_mutex, FuriWaitForever);
    app->running = false;
    flippergotchi_window_finish_locked(app, "stop");
    flippergotchi_write_module_metadata_locked(app, "stop");
    flippergotchi_storage_log_close(app->raw_log);
    flippergotchi_storage_log_close(app->telemetry_log);
    flippergotchi_storage_log_close(app->windows_log);
    flippergotchi_storage_log_close(app->module_log);
    furi_mutex_release(app->io_mutex);

    flippergotchi_model_set_status(
        app, FlipperGotchiRunStateIdle, "Stopped, logs closed");
}

static void flippergotchi_draw_callback(Canvas* canvas, void* context) {
    FlipperGotchiViewModel* model = context;

    canvas_clear(canvas);
    canvas_set_color(canvas, ColorBlack);

    canvas_set_font(canvas, FontPrimary);
    canvas_draw_str(canvas, 2, 10, "FlipperGotchi v0.5");

    canvas_set_font(canvas, FontSecondary);
    canvas_draw_str(canvas, 2, 21, model->status);

    char line[96];
    snprintf(
        line,
        sizeof(line),
        "%s/%s ch:%u dwell:%lus",
        model->module,
        model->mode,
        model->active_channel,
        (unsigned long)(model->dwell_ms / 1000));
    canvas_draw_str(canvas, 2, 32, line);

    snprintf(
        line,
        sizeof(line),
        "RX:%lu  AP lines:%lu  BSSID:%lu",
        (unsigned long)model->rx_bytes,
        (unsigned long)model->telemetry_events,
        (unsigned long)model->unique_bssids);
    canvas_draw_str(canvas, 2, 43, line);

    snprintf(
        line,
        sizeof(line),
        "Cycle:%lu Win:%lu Score:%lu.%02lu",
        (unsigned long)model->cycle_count,
        (unsigned long)model->windows,
        (unsigned long)(model->last_score_x100 / 100U),
        (unsigned long)(model->last_score_x100 % 100U));
    canvas_draw_str(canvas, 2, 54, line);

    if(model->state == FlipperGotchiRunStateRunning ||
       model->state == FlipperGotchiRunStateStopping) {
        elements_button_center(canvas, "Stop");
    } else {
        elements_button_left(canvas, "Prev");
        elements_button_center(canvas, "Start");
        elements_button_right(canvas, "Next");
    }
}

static void flippergotchi_select_module(FlipperGotchiApp* app, FlipperGotchiModuleKind module) {
    app->selected_module = module;
    flippergotchi_module_config_init(&app->module_config, module);

    with_view_model(
        app->view,
        FlipperGotchiViewModel * model,
        {
            model->selected_module = module;
            model->running_module = module;
            snprintf(
                model->module,
                sizeof(model->module),
                "%s",
                flippergotchi_module_short_name(module));
            snprintf(
                model->strategy,
                sizeof(model->strategy),
                "%s",
                flippergotchi_module_strategy(module));
            snprintf(model->mode, sizeof(model->mode), "idle");
            snprintf(model->status, sizeof(model->status), "%s", flippergotchi_module_name(module));
        },
        true);
}

static bool flippergotchi_input_callback(InputEvent* event, void* context) {
    FlipperGotchiApp* app = context;

    if(event->type != InputTypeShort) return false;

    if(event->key == InputKeyOk) {
        if(app->running) {
            flippergotchi_stop_run(app);
        } else {
            flippergotchi_start_selected_module(app);
        }
        return true;
    }

    if(event->key == InputKeyRight && !app->running) {
        flippergotchi_select_module(app, flippergotchi_module_next(app->selected_module));
        return true;
    }

    if(event->key == InputKeyLeft && !app->running) {
        flippergotchi_select_module(app, flippergotchi_module_previous(app->selected_module));
        return true;
    }

    if(event->key == InputKeyBack) {
        if(app->running) {
            flippergotchi_stop_run(app);
        }
        view_dispatcher_stop(app->view_dispatcher);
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
    app->io_mutex = furi_mutex_alloc(FuriMutexTypeNormal);
    app->raw_log = flippergotchi_storage_log_alloc(app->storage);
    app->telemetry_log = flippergotchi_storage_log_alloc(app->storage);
    app->windows_log = flippergotchi_storage_log_alloc(app->storage);
    app->module_log = flippergotchi_storage_log_alloc(app->storage);
    app->running = false;
    app->stop_requested = false;
    app->selected_module = FlipperGotchiModuleKindAutoAgent;
    app->running_module = FlipperGotchiModuleKindAutoAgent;
    flippergotchi_module_config_init(&app->module_config, app->selected_module);
    flippergotchi_channel_scheduler_init(&app->scheduler);
    app->active_channel = flippergotchi_channel_scheduler_current(&app->scheduler);
    app->dwell_ms = flippergotchi_channel_scheduler_dwell_ms(&app->scheduler);
    snprintf(app->active_mode, sizeof(app->active_mode), "idle");
    snprintf(
        app->active_strategy,
        sizeof(app->active_strategy),
        "%s",
        flippergotchi_module_strategy(app->selected_module));

    view_set_draw_callback(app->view, flippergotchi_draw_callback);
    view_set_input_callback(app->view, flippergotchi_input_callback);
    view_set_context(app->view, app);
    view_allocate_model(app->view, ViewModelTypeLocking, sizeof(FlipperGotchiViewModel));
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
            model->selected_module = app->selected_module;
            model->running_module = app->running_module;
            snprintf(model->mode, sizeof(model->mode), "idle");
            snprintf(
                model->module,
                sizeof(model->module),
                "%s",
                flippergotchi_module_short_name(app->selected_module));
            snprintf(
                model->strategy,
                sizeof(model->strategy),
                "%s",
                flippergotchi_module_strategy(app->selected_module));
            snprintf(model->status, sizeof(model->status), "Select module, OK start");
            model->raw_label[0] = '\0';
            model->json_label[0] = '\0';
            model->last_rx[0] = '\0';
        },
        true);

    view_dispatcher_attach_to_gui(app->view_dispatcher, app->gui, ViewDispatcherTypeFullscreen);
    view_dispatcher_set_navigation_event_callback(
        app->view_dispatcher, flippergotchi_navigation_callback);
    view_dispatcher_set_event_callback_context(app->view_dispatcher, app);
    view_dispatcher_add_view(app->view_dispatcher, 0, app->view);
    view_dispatcher_switch_to_view(app->view_dispatcher, 0);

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

    if(app->running) {
        flippergotchi_stop_run(app);
    }

    if(app->uart) {
        flippergotchi_uart_link_set_rx_callback(app->uart, NULL, NULL);
        flippergotchi_uart_link_free(app->uart);
    }

    flippergotchi_storage_log_free(app->raw_log);
    flippergotchi_storage_log_free(app->telemetry_log);
    flippergotchi_storage_log_free(app->windows_log);
    flippergotchi_storage_log_free(app->module_log);

    view_dispatcher_remove_view(app->view_dispatcher, 0);
    view_dispatcher_free(app->view_dispatcher);
    view_free(app->view);

    furi_mutex_free(app->io_mutex);

    furi_record_close(RECORD_STORAGE);
    furi_record_close(RECORD_GUI);

    free(app);
}

int32_t flippergotchi_app(void* p) {
    UNUSED(p);

    Expansion* expansion = furi_record_open(RECORD_EXPANSION);
    expansion_disable(expansion);

    bool otg_was_enabled = furi_hal_power_is_otg_enabled();
    uint8_t attempts = 0;
    while(!furi_hal_power_is_otg_enabled() && attempts++ < 5) {
        furi_hal_power_enable_otg();
        furi_delay_ms(10);
    }
    furi_delay_ms(200);

    FlipperGotchiApp* app = flippergotchi_app_alloc();
    if(app) {
        view_dispatcher_run(app->view_dispatcher);
        flippergotchi_app_free(app);
    } else {
        FURI_LOG_E(TAG, "Failed to allocate app");
    }

    if(furi_hal_power_is_otg_enabled() && !otg_was_enabled) {
        furi_hal_power_disable_otg();
    }

    expansion_enable(expansion);
    furi_record_close(RECORD_EXPANSION);

    return 0;
}
