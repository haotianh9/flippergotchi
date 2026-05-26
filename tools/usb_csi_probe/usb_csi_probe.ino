#include <Arduino.h>
#include <WiFi.h>
#include <esp_wifi.h>

struct ProbeVariant {
  const char* name;
  bool channel_filter;
  bool add_promisc_filter;
  bool rearm_after_enable;
  bool mode_null;
  bool use_ht40;
};

static const uint8_t kProbeChannel = 6;
static const ProbeVariant kVariants[] = {
    {"baseline_sta_ht40_filter", true, false, false, false, true},
    {"no_channel_filter", false, false, false, false, true},
    {"promisc_filter_cb", false, true, false, false, true},
    {"rearm_after_enable", false, true, true, false, true},
    {"null_mode_ht40", false, true, true, true, true},
    {"null_mode_ht20", false, true, true, true, false},
};

static const wifi_promiscuous_filter_t kPromiscFilter = {
    .filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT | WIFI_PROMIS_FILTER_MASK_DATA,
};

static uint32_t last_heartbeat_ms = 0;
static uint32_t run_started_ms = 0;
static uint8_t current_variant = 0;
static bool run_active = false;
static bool csi_started = false;
static bool promisc_cb_enabled = false;
static uint8_t csi_logs_remaining = 12;
static uint8_t promisc_logs_remaining = 6;
static volatile uint32_t csi_frames = 0;
static volatile uint32_t promisc_packets = 0;
static volatile uint32_t promisc_data_packets = 0;
static volatile uint32_t promisc_mgmt_packets = 0;
static volatile int last_csi_len = 0;
static volatile int last_csi_rssi = 0;
static volatile int last_csi_channel = 0;
static volatile int last_promisc_rssi = 0;
static volatile int last_promisc_channel = 0;

static void resetCounters() {
  csi_frames = 0;
  promisc_packets = 0;
  promisc_data_packets = 0;
  promisc_mgmt_packets = 0;
  last_csi_len = 0;
  last_csi_rssi = 0;
  last_csi_channel = 0;
  last_promisc_rssi = 0;
  last_promisc_channel = 0;
  csi_logs_remaining = 12;
  promisc_logs_remaining = 6;
  run_started_ms = millis();
}

static void printVariants() {
  Serial.println("VARIANTS");
  for (uint8_t i = 0; i < (sizeof(kVariants) / sizeof(kVariants[0])); i++) {
    Serial.print("  ");
    Serial.print(i);
    Serial.print(": ");
    Serial.println(kVariants[i].name);
  }
}

static void printHelp() {
  Serial.println("COMMANDS");
  Serial.println("  help");
  Serial.println("  list");
  Serial.println("  status");
  Serial.println("  run <n>");
  Serial.println("  stop");
}

static void promisc_rx_cb(void* buf, wifi_promiscuous_pkt_type_t type) {
  if (!buf) {
    return;
  }

  const wifi_promiscuous_pkt_t* pkt = reinterpret_cast<const wifi_promiscuous_pkt_t*>(buf);
  promisc_packets++;
  last_promisc_rssi = pkt->rx_ctrl.rssi;
  last_promisc_channel = pkt->rx_ctrl.channel;

  if (type == WIFI_PKT_DATA) {
    promisc_data_packets++;
  } else if (type == WIFI_PKT_MGMT) {
    promisc_mgmt_packets++;
  }

  if (promisc_logs_remaining > 0) {
    promisc_logs_remaining--;
    Serial.print("PROMISC RX type=");
    Serial.print((int)type);
    Serial.print(" rssi=");
    Serial.print(pkt->rx_ctrl.rssi);
    Serial.print(" ch=");
    Serial.println(pkt->rx_ctrl.channel);
  }
}

static void csi_rx_cb(void* ctx, wifi_csi_info_t* info) {
  (void)ctx;
  if (!info || !info->buf) {
    return;
  }

  csi_frames++;
  last_csi_len = info->len;
  last_csi_rssi = info->rx_ctrl.rssi;
  last_csi_channel = info->rx_ctrl.channel;

  if ((csi_logs_remaining > 0) || ((csi_frames % 32) == 0)) {
    if (csi_logs_remaining > 0) {
      csi_logs_remaining--;
    }
    Serial.print("CSI RX count=");
    Serial.print((unsigned long)csi_frames);
    Serial.print(" len=");
    Serial.print(info->len);
    Serial.print(" rssi=");
    Serial.print(info->rx_ctrl.rssi);
    Serial.print(" ch=");
    Serial.println(info->rx_ctrl.channel);
  }
}

static void stopProbe() {
  esp_wifi_set_csi(false);
  esp_wifi_set_csi_rx_cb(nullptr, nullptr);
  esp_wifi_set_promiscuous(false);
  esp_wifi_stop();
  esp_wifi_deinit();
  run_active = false;
  csi_started = false;
  promisc_cb_enabled = false;
}

static void printStatus() {
  const ProbeVariant& variant = kVariants[current_variant];
  Serial.print("STATUS variant=");
  Serial.print(current_variant);
  Serial.print(" name=");
  Serial.print(variant.name);
  Serial.print(" active=");
  Serial.print(run_active ? 1 : 0);
  Serial.print(" csi_started=");
  Serial.print(csi_started ? 1 : 0);
  Serial.print(" promisc_cb=");
  Serial.print(promisc_cb_enabled ? 1 : 0);
  Serial.print(" csi_frames=");
  Serial.print((unsigned long)csi_frames);
  Serial.print(" promisc_packets=");
  Serial.print((unsigned long)promisc_packets);
  Serial.print(" promisc_data=");
  Serial.print((unsigned long)promisc_data_packets);
  Serial.print(" promisc_mgmt=");
  Serial.print((unsigned long)promisc_mgmt_packets);
  Serial.print(" last_csi_len=");
  Serial.print(last_csi_len);
  Serial.print(" last_csi_rssi=");
  Serial.print(last_csi_rssi);
  Serial.print(" last_csi_ch=");
  Serial.print(last_csi_channel);
  Serial.print(" last_pkt_rssi=");
  Serial.print(last_promisc_rssi);
  Serial.print(" last_pkt_ch=");
  Serial.println(last_promisc_channel);
}

static bool startVariant(uint8_t variant_index) {
  if (variant_index >= (sizeof(kVariants) / sizeof(kVariants[0]))) {
    Serial.println("ERR invalid variant");
    return false;
  }

  stopProbe();
  resetCounters();
  current_variant = variant_index;
  const ProbeVariant& variant = kVariants[variant_index];

  Serial.println();
  Serial.print("RUN variant=");
  Serial.print(variant_index);
  Serial.print(" name=");
  Serial.println(variant.name);

  wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
  esp_err_t err = esp_wifi_init(&cfg);
  Serial.print("esp_wifi_init=");
  Serial.println((int)err);
  if (err != ESP_OK) {
    return false;
  }

  wifi_mode_t mode = variant.mode_null ? WIFI_MODE_NULL : WIFI_MODE_STA;
  err = esp_wifi_set_mode(mode);
  Serial.print("esp_wifi_set_mode=");
  Serial.println((int)err);
  if (err != ESP_OK) {
    return false;
  }

  err = esp_wifi_set_storage(WIFI_STORAGE_RAM);
  Serial.print("esp_wifi_set_storage=");
  Serial.println((int)err);

  if (!variant.mode_null) {
    err = esp_wifi_set_bandwidth(WIFI_IF_STA, variant.use_ht40 ? WIFI_BW_HT40 : WIFI_BW_HT20);
    Serial.print("esp_wifi_set_bandwidth=");
    Serial.println((int)err);
  } else {
    Serial.println("esp_wifi_set_bandwidth=SKIP");
  }

  err = esp_wifi_start();
  Serial.print("esp_wifi_start=");
  Serial.println((int)err);
  if (err != ESP_OK) {
    return false;
  }

  err = esp_wifi_set_ps(WIFI_PS_NONE);
  Serial.print("esp_wifi_set_ps=");
  Serial.println((int)err);

  wifi_second_chan_t second_channel = WIFI_SECOND_CHAN_NONE;
  if (variant.use_ht40) {
    second_channel = WIFI_SECOND_CHAN_BELOW;
  }

  err = esp_wifi_set_channel(kProbeChannel, second_channel);
  Serial.print("esp_wifi_set_channel=");
  Serial.println((int)err);

  err = esp_wifi_set_promiscuous(true);
  Serial.print("esp_wifi_set_promiscuous=");
  Serial.println((int)err);

  if (variant.add_promisc_filter) {
    err = esp_wifi_set_promiscuous_filter(&kPromiscFilter);
    Serial.print("esp_wifi_set_promiscuous_filter=");
    Serial.println((int)err);

    err = esp_wifi_set_promiscuous_rx_cb(promisc_rx_cb);
    Serial.print("esp_wifi_set_promiscuous_rx_cb=");
    Serial.println((int)err);
    promisc_cb_enabled = (err == ESP_OK);
  } else {
    Serial.println("esp_wifi_set_promiscuous_filter=SKIP");
    Serial.println("esp_wifi_set_promiscuous_rx_cb=SKIP");
    promisc_cb_enabled = false;
  }

  wifi_csi_config_t csi_config = {
      .lltf_en = true,
      .htltf_en = true,
      .stbc_htltf2_en = true,
      .ltf_merge_en = true,
      .channel_filter_en = variant.channel_filter,
      .manu_scale = false,
      .shift = false,
  };

  err = esp_wifi_set_csi_config(&csi_config);
  Serial.print("esp_wifi_set_csi_config=");
  Serial.println((int)err);

  err = esp_wifi_set_csi_rx_cb(csi_rx_cb, nullptr);
  Serial.print("esp_wifi_set_csi_rx_cb=");
  Serial.println((int)err);

  err = esp_wifi_set_csi(true);
  Serial.print("esp_wifi_set_csi=");
  Serial.println((int)err);
  csi_started = (err == ESP_OK);

  if (variant.rearm_after_enable) {
    err = esp_wifi_set_ps(WIFI_PS_NONE);
    Serial.print("post_esp_wifi_set_ps=");
    Serial.println((int)err);

    err = esp_wifi_set_promiscuous(true);
    Serial.print("post_esp_wifi_set_promiscuous=");
    Serial.println((int)err);

    if (variant.add_promisc_filter) {
      err = esp_wifi_set_promiscuous_filter(&kPromiscFilter);
      Serial.print("post_esp_wifi_set_promiscuous_filter=");
      Serial.println((int)err);

      err = esp_wifi_set_promiscuous_rx_cb(promisc_rx_cb);
      Serial.print("post_esp_wifi_set_promiscuous_rx_cb=");
      Serial.println((int)err);
      promisc_cb_enabled = promisc_cb_enabled && (err == ESP_OK);
    } else {
      Serial.println("post_esp_wifi_set_promiscuous_filter=SKIP");
      Serial.println("post_esp_wifi_set_promiscuous_rx_cb=SKIP");
    }
  } else {
    Serial.println("post_esp_wifi_set_ps=SKIP");
    Serial.println("post_esp_wifi_set_promiscuous=SKIP");
    Serial.println("post_esp_wifi_set_promiscuous_filter=SKIP");
    Serial.println("post_esp_wifi_set_promiscuous_rx_cb=SKIP");
  }

  run_active = true;
  printStatus();
  return csi_started;
}

static void handleCommand(const String& input) {
  if (input == "help") {
    printHelp();
    return;
  }

  if (input == "list") {
    printVariants();
    return;
  }

  if (input == "status") {
    printStatus();
    return;
  }

  if (input == "stop") {
    stopProbe();
    Serial.println("STOP ok");
    return;
  }

  if (input.startsWith("run ")) {
    int variant_index = input.substring(4).toInt();
    startVariant((uint8_t)variant_index);
    return;
  }

  Serial.print("ERR unknown command: ");
  Serial.println(input);
}

void setup() {
  Serial.begin(115200);
  uint32_t serial_wait_start = millis();
  while (!Serial && (millis() - serial_wait_start) < 3000) {
    delay(10);
  }

  Serial.println();
  Serial.println("USB_CSI_PROBE READY");
  printHelp();
  printVariants();
  startVariant(0);
}

void loop() {
  if ((millis() - last_heartbeat_ms) > 1000) {
    last_heartbeat_ms = millis();
    Serial.print("HEARTBEAT ms=");
    Serial.print(last_heartbeat_ms);
    Serial.print(" uptime_run_ms=");
    Serial.print(run_active ? (millis() - run_started_ms) : 0);
    Serial.print(" variant=");
    Serial.print(current_variant);
    Serial.print(" csi_started=");
    Serial.print(csi_started ? 1 : 0);
    Serial.print(" csi_frames=");
    Serial.print((unsigned long)csi_frames);
    Serial.print(" promisc_packets=");
    Serial.println((unsigned long)promisc_packets);
  }

  while (Serial.available() > 0) {
    String input = Serial.readStringUntil('\n');
    input.trim();
    if (input.length() == 0) {
      continue;
    }

    handleCommand(input);
  }

  delay(10);
}
