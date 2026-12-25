/*
 * FlipperGotchi RF benchmark firmware — shared ESP32-S2 / ESP32-S3 build.
 *
 * Passive Wi-Fi receive benchmark for the E05-E10 campaign (docs/
 * rf_characterization_campaign.md). It never associates, never transmits, and
 * never joins a network: it only puts the radio in promiscuous receive mode on
 * one channel and counts frames / RSSI during a fixed observation window.
 *
 * Line protocol over USB CDC at 115200 baud (one reply per command):
 *   RBINFO
 *     -> RBINFO CHIP:<chip> FW:rf-benchmark-1 PROTO:1 MODE:rx
 *   RBCAPS
 *     -> RBCAPS CHIP:<chip> WIFI:1 PROMISC:1 CSI:1 CHANNELS:1-14
 *   RBSTART channel=<1-14> duration_ms=<100-3600000>
 *     -> RBSTARTED CHANNEL:<ch> DURATION_MS:<ms>
 *     -> RBERR BUSY | RBERR ARG
 *   RBSTAT
 *     -> RBSTAT STATE:<IDLE|RUNNING|DONE> CHANNEL:<ch> ELAPSED_MS:<ms>
 *        DURATION_MS:<ms> FRAMES:<n> MGMT:<n> RSSI_MIN:<n> RSSI_MAX:<n>
 *        RSSI_SUM:<n> CSI_FRAMES:<n>
 *   RBHIST
 *     -> RBHIST N:101 BINS:<c0>,<c1>,...,<c100>   (bin i = RSSI -100+i dBm)
 *   RBCSI
 *     -> RBCSI STATE:<IDLE|RUNNING|DONE> CHANNEL:<ch> CSI_OK:<0|1> CSI_ERR:<n>
 *        CSI_FRAMES:<n> CSI_LEN_LAST:<bytes> SUBC_SUM:<n> AMP_MEAN:<f>
 *        AMP_MIN:<f> AMP_MAX:<f> AMP_SUM:<f> RSSI_MIN:<n> RSSI_MAX:<n>
 *        RSSI_SUM:<n>
 *   RBSTOP
 *     -> RBSTAT ... (state DONE)
 *   RBRESET
 *     -> RBRESET OK
 *   RBHELP
 *     -> RBHELP CMD:RBINFO,RBCAPS,RBSTART,RBSTOP,RBSTAT,RBHIST,RBCSI,RBRESET
 *
 * When a run finishes on its own the firmware prints one asynchronous line:
 *   RBDONE CHANNEL:<ch> ELAPSED_MS:<ms> FRAMES:<n>
 *
 * Build: tools/build_rf_benchmark.ps1 (arduino-cli, esp32 core 2.0.11).
 * Flashing requires explicit user approval (AGENTS.md).
 */

#include <Arduino.h>
#include <WiFi.h>
#include <math.h>
#include "esp_wifi.h"

static const char* FW_VERSION = "rf-benchmark-1";
static const uint32_t BAUD = 115200;
static const int RSSI_BINS = 101;          /* -100 .. 0 dBm */
static const int RSSI_OFFSET = 100;
static const uint32_t MIN_DURATION_MS = 100;
static const uint32_t MAX_DURATION_MS = 3600000UL;

enum RunState { ST_IDLE, ST_RUNNING, ST_DONE };

static portMUX_TYPE g_mux = portMUX_INITIALIZER_UNLOCKED;
static volatile RunState g_state = ST_IDLE;
static volatile uint32_t g_frames = 0;
static volatile uint32_t g_mgmt = 0;
static volatile uint32_t g_csi_frames = 0;
static volatile uint32_t g_csi_len_last = 0;
static volatile uint64_t g_csi_subc_sum = 0;
static volatile uint32_t g_csi_amp_min_q100 = 0;
static volatile uint32_t g_csi_amp_max_q100 = 0;
static volatile uint64_t g_csi_amp_sum_q100 = 0;
static volatile int32_t g_csi_rssi_min = 0;
static volatile int32_t g_csi_rssi_max = 0;
static volatile int64_t g_csi_rssi_sum = 0;
static bool g_csi_enabled = false;
static int32_t g_csi_err = 0;
static volatile int32_t g_rssi_min = 0;
static volatile int32_t g_rssi_max = 0;
static volatile int64_t g_rssi_sum = 0;
static volatile uint32_t g_hist[RSSI_BINS];
static volatile uint32_t g_channel = 1;
static volatile uint32_t g_duration_ms = 0;
static volatile uint32_t g_start_ms = 0;
static volatile uint32_t g_elapsed_ms = 0;
static volatile bool g_done_reported = false;
static bool g_wifi_started = false;

static const char* chip_name() {
#if CONFIG_IDF_TARGET_ESP32S3
    return "ESP32S3";
#elif CONFIG_IDF_TARGET_ESP32S2
    return "ESP32S2";
#else
    return "ESP32";
#endif
}

static void reset_counters() {
    portENTER_CRITICAL(&g_mux);
    g_frames = 0;
    g_mgmt = 0;
    g_csi_frames = 0;
    g_csi_len_last = 0;
    g_csi_subc_sum = 0;
    g_csi_amp_min_q100 = 0;
    g_csi_amp_max_q100 = 0;
    g_csi_amp_sum_q100 = 0;
    g_csi_rssi_min = 0;
    g_csi_rssi_max = 0;
    g_csi_rssi_sum = 0;
    g_rssi_min = 0;
    g_rssi_max = 0;
    g_rssi_sum = 0;
    for(int i = 0; i < RSSI_BINS; i++) g_hist[i] = 0;
    g_elapsed_ms = 0;
    portEXIT_CRITICAL(&g_mux);
}

/* Passive CSI receive callback (runs in the Wi-Fi task, not an ISR).
 * Computes per-packet mean subcarrier amplitude in fixed-point x100;
 * never stores or forwards raw CSI buffers. */
static void csi_cb(void* ctx, wifi_csi_info_t* data) {
    (void)ctx;
    if(!data || !data->buf || data->len < 2) return;
    if(g_state != ST_RUNNING) return;

    const int n_subc = (int)(data->len / 2);
    const int8_t* iq = data->buf;
    float amp_sum = 0.0f;
    for(int k = 0; k < n_subc; k++) {
        float im = (float)iq[2 * k];
        float re = (float)iq[2 * k + 1];
        amp_sum += sqrtf(re * re + im * im);
    }
    uint32_t pkt_amp_q100 = (uint32_t)((amp_sum / (float)n_subc) * 100.0f + 0.5f);
    int32_t rssi = (int32_t)data->rx_ctrl.rssi;

    portENTER_CRITICAL(&g_mux);
    if(g_state == ST_RUNNING) {
        if(g_csi_frames == 0) {
            g_csi_amp_min_q100 = pkt_amp_q100;
            g_csi_amp_max_q100 = pkt_amp_q100;
            g_csi_rssi_min = rssi;
            g_csi_rssi_max = rssi;
        } else {
            if(pkt_amp_q100 < g_csi_amp_min_q100) g_csi_amp_min_q100 = pkt_amp_q100;
            if(pkt_amp_q100 > g_csi_amp_max_q100) g_csi_amp_max_q100 = pkt_amp_q100;
            if(rssi < g_csi_rssi_min) g_csi_rssi_min = rssi;
            if(rssi > g_csi_rssi_max) g_csi_rssi_max = rssi;
        }
        g_csi_frames++;
        g_csi_len_last = (uint32_t)data->len;
        g_csi_subc_sum += (uint64_t)n_subc;
        g_csi_amp_sum_q100 += (uint64_t)pkt_amp_q100;
        g_csi_rssi_sum += (int64_t)rssi;
    }
    portEXIT_CRITICAL(&g_mux);
}

/* Wi-Fi driver callback runs in the Wi-Fi task, not an ISR. */
static void sniffer_cb(void* buf, wifi_promiscuous_pkt_type_t type) {
    if(!buf) return;
    const wifi_promiscuous_pkt_t* pkt = (const wifi_promiscuous_pkt_t*)buf;
    int rssi = (int)pkt->rx_ctrl.rssi;
    int bin = rssi + RSSI_OFFSET;
    if(bin < 0) bin = 0;
    if(bin >= RSSI_BINS) bin = RSSI_BINS - 1;

    portENTER_CRITICAL(&g_mux);
    if(g_frames == 0) {
        g_rssi_min = rssi;
        g_rssi_max = rssi;
    } else {
        if(rssi < g_rssi_min) g_rssi_min = rssi;
        if(rssi > g_rssi_max) g_rssi_max = rssi;
    }
    g_frames++;
    if(type == WIFI_PKT_MGMT) g_mgmt++;
    g_rssi_sum += rssi;
    g_hist[bin]++;
    portEXIT_CRITICAL(&g_mux);
}

static void ensure_wifi_started() {
    if(g_wifi_started) return;
    WiFi.mode(WIFI_STA);
    WiFi.disconnect();
    wifi_promiscuous_filter_t filter;
    filter.filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT |
                         WIFI_PROMIS_FILTER_MASK_DATA |
                         WIFI_PROMIS_FILTER_MASK_CTRL;
    esp_wifi_set_promiscuous_filter(&filter);
    esp_wifi_set_promiscuous_rx_cb(sniffer_cb);

    wifi_csi_config_t csi_cfg = {};
    csi_cfg.lltf_en = true;
    csi_cfg.htltf_en = true;
    csi_cfg.stbc_htltf2_en = true;
    csi_cfg.ltf_merge_en = true;
    csi_cfg.channel_filter_en = false;
    csi_cfg.manu_scale = false;
    csi_cfg.shift = 0;
    esp_err_t err_cfg = esp_wifi_set_csi_config(&csi_cfg);
    esp_err_t err_cb = (err_cfg == ESP_OK) ? esp_wifi_set_csi_rx_cb(csi_cb, NULL) : err_cfg;
    if(err_cb == ESP_OK) {
        g_csi_enabled = true;
        g_csi_err = 0;
    } else {
        g_csi_enabled = false;
        g_csi_err = (int32_t)err_cb;
    }
    g_wifi_started = true;
}

static void radio_stop() {
    if(g_wifi_started) {
        if(g_csi_enabled) esp_wifi_set_csi(false);
        esp_wifi_set_promiscuous(false);
    }
}

static void finish_run() {
    uint32_t elapsed = millis() - g_start_ms;
    portENTER_CRITICAL(&g_mux);
    if(g_state == ST_RUNNING) {
        g_elapsed_ms = elapsed;
        g_state = ST_DONE;
    }
    portEXIT_CRITICAL(&g_mux);
    radio_stop();
}

static void print_stat() {
    RunState state;
    uint32_t frames, mgmt, csi, elapsed, duration, channel;
    int32_t rmin, rmax;
    int64_t rsum;
    portENTER_CRITICAL(&g_mux);
    state = g_state;
    frames = g_frames;
    mgmt = g_mgmt;
    csi = g_csi_frames;
    elapsed = (state == ST_RUNNING) ? (millis() - g_start_ms) : g_elapsed_ms;
    duration = g_duration_ms;
    channel = g_channel;
    rmin = g_rssi_min;
    rmax = g_rssi_max;
    rsum = g_rssi_sum;
    portEXIT_CRITICAL(&g_mux);

    const char* state_name = (state == ST_RUNNING) ? "RUNNING" : (state == ST_DONE ? "DONE" : "IDLE");
    Serial.print(F("RBSTAT STATE:"));
    Serial.print(state_name);
    Serial.print(F(" CHANNEL:"));
    Serial.print(channel);
    Serial.print(F(" ELAPSED_MS:"));
    Serial.print(elapsed);
    Serial.print(F(" DURATION_MS:"));
    Serial.print(duration);
    Serial.print(F(" FRAMES:"));
    Serial.print(frames);
    Serial.print(F(" MGMT:"));
    Serial.print(mgmt);
    Serial.print(F(" RSSI_MIN:"));
    Serial.print(rmin);
    Serial.print(F(" RSSI_MAX:"));
    Serial.print(rmax);
    Serial.print(F(" RSSI_SUM:"));
    Serial.print(rsum);
    Serial.print(F(" CSI_FRAMES:"));
    Serial.println(csi);
}

static void print_hist() {
    uint32_t copy[RSSI_BINS];
    portENTER_CRITICAL(&g_mux);
    for(int i = 0; i < RSSI_BINS; i++) copy[i] = g_hist[i];
    portEXIT_CRITICAL(&g_mux);
    Serial.print(F("RBHIST N:"));
    Serial.print(RSSI_BINS);
    Serial.print(F(" BINS:"));
    for(int i = 0; i < RSSI_BINS; i++) {
        if(i) Serial.print(',');
        Serial.print(copy[i]);
    }
    Serial.println();
}

static void print_csi() {
    RunState state;
    uint32_t channel, csi_frames, len_last, amp_min_q, amp_max_q;
    uint64_t subc_sum, amp_sum_q;
    int32_t rmin, rmax, csi_err;
    int64_t rsum;
    bool csi_ok;
    portENTER_CRITICAL(&g_mux);
    state = g_state;
    channel = g_channel;
    csi_frames = g_csi_frames;
    len_last = g_csi_len_last;
    subc_sum = g_csi_subc_sum;
    amp_min_q = g_csi_amp_min_q100;
    amp_max_q = g_csi_amp_max_q100;
    amp_sum_q = g_csi_amp_sum_q100;
    rmin = g_csi_rssi_min;
    rmax = g_csi_rssi_max;
    rsum = g_csi_rssi_sum;
    csi_ok = g_csi_enabled;
    csi_err = g_csi_err;
    portEXIT_CRITICAL(&g_mux);

    double amp_sum = (double)amp_sum_q / 100.0;
    double amp_mean = (csi_frames > 0) ? (amp_sum / (double)csi_frames) : 0.0;
    double amp_min = (double)amp_min_q / 100.0;
    double amp_max = (double)amp_max_q / 100.0;
    const char* state_name = (state == ST_RUNNING) ? "RUNNING" : (state == ST_DONE ? "DONE" : "IDLE");
    Serial.print(F("RBCSI STATE:"));
    Serial.print(state_name);
    Serial.print(F(" CHANNEL:"));
    Serial.print(channel);
    Serial.print(F(" CSI_OK:"));
    Serial.print(csi_ok ? 1 : 0);
    Serial.print(F(" CSI_ERR:"));
    Serial.print(csi_err);
    Serial.print(F(" CSI_FRAMES:"));
    Serial.print(csi_frames);
    Serial.print(F(" CSI_LEN_LAST:"));
    Serial.print(len_last);
    Serial.print(F(" SUBC_SUM:"));
    Serial.print((unsigned long long)subc_sum);
    Serial.print(F(" AMP_MEAN:"));
    Serial.print(amp_mean, 2);
    Serial.print(F(" AMP_MIN:"));
    Serial.print(amp_min, 2);
    Serial.print(F(" AMP_MAX:"));
    Serial.print(amp_max, 2);
    Serial.print(F(" AMP_SUM:"));
    Serial.print(amp_sum, 2);
    Serial.print(F(" RSSI_MIN:"));
    Serial.print(rmin);
    Serial.print(F(" RSSI_MAX:"));
    Serial.print(rmax);
    Serial.print(F(" RSSI_SUM:"));
    Serial.println(rsum);
}

static void handle_start(const char* cmd) {
    int channel = 0;
    long duration = 0;
    if(sscanf(cmd, "RBSTART channel=%d duration_ms=%ld", &channel, &duration) != 2 ||
       channel < 1 || channel > 14 ||
       duration < (long)MIN_DURATION_MS || duration > (long)MAX_DURATION_MS) {
        Serial.println(F("RBERR ARG"));
        return;
    }
    RunState state;
    portENTER_CRITICAL(&g_mux);
    state = g_state;
    portEXIT_CRITICAL(&g_mux);
    if(state == ST_RUNNING) {
        Serial.println(F("RBERR BUSY"));
        return;
    }

    ensure_wifi_started();
    reset_counters();
    portENTER_CRITICAL(&g_mux);
    g_channel = (uint32_t)channel;
    g_duration_ms = (uint32_t)duration;
    g_start_ms = millis();
    g_done_reported = false;
    g_state = ST_RUNNING;
    portEXIT_CRITICAL(&g_mux);

    esp_wifi_set_channel((uint8_t)channel, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(true);
    if(g_csi_enabled) {
        esp_err_t err = esp_wifi_set_csi(true);
        if(err != ESP_OK) {
            g_csi_err = (int32_t)err;
        }
    }

    Serial.print(F("RBSTARTED CHANNEL:"));
    Serial.print(channel);
    Serial.print(F(" DURATION_MS:"));
    Serial.println(duration);
}

static void handle_stop() {
    RunState state;
    portENTER_CRITICAL(&g_mux);
    state = g_state;
    portEXIT_CRITICAL(&g_mux);
    if(state == ST_RUNNING) finish_run();
    print_stat();
}

static void handle_reset() {
    RunState state;
    portENTER_CRITICAL(&g_mux);
    state = g_state;
    portEXIT_CRITICAL(&g_mux);
    if(state == ST_RUNNING) radio_stop();
    reset_counters();
    portENTER_CRITICAL(&g_mux);
    g_state = ST_IDLE;
    g_duration_ms = 0;
    portEXIT_CRITICAL(&g_mux);
    Serial.println(F("RBRESET OK"));
}

static void process_command(char* line) {
    /* Trim leading/trailing whitespace and CR. */
    while(*line == ' ' || *line == '\t') line++;
    size_t len = strlen(line);
    while(len > 0 && (line[len - 1] == '\r' || line[len - 1] == '\n' || line[len - 1] == ' ')) {
        line[--len] = '\0';
    }
    if(len == 0) return;

    if(strcmp(line, "RBINFO") == 0) {
        Serial.print(F("RBINFO CHIP:"));
        Serial.print(chip_name());
        Serial.print(F(" FW:"));
        Serial.print(FW_VERSION);
        Serial.println(F(" PROTO:1 MODE:rx"));
    } else if(strcmp(line, "RBCAPS") == 0) {
        Serial.print(F("RBCAPS CHIP:"));
        Serial.print(chip_name());
        Serial.println(F(" WIFI:1 PROMISC:1 CSI:1 CHANNELS:1-14"));
    } else if(strncmp(line, "RBSTART ", 8) == 0) {
        handle_start(line);
    } else if(strcmp(line, "RBSTAT") == 0) {
        print_stat();
    } else if(strcmp(line, "RBHIST") == 0) {
        print_hist();
    } else if(strcmp(line, "RBCSI") == 0) {
        print_csi();
    } else if(strcmp(line, "RBSTOP") == 0) {
        handle_stop();
    } else if(strcmp(line, "RBRESET") == 0) {
        handle_reset();
    } else if(strcmp(line, "RBHELP") == 0) {
        Serial.println(F("RBHELP CMD:RBINFO,RBCAPS,RBSTART,RBSTOP,RBSTAT,RBHIST,RBCSI,RBRESET"));
    } else {
        Serial.println(F("RBERR CMD"));
    }
}

void setup() {
    Serial.begin(BAUD);
    delay(200);
    reset_counters();
    Serial.print(F("RBBOOT CHIP:"));
    Serial.print(chip_name());
    Serial.print(F(" FW:"));
    Serial.println(FW_VERSION);
}

void loop() {
    static char line[160];
    static size_t used = 0;

    while(Serial.available() > 0) {
        char c = (char)Serial.read();
        if(c == '\n' || c == '\r') {
            if(used > 0) {
                line[used] = '\0';
                process_command(line);
                used = 0;
            }
        } else if(used < sizeof(line) - 1) {
            line[used++] = c;
        }
    }

    RunState state;
    portENTER_CRITICAL(&g_mux);
    state = g_state;
    uint32_t start = g_start_ms;
    uint32_t duration = g_duration_ms;
    bool reported = g_done_reported;
    portEXIT_CRITICAL(&g_mux);

    if(state == ST_RUNNING && !reported && (millis() - start) >= duration) {
        finish_run();
        portENTER_CRITICAL(&g_mux);
        g_done_reported = true;
        uint32_t frames = g_frames;
        uint32_t elapsed = g_elapsed_ms;
        uint32_t channel = g_channel;
        portEXIT_CRITICAL(&g_mux);
        Serial.print(F("RBDONE CHANNEL:"));
        Serial.print(channel);
        Serial.print(F(" ELAPSED_MS:"));
        Serial.print(elapsed);
        Serial.print(F(" FRAMES:"));
        Serial.println(frames);
    }
}
