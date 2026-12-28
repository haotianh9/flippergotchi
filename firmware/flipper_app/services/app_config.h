#pragma once

/*
 * FlipperGotchi v1.0 compile-time action, UART, and auto-policy config.
 *
 * This file configures only the Flipper-side UART command sender/receiver layer.
 * It does not change ESP32 Marauder internals; it only changes which text commands
 * the Flipper app sends, how long it waits, and which optional modules are considered
 * runnable from the UI.
 */

#ifndef FLIPPERGOTCHI_APP_VERSION
#define FLIPPERGOTCHI_APP_VERSION "1.0"
#endif

/*
 * Build profile admission switch (RC1 / TX-A):
 *   FLIPPERGOTCHI_PUBLIC_RELEASE == 1 (DEFAULT, fail-closed):
 *     Strict public release profile. Excludes legacy intrusive / credential-oriented
 *     actions (deauth, EAPOL/PMKID capture, Protocol Lab), experimental SDR TX
 *     (SDRTx), and deferred / unqualified lab actions (LabAP, GattCli, LabESPNow)
 *     across registry, menus, CLI/launch args, UART dispatch, and auto_policy.
 *     Passive automation (Auto / Bench / Walk) is strictly zero-TX.
 *   FLIPPERGOTCHI_PUBLIC_RELEASE == 0 (or FLIPPERGOTCHI_PROFILE_DEV == 1):
 *     Internal dev/bench profile retaining legacy lab actions for regression tests.
 */
#if defined(FLIPPERGOTCHI_PUBLIC_RELEASE) && defined(FLIPPERGOTCHI_PROFILE_DEV) && \
    (FLIPPERGOTCHI_PUBLIC_RELEASE != 0) && (FLIPPERGOTCHI_PROFILE_DEV != 0)
#error "Conflicting FAP profiles: set either FLIPPERGOTCHI_PUBLIC_RELEASE=1 or FLIPPERGOTCHI_PROFILE_DEV=1"
#endif

#ifndef FLIPPERGOTCHI_PUBLIC_RELEASE
#if defined(FLIPPERGOTCHI_PROFILE_DEV) && (FLIPPERGOTCHI_PROFILE_DEV != 0)
#define FLIPPERGOTCHI_PUBLIC_RELEASE (0)
#else
#define FLIPPERGOTCHI_PUBLIC_RELEASE (1)
#endif
#endif

#if FLIPPERGOTCHI_PUBLIC_RELEASE
#define FLIPPERGOTCHI_PROFILE_NAME "public_release"
#else
#define FLIPPERGOTCHI_PROFILE_NAME "dev"
#endif

#ifndef FLIPPERGOTCHI_STOP_COMMAND
#define FLIPPERGOTCHI_STOP_COMMAND "stopscan"
#endif

#ifndef FLIPPERGOTCHI_CHANNEL_SETTLE_MS
#define FLIPPERGOTCHI_CHANNEL_SETTLE_MS (300)
#endif

/* Superseded v0.8 periodic auto-policy command/dwell overrides were removed:
   the action descriptor table and the belief dwell ladder are the source of truth. */
#ifndef FLIPPERGOTCHI_AP_SCAN_COMMAND
#define FLIPPERGOTCHI_AP_SCAN_COMMAND "scanall"
#endif

#ifndef FLIPPERGOTCHI_AP_SCAN_DWELL_MS
#define FLIPPERGOTCHI_AP_SCAN_DWELL_MS (15000)
#endif

#ifndef FLIPPERGOTCHI_BEACON_SNIFFER_COMMAND
#define FLIPPERGOTCHI_BEACON_SNIFFER_COMMAND "sniffbeacon"
#endif

#ifndef FLIPPERGOTCHI_BEACON_SNIFFER_DWELL_MS
#define FLIPPERGOTCHI_BEACON_SNIFFER_DWELL_MS (5000)
#endif

#ifndef FLIPPERGOTCHI_PACKET_SNIFFER_COMMAND
#define FLIPPERGOTCHI_PACKET_SNIFFER_COMMAND "sniffraw -serial"
#endif

#ifndef FLIPPERGOTCHI_PACKET_SNIFFER_DWELL_MS
#define FLIPPERGOTCHI_PACKET_SNIFFER_DWELL_MS (5000)
#endif

#ifndef FLIPPERGOTCHI_TRACKED_AP_COMMAND
#define FLIPPERGOTCHI_TRACKED_AP_COMMAND "scanall"
#endif

#ifndef FLIPPERGOTCHI_TRACKED_AP_DWELL_MS
#define FLIPPERGOTCHI_TRACKED_AP_DWELL_MS (15000)
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_SCAN_COMMAND
#define FLIPPERGOTCHI_ACTIVE_SCAN_COMMAND "fgscan -type active"
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_SCAN_DWELL_MS
#define FLIPPERGOTCHI_ACTIVE_SCAN_DWELL_MS (5000)
#endif

#ifndef FLIPPERGOTCHI_DIRECTED_ACTIVE_SCAN_COMMAND
#define FLIPPERGOTCHI_DIRECTED_ACTIVE_SCAN_COMMAND "fgscan -type active"
#endif

#ifndef FLIPPERGOTCHI_DIRECTED_ACTIVE_SCAN_DWELL_MS
#define FLIPPERGOTCHI_DIRECTED_ACTIVE_SCAN_DWELL_MS (5000)
#endif

#ifndef FLIPPERGOTCHI_TARGETED_BEACON_SNIFFER_COMMAND
#define FLIPPERGOTCHI_TARGETED_BEACON_SNIFFER_COMMAND "sniffbeacon"
#endif

#ifndef FLIPPERGOTCHI_TARGETED_BEACON_SNIFFER_DWELL_MS
#define FLIPPERGOTCHI_TARGETED_BEACON_SNIFFER_DWELL_MS (15000)
#endif

#if FLIPPERGOTCHI_PUBLIC_RELEASE
#define FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_COMMAND ""
#else
#ifndef FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_COMMAND
#define FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_COMMAND "sniffpmkid -serial"
#endif
#endif

#ifndef FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_DWELL_MS
#define FLIPPERGOTCHI_EAPOL_CAPTURE_MANUAL_DWELL_MS (15000)
#endif

#ifndef FLIPPERGOTCHI_BLE_OBSERVER_COMMAND
#define FLIPPERGOTCHI_BLE_OBSERVER_COMMAND "ble -start 3000"
#endif

#ifndef FLIPPERGOTCHI_BLE_OBSERVER_DWELL_MS
#define FLIPPERGOTCHI_BLE_OBSERVER_DWELL_MS (4000)
#endif

#ifndef FLIPPERGOTCHI_LTE_SCAN_COMMAND
#define FLIPPERGOTCHI_LTE_SCAN_COMMAND "fgcell lte 2140 12"
#endif

#ifndef FLIPPERGOTCHI_NR_SCAN_COMMAND
#define FLIPPERGOTCHI_NR_SCAN_COMMAND "fgcell nr 2140 8"
#endif

#ifndef FLIPPERGOTCHI_CELL_SCAN_DWELL_MS
#define FLIPPERGOTCHI_CELL_SCAN_DWELL_MS (5000)
#endif

#ifndef FLIPPERGOTCHI_ESP_BOOTLOADER_COMMAND
#define FLIPPERGOTCHI_ESP_BOOTLOADER_COMMAND "UBOOTLOADER confirm=1"
#endif

#ifndef FLIPPERGOTCHI_ESP_BOOTLOADER_DWELL_MS
#define FLIPPERGOTCHI_ESP_BOOTLOADER_DWELL_MS (2000)
#endif

#ifndef FLIPPERGOTCHI_ESP_POWER_CYCLE_DWELL_MS
#define FLIPPERGOTCHI_ESP_POWER_CYCLE_DWELL_MS (1500)
#endif

#if FLIPPERGOTCHI_PUBLIC_RELEASE
#ifndef FLIPPERGOTCHI_LAB_TX_ARM_COMMAND
#define FLIPPERGOTCHI_LAB_TX_ARM_COMMAND "UTX_ARM confirm=1 scope=std_all ms=30000"
#endif
#else
#ifndef FLIPPERGOTCHI_LAB_TX_ARM_COMMAND
#define FLIPPERGOTCHI_LAB_TX_ARM_COMMAND "fglab arm 30000 all"
#endif
#endif

#ifndef FLIPPERGOTCHI_LAB_TX_DISARM_COMMAND
#define FLIPPERGOTCHI_LAB_TX_DISARM_COMMAND "fglab disarm"
#endif

#ifndef FLIPPERGOTCHI_LAB_TX_GATE_DWELL_MS
#define FLIPPERGOTCHI_LAB_TX_GATE_DWELL_MS (1500)
#endif

#ifndef FLIPPERGOTCHI_LAB_TX_STATUS_DWELL_MS
#define FLIPPERGOTCHI_LAB_TX_STATUS_DWELL_MS (2000)
#endif

#ifndef FLIPPERGOTCHI_WIFI_LAB_STA_DWELL_MS
#define FLIPPERGOTCHI_WIFI_LAB_STA_DWELL_MS (10000)
#endif

#ifndef FLIPPERGOTCHI_WIFI_LAB_SOFTAP_DWELL_MS
#define FLIPPERGOTCHI_WIFI_LAB_SOFTAP_DWELL_MS (10000)
#endif

#ifndef FLIPPERGOTCHI_BLE_LAB_ADV_DWELL_MS
#define FLIPPERGOTCHI_BLE_LAB_ADV_DWELL_MS (3000)
#endif

#ifndef FLIPPERGOTCHI_BLE_LAB_GATT_SRV_DWELL_MS
#define FLIPPERGOTCHI_BLE_LAB_GATT_SRV_DWELL_MS (15000)
#endif

#ifndef FLIPPERGOTCHI_BLE_LAB_GATT_CLI_DWELL_MS
#define FLIPPERGOTCHI_BLE_LAB_GATT_CLI_DWELL_MS (8000)
#endif

#ifndef FLIPPERGOTCHI_ESPNOW_PEER_DWELL_MS
#define FLIPPERGOTCHI_ESPNOW_PEER_DWELL_MS (6000)
#endif

#if FLIPPERGOTCHI_PUBLIC_RELEASE
#define FLIPPERGOTCHI_SDR_TX_COMMAND ""
#else
#ifndef FLIPPERGOTCHI_SDR_TX_COMMAND
#define FLIPPERGOTCHI_SDR_TX_COMMAND "fgsdr tx 2437 cw 0 20"
#endif
#endif

#ifndef FLIPPERGOTCHI_SDR_TX_DWELL_MS
#define FLIPPERGOTCHI_SDR_TX_DWELL_MS (2500)
#endif

#ifndef FLIPPERGOTCHI_R9_SCHED_COMMAND
#define FLIPPERGOTCHI_R9_SCHED_COMMAND "fgradio sched edf 15000 6service"
#endif

#ifndef FLIPPERGOTCHI_R9_SCHED_DWELL_MS
#define FLIPPERGOTCHI_R9_SCHED_DWELL_MS (18000)
#endif

#ifndef FLIPPERGOTCHI_RAW_FRAME_MAX_BYTES
#define FLIPPERGOTCHI_RAW_FRAME_MAX_BYTES (32768)
#endif

#ifndef FLIPPERGOTCHI_HOST_STREAM_ENABLED
#define FLIPPERGOTCHI_HOST_STREAM_ENABLED (1)
#endif

/* Mirror writes retry briefly while the CDC endpoint drains. Without this,
 * bursty telemetry is written to SD but silently dropped from COM6. */
#ifndef FLIPPERGOTCHI_HOST_STREAM_MIRROR_TIMEOUT_MS
#define FLIPPERGOTCHI_HOST_STREAM_MIRROR_TIMEOUT_MS (30U)
#endif

#if FLIPPERGOTCHI_PUBLIC_RELEASE
#define FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_COMMAND ""
#else
#ifndef FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_COMMAND
#define FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_COMMAND "sniffpmkid"
#endif
#endif

#ifndef FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_DWELL_MS
#define FLIPPERGOTCHI_EAPOL_CAPTURE_DEAUTH_DWELL_MS (8000)
#endif

#ifndef FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_COMMAND
#define FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_COMMAND "join -s"
#endif

#ifndef FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_DWELL_MS
#define FLIPPERGOTCHI_CONNECTION_DIAGNOSTIC_DWELL_MS (15000)
#endif

#ifndef FLIPPERGOTCHI_ROUTER_SPEED_TEST_DWELL_MS
#define FLIPPERGOTCHI_ROUTER_SPEED_TEST_DWELL_MS (25000)
#endif

#ifndef FLIPPERGOTCHI_CSI_PASSIVE_SUMMARY_COMMAND
#define FLIPPERGOTCHI_CSI_PASSIVE_SUMMARY_COMMAND "csi -start -src passive -fmt summary -sample 32"
#endif

#ifndef FLIPPERGOTCHI_CSI_PASSIVE_SUMMARY_DWELL_MS
#define FLIPPERGOTCHI_CSI_PASSIVE_SUMMARY_DWELL_MS (15000)
#endif

#ifndef FLIPPERGOTCHI_CSI_PASSIVE_RAW_COMMAND
#define FLIPPERGOTCHI_CSI_PASSIVE_RAW_COMMAND "csi -start -src passive -fmt raw -sample 128"
#endif

#ifndef FLIPPERGOTCHI_CSI_PASSIVE_RAW_DWELL_MS
#define FLIPPERGOTCHI_CSI_PASSIVE_RAW_DWELL_MS (10000)
#endif

#ifndef FLIPPERGOTCHI_CSI_ROUTER_SUMMARY_COMMAND
#define FLIPPERGOTCHI_CSI_ROUTER_SUMMARY_COMMAND "csi -start -src router -fmt summary -sample 32 -ping 10"
#endif

#ifndef FLIPPERGOTCHI_CSI_ROUTER_SUMMARY_DWELL_MS
#define FLIPPERGOTCHI_CSI_ROUTER_SUMMARY_DWELL_MS (15000)
#endif

#ifndef FLIPPERGOTCHI_CSI_ROUTER_RAW_COMMAND
#define FLIPPERGOTCHI_CSI_ROUTER_RAW_COMMAND "csi -start -src router -fmt raw -sample 128 -ping 2"
#endif

#ifndef FLIPPERGOTCHI_CSI_ROUTER_RAW_DWELL_MS
#define FLIPPERGOTCHI_CSI_ROUTER_RAW_DWELL_MS (10000)
#endif

#ifndef FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL
#define FLIPPERGOTCHI_SENSING_DEFAULT_CHANNEL (6)
#endif

#ifndef FLIPPERGOTCHI_SENSING_PASSIVE_SUMMARY_SAMPLE
#define FLIPPERGOTCHI_SENSING_PASSIVE_SUMMARY_SAMPLE (32)
#endif

#ifndef FLIPPERGOTCHI_SENSING_PASSIVE_RAW_SAMPLE
#define FLIPPERGOTCHI_SENSING_PASSIVE_RAW_SAMPLE (128)
#endif

#ifndef FLIPPERGOTCHI_SENSING_ROUTER_SUMMARY_SAMPLE
#define FLIPPERGOTCHI_SENSING_ROUTER_SUMMARY_SAMPLE (32)
#endif

#ifndef FLIPPERGOTCHI_SENSING_ROUTER_RAW_SAMPLE
#define FLIPPERGOTCHI_SENSING_ROUTER_RAW_SAMPLE (128)
#endif

#ifndef FLIPPERGOTCHI_SENSING_ROUTER_SUMMARY_PING_HZ
#define FLIPPERGOTCHI_SENSING_ROUTER_SUMMARY_PING_HZ (10)
#endif

#ifndef FLIPPERGOTCHI_SENSING_ROUTER_RAW_PING_HZ
#define FLIPPERGOTCHI_SENSING_ROUTER_RAW_PING_HZ (2)
#endif

#ifndef FLIPPERGOTCHI_SENSING_LINK_RSSI_HZ
#define FLIPPERGOTCHI_SENSING_LINK_RSSI_HZ (2)
#endif

#ifndef FLIPPERGOTCHI_AUTO_PASSIVE_CSI_INTERVAL
#define FLIPPERGOTCHI_AUTO_PASSIVE_CSI_INTERVAL (4)
#endif

#ifndef FLIPPERGOTCHI_AUTO_ROUTER_LINK_INTERVAL
#define FLIPPERGOTCHI_AUTO_ROUTER_LINK_INTERVAL (6)
#endif

#ifndef FLIPPERGOTCHI_AUTO_ROUTER_CSI_INTERVAL
#define FLIPPERGOTCHI_AUTO_ROUTER_CSI_INTERVAL (8)
#endif

#ifndef FLIPPERGOTCHI_AUTO_PACKET_SNIFFER_INTERVAL
#define FLIPPERGOTCHI_AUTO_PACKET_SNIFFER_INTERVAL (5)
#endif

/**
 * How often the belief-driven selector may re-run AP Scan.
 *
 * AP Scan is the map refresher: running it every cycle would wake every nearby
 * AP and crowd out the quieter instruments, so it stays rate-limited even though
 * the selector now scores it on equal terms.
 */
/**
 * Mission budget (Phase 5). 0 means "no limit", run-until-stopped.
 *
 * The wall-clock budget is the primary autonomous stop: without it the agent is a
 * belief-driven loop rather than an autonomous one, and would keep measuring after
 * the marginal value has collapsed.
 */
#ifndef FLIPPERGOTCHI_AUTO_MISSION_BUDGET_MS
#define FLIPPERGOTCHI_AUTO_MISSION_BUDGET_MS (600000)
#endif

/** Cycle cap, independent of wall clock. 0 means unlimited. */
#ifndef FLIPPERGOTCHI_AUTO_MISSION_MAX_CYCLES
#define FLIPPERGOTCHI_AUTO_MISSION_MAX_CYCLES (60)
#endif

/** Stop when the best cell value stays below this for the streak length. 0 disables. */
#ifndef FLIPPERGOTCHI_AUTO_MARGINAL_FLOOR_X100
#define FLIPPERGOTCHI_AUTO_MARGINAL_FLOOR_X100 (0)
#endif

#ifndef FLIPPERGOTCHI_AUTO_LOW_VALUE_STREAK_LIMIT
#define FLIPPERGOTCHI_AUTO_LOW_VALUE_STREAK_LIMIT (8)
#endif

/* Walk Survey (Issue #1): one-start, unbounded, strictly passive long survey.
 *
 * A compile-time build id is recorded in the session header; the host exporter
 * records the FAP SHA-256 in the portable manifest. */
#ifndef FLIPPERGOTCHI_BUILD_ID
#define FLIPPERGOTCHI_BUILD_ID (__DATE__ " " __TIME__)
#endif

/** Hash of the Walk-relevant config knobs. Update when changing any of them. */
#ifndef FLIPPERGOTCHI_WALK_CONFIG_HASH
#define FLIPPERGOTCHI_WALK_CONFIG_HASH ("walk-v2.1-ref")
#endif

/** Optional operator duration budget in ms. 0 = operator stop only. */
#ifndef FLIPPERGOTCHI_WALK_DURATION_LIMIT_MS
#define FLIPPERGOTCHI_WALK_DURATION_LIMIT_MS (0)
#endif

/** Automated balanced AB/BA blocks; false leaves the exploratory passive stream. */
#ifndef FLIPPERGOTCHI_WALK_CROSSOVER_ENABLED
#define FLIPPERGOTCHI_WALK_CROSSOVER_ENABLED (true)
#endif

/* Standard passive reference scan cadence. Every N survey cycles the walk worker
 * runs a strategy-independent AP Scan on the scheduler channel so that RF-context
 * segmentation does not depend on the belief policy's action choices. The scan is
 * tagged in the module log (phase "reference"); the analyser uses those tagged
 * observations, not the policy-selected windows, to detect environment changes.
 */
#ifndef FLIPPERGOTCHI_WALK_REFERENCE_INTERVAL_CYCLES
#define FLIPPERGOTCHI_WALK_REFERENCE_INTERVAL_CYCLES (6)
#endif

/** Diagnostic sink duration for the synthetic ESP32 UART stress mode. */
#ifndef FLIPPERGOTCHI_UART_STRESS_SINK_MS
#define FLIPPERGOTCHI_UART_STRESS_SINK_MS (60000)
#endif

/** How often to append a device-health record (battery, charging, OTG, SD free,
    UART totals) during a Walk Survey, in survey cycles. */
#ifndef FLIPPERGOTCHI_WALK_HEALTH_INTERVAL_CYCLES
#define FLIPPERGOTCHI_WALK_HEALTH_INTERVAL_CYCLES (6)
#endif

/* Phase 4 Owned-Link mission tuning. The mission tends the owner's own router:
 * connect, keep the link, and periodically pull router CSI. */
#ifndef FLIPPERGOTCHI_OWNED_LINK_MAX_CONNECT_FAILS
#define FLIPPERGOTCHI_OWNED_LINK_MAX_CONNECT_FAILS (3)
#endif
#ifndef FLIPPERGOTCHI_OWNED_LINK_CSI_EVERY
#define FLIPPERGOTCHI_OWNED_LINK_CSI_EVERY (4)
#endif
#ifndef FLIPPERGOTCHI_OWNED_LINK_BACKOFF_MS
#define FLIPPERGOTCHI_OWNED_LINK_BACKOFF_MS (3000)
#endif

#ifndef FLIPPERGOTCHI_AUTO_AP_SCAN_INTERVAL
#define FLIPPERGOTCHI_AUTO_AP_SCAN_INTERVAL (10)
#endif

#ifndef FLIPPERGOTCHI_AUTO_TARGETED_BEACON_SNIFFER_INTERVAL
#define FLIPPERGOTCHI_AUTO_TARGETED_BEACON_SNIFFER_INTERVAL (12)
#endif

#ifndef FLIPPERGOTCHI_AUTO_ACTIVE_DEAUTH_INTERVAL
#define FLIPPERGOTCHI_AUTO_ACTIVE_DEAUTH_INTERVAL (20)
#endif

/*
 * Phase-1 fault backoff. A faulting action's effective interval grows by
 * (fault_streak + 1), capped at this multiplier, and after
 * FLIPPERGOTCHI_AUTO_FAULT_EXCLUDE_AFTER consecutive faults it is excluded for
 * the rest of the session. `fault_count` resets to zero on any non-fault run,
 * so this is a streak, not a lifetime total.
 */
#ifndef FLIPPERGOTCHI_AUTO_FAULT_BACKOFF_MAX
#define FLIPPERGOTCHI_AUTO_FAULT_BACKOFF_MAX (4)
#endif

#ifndef FLIPPERGOTCHI_AUTO_FAULT_EXCLUDE_AFTER
#define FLIPPERGOTCHI_AUTO_FAULT_EXCLUDE_AFTER (5)
#endif

/*
 * Owned-network target identifiers are intentionally empty in repository builds.
 * Configure only explicitly authorized targets in private device-local storage.
 * No maintainer-specific identifiers or credentials belong in source.
 */

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID
#define FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID ""
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID
#define FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID ""
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC
#define FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC ""
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL
#define FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL (6)
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID_2
#define FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_SSID_2 ""
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID_2
#define FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_BSSID_2 ""
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC_2
#define FLIPPERGOTCHI_ACTIVE_TRIAL_LAB_CLIENT_MAC_2 ""
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL_2
#define FLIPPERGOTCHI_ACTIVE_TRIAL_CHANNEL_2 (1)
#endif

#ifndef FLIPPERGOTCHI_ACTIVE_TRIAL_MS
#define FLIPPERGOTCHI_ACTIVE_TRIAL_MS (1000)
#endif

/* ---------------------------------------------------------------------------
 * Channel scheduler
 *
 * The scheduler score is stored x100, so a bonus of 400 means "add 4.00" to a
 * channel's score. The mean reward measured on retained evidence is ~152
 * (15226 x100), so this default is roughly 1-2% of a typical channel score:
 * enough to pull the policy toward under-sampled channels early on, not enough
 * to override a channel that is genuinely productive.
 *
 * Measured on retained windows JSONL (92 windows): yield is 98.4% of the total
 * reward and novelty only 0.2%, so the novelty weights self-limit to ~zero
 * after the first discovery pass and need no separate decay term.
 * ------------------------------------------------------------------------ */
#ifndef FLIPPERGOTCHI_SCHEDULER_EXPLORATION_BONUS_X100
#define FLIPPERGOTCHI_SCHEDULER_EXPLORATION_BONUS_X100 (400U)
#endif


/* How much raw-frame throughput enters the channel score, in percent.
 *
 * Measurement on 677 retained windows, sweeping the weight:
 *
 *   weight   corr(score, new entities/s)   corr(score, mgmt+data frames/s)
 *     100%                  -0.009                            +0.994
 *       4%                  +0.219                            +0.902
 *       1%                  +0.371                            +0.765
 *       0%                  +0.457                            +0.649
 *
 * Throughput and information are genuinely correlated in this environment
 * (busy channels carry both), so even at 0% the residual is +0.65; that is
 * the environment, not the formula. 0% is the default because the objective is
 * information gain, and the weight-0 reward has the strongest alignment with
 * new entities. Raise it to trade some information alignment for a channel that
 * also carries more traffic.
 */
#ifndef FLIPPERGOTCHI_SCHEDULER_THROUGHPUT_IN_REWARD_PCT
#define FLIPPERGOTCHI_SCHEDULER_THROUGHPUT_IN_REWARD_PCT (0U)
#endif
