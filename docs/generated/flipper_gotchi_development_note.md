# FlipperGotchi Development Note

> **Historical planning document — not a current status source.** This note was generated at the
> project's starting point. Sections 14 ("Concrete development order") and 15 ("Immediate next
> actions") list tasks that are all complete today (git repo, README, `firmware/flipper_app/`, uFBT,
> UART ping/pong, ESP32 hello-world). Its roadmap (EnvTune-like UCB, Thompson sampling, pet/mood
> layer) is aspirational design, not shipped v1.0 code. Two sections are numbered `3` in the
> original; the second is marked `3b` here to disambiguate. For current status see `README.md`,
> `docs/flippergotchi_architecture.md` and `AUTONOMOUS_AGENT_OPTIMIZATION.md`.

## 0. Project direction

The long-term goal is to build a **Flipper Zero + ESP32 Wi-Fi board autonomous Wi-Fi environment agent**, inspired by Pwnagotchi but not a direct clone.

The project should start from practical firmware learning and gradually evolve into an embedded optimizer that can:

- observe the local Wi-Fi environment through an ESP32 board;
- show a Pwnagotchi-like face/personality on the Flipper;
- log passive telemetry and session summaries;
- optimize channel, dwell-time, and scan-profile decisions;
- support a clearly separated **lab-only active mode** for the user’s own devices/networks;
- compare our optimization strategy against simple baselines and EnvTune-like bandit baselines.

The main design philosophy is:

```text
Do not reproduce original Pwnagotchi's weak A2C/RL formulation.
Instead, build a lightweight, interpretable, measurable optimizer:
  passive sensing + contextual bandits + offline replay .
```

---

## 1. Firmware choice

### Starting firmware

Use **official Flipper firmware** as the clean development baseline.

Reasons:

- best match with official documentation;
- most predictable SDK/API compatibility;
- easiest path for external app development with `uFBT`;
- cleanest learning route for Furi, GUI, UART, storage, and external FAP apps.

### Daily-use firmware

**Unleashed** is fine for daily use and experimentation.

However, Unleashed is not guaranteed to be perfectly synchronized with official firmware at every moment. It tracks official firmware closely, but it is still an independent fork with its own releases, patches, features, and possible temporary divergences.

Recommended rule:

```text
Develop the FlipperGotchi app against official APIs first.
Run it on official firmware as the baseline.
Try it on Unleashed later for convenience.
Avoid depending on Unleashed-specific APIs unless truly necessary.
```

### ESP32 firmware is separate

The Flipper firmware and ESP32 Wi-Fi board firmware are separate.

For Route A:

```text
Flipper Zero firmware
  + Flipper-side WiFi Marauder app
  + UART/GPIO connection
  + ESP32-side Marauder firmware
```

Changing Flipper firmware does not change the ESP32 board. The ESP32 board must be flashed separately.

---

## 2. Repository structure

The project should live in its own Git repository, with upstream firmware/codebases kept under `vendor/` as submodules or read-only references.

Recommended structure:

```text
flippergotchi/
  README.md
  docs/

---

## 3. Recommended development topology

For routine app-level development, validation, and log collection, keep the hardware in this layout:

```text
computer --USB--> Flipper Zero --UART--> ESP32 Marauder board
```

This topology is now supported by the host-side helper:

```powershell
python tools\run_flippergotchi_action.py `
  --action APScan `
  --wait-seconds 15 `
  --capture-stream
```

That helper will:

- close and relaunch the FlipperGotchi app with an autostart action;
- optionally capture the Flipper host NDJSON stream;
- wait for the action window to complete;
- pull the new `session_*.log`, `session_*.jsonl`, `module_*.jsonl`, and `start_debug.txt`;
- save everything into a timestamped `experiments/flipper_sd/devrun_*` folder.

This is the preferred unattended workflow for:

- AP scan and sniffing validation;
- CSI and RSSI validation over the real Flipper UART path;
- repeated auto-agent and router-session experiments;
- collecting comparable sample runs without manual SD browsing.

### Important limitation

This topology does **not** make ESP32 reflashing fully unattended by itself.

To let the PC control ESP32 flashing through the Flipper path without manual button presses, the
hardware would also need Flipper-controlled access to:

- `IO0 / BOOT`
- `EN / RESET`

Without those two control lines, the current development loop can automate action runs and telemetry
collection, but not guaranteed ESP32 recovery/reflash.
    development_note.md
    architecture.md
    uart_protocol.md
    objective_and_reward.md
    lab_only_mode.md
    vendor_notes.md
    hardware_notes.md

  firmware/flipper_app/
    application.fam
    flippergotchi_app.c
    flippergotchi_app.h
    scenes/
      scene_main.c
      scene_dashboard.c
      scene_pet.c
      scene_settings.c
      scene_debug.c
    views/
      view_pet.c
      view_dashboard.c
    services/
      uart_link.c
      uart_link.h
      telemetry_parser.c
      telemetry_parser.h
      storage_log.c
      storage_log.h
      optimizer_supervisor.c
      optimizer_supervisor.h
    assets/
      icons/
      faces/

  firmware/esp32_firmware/
    CMakeLists.txt
    sdkconfig.defaults
    partitions.csv
    main/
      app_main.c
      uart_protocol.c
      uart_protocol.h
      wifi_scan.c
      wifi_scan.h
      wifi_sniffer.c
      wifi_sniffer.h
      channel_scheduler.c
      channel_scheduler.h
      telemetry.c
      telemetry.h
      optimizer_bandit.c
      optimizer_bandit.h
    components/
      flippergotchi_protocol/
      ringbuffer/

  shared/
    protocol/
      telemetry_schema.md
      messages.h
    configs/
      default_profiles.json
      reward_weights.json

  tools/
    log_decode.py
    replay_policy.py
    plot_session.py
    tune_reward.py
    compare_baselines.py

  experiments/
    logs/
    notebooks/
    baselines/
      round_robin.py
      autotune_like.py
      envtune_like_ucb.py
      thompson_sampling.py

  vendor/
    flipperzero-firmware/
    unleashed-firmware/
    ESP32Marauder/
    flipperzero-wifi-marauder/
    blackmagic-esp32-s2/
```

Submodules to add:

```powershell
git submodule add https://github.com/flipperdevices/flipperzero-firmware.git vendor/flipperzero-firmware

git submodule add https://github.com/DarkFlippers/unleashed-firmware.git vendor/unleashed-firmware

git submodule add https://github.com/justcallmekoko/ESP32Marauder.git vendor/ESP32Marauder

git submodule add https://github.com/0xchocolate/flipperzero-wifi-marauder.git vendor/flipperzero-wifi-marauder

git submodule add https://github.com/flipperdevices/blackmagic-esp32-s2.git vendor/blackmagic-esp32-s2
```

Rule:

```text
Do not develop the main app inside the official or Unleashed firmware tree at first.
Use those repos for reading, grepping, API examples, and comparison.
```

For Marauder-specific custom firmware work, keep `vendor/ESP32Marauder` clean as the upstream
reference and work in a real clone under `firmware/esp32_firmware/ESP32Marauder`.

---

## 3b. Development environment on Windows

Use a hybrid setup.

### Windows native

Use Windows native for hardware-facing work:

- qFlipper;
- Flipper Lab;
- Flipper USB access;
- ESP32 flashing;
- serial monitor;
- early `uFBT` builds;
- early ESP-IDF builds.

Use a short path:

```text
C:\dev\flippergotchi\
```

Avoid long paths with spaces.

### WSL

Use WSL for research/analysis tasks:

- Python log analysis;
- notebooks;
- policy replay;
- reward tuning;
- plotting;
- offline optimizer experiments.

Recommended split:

```text
Windows native:
  firmware/flipper_app builds
  ESP32 flashing
  serial debugging

WSL:
  tools/
  experiments/
  notebooks/
  offline optimizer work
```

Important rule:

```text
Do not repeatedly build the same firmware tree alternately from Windows and WSL.
Choose one build environment per subproject.
```

---

## 4. Learning path

### Phase 1: Flipper app development

Learn:

```text
Furi
Furi HAL
FAP external app package
application.fam
uFBT
views/scenes
input callbacks
storage API
UART API
```

First exercises:

```text
1. Build a hello-world Flipper app.
2. Add a menu.
3. Add a screen with text/graphics.
4. Handle button input.
5. Write a small log file to SD card.
6. Send and receive text over UART.
```

Minimal milestone:

```text
Flipper button press -> send "PING" over UART
ESP32 replies "PONG"
Flipper displays "connected"
```

### Phase 2: ESP32-S2 firmware basics

Learn:

```text
ESP-IDF project structure
idf.py build / flash / monitor
FreeRTOS tasks
UART driver
Wi-Fi scan API
Wi-Fi promiscuous/sniffer callback
NVS / flash storage
optional SD card storage
```

First exercises:

```text
1. Flash minimal ESP32-S2 hello-world firmware.
2. Print logs over serial.
3. Receive UART command from Flipper.
4. Reply to Flipper.
5. Run a Wi-Fi scan.
6. Send AP summary back to Flipper.
```

Minimal milestone:

```text
Flipper sends: SCAN
ESP32 performs Wi-Fi scan
ESP32 replies: channel/AP/RSSI summary
Flipper displays summary
```

### Phase 3: Route A baseline

Install and study:

```text
ESP32 Marauder firmware
Flipper-side WiFi Marauder companion app
```

Trace one command end-to-end:

```text
Flipper menu item
  -> UART command
  -> ESP32 Marauder command parser
  -> Wi-Fi function
  -> UART response
  -> Flipper display update
```

Goal:

```text
Understand the actual interface between Flipper and ESP32.
Use Route A as a working reference before writing our own Route C system.
```

---

## 5. System architecture

Final intended architecture:

```text
ESP32 side:
  Wi-Fi radio worker
  passive scan/sniff summaries
  per-channel counters
  channel hopping
  fast optimizer
  lab-only active executor, later
  UART telemetry

Flipper side:
  UI
  pet face / mood
  SD logs
  session memory
  slow environment classifier
  profile control
  debug dashboard

Laptop side:
  log replay
  policy comparison
  reward tuning
  offline Bayesian optimization
  plots and reports
```

High-level split:

```text
ESP32 = sensorimotor/radio controller
Flipper = supervisor, UI, memory,
Laptop = offline analysis and optimizer development
```

---

## 6. UART protocol design

Start with a simple text protocol for debugging.

Example ESP32 -> Flipper telemetry:

```text
STAT t=12345 ch=6 aps=12 new_ap=2 probes=31 clients=4 rssi_mean=-62 novelty=0.41
```

Fields:

```text
time
current_channel
AP_count
new_AP_count
probe_event_count
client_event_count
RSSI_mean
RSSI_variance
known_repeat_count
novelty_score
battery/load estimate
```

Example Flipper -> ESP32 commands:

```text
PING
SCAN
START_PASSIVE
STOP
SET_PROFILE balanced
SET_CHANNELS 1,6,11
SET_DWELL 3
SAVE_SUMMARY
```

Later, the protocol can become binary, but text is better during early development.

Minimal milestone:

```text
ESP32 continuously sends passive summaries.
Flipper displays live dashboard and logs them to SD.
```

---

## 7. Pet/personality layer

The pet layer should be separate from the optimizer.

Possible moods:

```text
bored:
  no new observations recently

curious:
  unexplored channels or unknown APs nearby

excited:
  high novelty or many new events

sleepy:
  low battery or quiet environment

focused:
  one channel is especially productive
```

Important rule:

```text
Pet mood should visualize optimizer/environment state.
Pet mood should not directly define the optimizer's reward.
```

This avoids mixing gamification with control performance, which was one conceptual weakness in original Pwnagotchi.

---

## 8. Objective design

The passive objective is not the final goal by itself. It is the scouting/state-estimation layer.

The global design should include both passive and lab-only active components from the beginning.

### Passive objective

```text
maximize useful new Wi-Fi information per time/energy
```

Passive reward terms:

```text
+ new APs
+ new probe/client events
+ channel novelty
+ information gain
- repeated observations
- dwell-time cost
- battery cost
- instability cost
```

Example reward:

```text
r_t =
  w1 * new_APs
+ w2 * new_client_or_probe_events
+ w3 * novelty
+ w4 * channel_information_gain
- w5 * repeated_observations
- w6 * dwell_time
- w7 * energy_cost
- w8 * instability_penalty
```

### Lab-only active objective

Active behavior is only for the user’s own devices/networks and must be gated explicitly.

The active objective should be specified early, but the real RF active implementation should come later.

Abstract high-level active actions:

```text
passive_listen
focus_on_authorized_AP
attempt_lab_intervention_low
attempt_lab_intervention_medium
stop_and_cooldown
```

Global reward idea:

```text
reward =
  passive information gain
+ authorized lab success signal
- energy/time cost
- intervention cost
```

This makes passive sensing part of the final objective, not a toy substitute.

---

## 9. Safety and lab-only mode

Active lab behavior should require:

```text
explicit lab-mode enable
visible UI indicator
authorized target whitelist
cooldown / retry budget
separate logs
manual stop
no active mode by default
```

Recommended safety architecture:

```text
Flipper:
  owns lab-mode switch
  owns whitelist
  displays active/lab status

ESP32:
  executes only approved high-level commands
  refuses active commands unless lab mode is enabled
```

Development sequence:

```text
Define active objective early.
Implement active action slots/stubs early.
Implement real active RF execution only after passive telemetry, logging, and safety gates are working.
```

---

## 10. Relation to Pwnagotchi and EnvTune

### Original Pwnagotchi

Original Pwnagotchi used A2C/LSTM-style RL, but the action was not low-level packet behavior. It mostly tuned personality/configuration parameters over variable-length epochs.

Original RL structure:

```text
observation:
  AP/channel histograms, client histograms, peers, epoch counters

action:
  MultiDiscrete personality parameters

reward:
  handshake-related proxy reward plus activity/inactivity terms

decision timestep:
  one variable-length epoch, from seconds to minutes
```

Weaknesses:

```text
sparse/noisy reward
large awkward action space
slow variable timestep
partial observability
nonstationary environment
fragile Wi-Fi stack
unclear credit assignment
```

### Rewritten/no-AI Pwnagotchi

Modern no-AI forks removed the original neural AI for stability and battery life.

Rule-based replacements such as AutoTune-like logic generally do:

```text
observe active channels
keep recently active channels
add a few random extra channels
update personality/channel list
```

This is robust but not a strong optimizer.

### EnvTune

EnvTune is closer to a serious replacement:

```text
sliding-window UCB
context bins
persistent state
unique capture reward
parameter tuning
channel productivity tracking
```

It is a strong baseline and should be learned from.

### Our goal relative to EnvTune

Beat EnvTune by improving the formulation:

```text
EnvTune:
  context bins + UCB over Pwnagotchi personality parameters

FlipperGotchi:
  continuous context features
  direct channel/dwell optimization
  fast ESP32 inner loop
  slow Flipper supervisor
  passive + lab-only objective
  explicit resource
  offline replay evaluation
```

---

## 11. Optimizer roadmap

### Baseline 0: fixed round-robin

```text
Visit channels in fixed order.
Use same dwell time everywhere.
```

### Baseline 1: AutoTune-like heuristic

```text
Visit recently active channels.
Add random unexplored channels.
```

### Baseline 2: EnvTune-like sliding-window UCB

```text
score = recent_mean_reward + exploration_bonus
```

### Optimizer 1: discounted UCB / discounted Thompson sampling

Run on ESP32.

Actions:

```text
channel
dwell-time bucket
scan mode
sleep/continue
```

Timestep:

```text
2-5 seconds
```

### Optimizer 2: contextual LinUCB

Use continuous context features instead of hard context bins.

Features:

```text
AP density
client/probe activity
channel occupancy
novelty rate
recent reward trend
mobility estimate
battery/load estimate
known-place score
time of day
current channel age
repeated-observation rate
```

### Optimizer 3: factored contextual Thompson sampling

Model interactions between decisions:

```text
channel effect
+ dwell-time effect
+ scan-mode effect
+ channel x dwell-time interaction
+ density x dwell-time interaction
+ mobility x dwell-time interaction
+ battery x scan-mode interaction
```

This avoids the explosion of full combinatorial action tables while improving over independent parameter bandits.

### Offline optimizer

Run on laptop.

Tasks:

```text
replay logs
compare algorithms
tune reward weights
tune exploration constants
perform ablations
search hyperparameters
```

---

## 12. Where each loop runs

### ESP32 fast loop

Runs every 2-5 seconds.

Responsibilities:

```text
collect packet/event summaries
maintain per-channel counters
choose next channel
choose dwell time
choose scan/sleep mode
send telemetry to Flipper
```

Best algorithms:

```text
discounted UCB
discounted Thompson sampling
Bayesian channel-rate model
```

### Flipper slow loop

Runs every 30-300 seconds.

Responsibilities:

```text
classify environment
select profile
manage SD logs
show UI/pet state
own lab-mode target whitelist
send high-level profile to ESP32
```

Profiles:

```text
quiet_low_power
dense_balanced
moving_fast_decay
known_place_memory
lab_test_mode
```

### Laptop offline loop

Runs after sessions.

Responsibilities:

```text
parse logs
replay policies
compare against baselines
tune reward weights
plot performance
prepare config updates
```

---

## 13. Hardware roadmap

Start simple. Do not buy a large multi-radio board first.

### Stage 0

```text
Flipper Zero only
Learn apps, UI, SD, UART.
```

### Stage 1

```text
Official ESP32 Wi-Fi Dev Board
Learn Marauder, ESP32 firmware, telemetry.
```

### Stage 2

```text
ESP32 board with SD and optional external antenna
Better logging, possible PCAP support, cleaner Wi-Fi experiments.
```

### Stage 3

```text
GPS module
Geotagged passive observations, place memory, mobility estimation.
```

### Stage 4

```text
Custom project board
ESP32 + SD + GPS + external antenna + clean power + UART to Flipper.
```

### Stage 5

```text
Optional multi-radio board
CC1101/nRF24 only if the project expands beyond Wi-Fi.
```

Multi-antenna boards are usually multi-radio boards:

```text
ESP32 antenna: Wi-Fi / 2.4 GHz
nRF24 antenna: 2.4 GHz non-Wi-Fi packet radio
CC1101 antenna: sub-GHz radio
GPS antenna: location metadata
```

For this project, the first useful upgrade is probably:

```text
ESP32 board + SD + optional external antenna
```

not a full 3-in-1 radio board.

---

## 14. Concrete development order

Recommended order:

```text
1. Set up Git repo and vendor submodules.
2. Install/use official firmware or Unleashed on the Flipper.
3. Confirm qFlipper works on Windows.
4. Set up uFBT on Windows.
5. Build a hello-world Flipper app.
6. Add UI/menu/button handling.
7. Add SD-card logging.
8. Add Flipper UART send/receive.
9. Set up ESP-IDF on Windows.
10. Build ESP32 hello-world firmware.
11. Implement ESP32 UART ping/pong.
12. Implement ESP32 Wi-Fi scan summary.
13. Send scan summary to Flipper.
14. Install/test ESP32 Marauder + Flipper WiFi Marauder app.
15. Trace one Marauder command end-to-end.
16. Build our own passive telemetry protocol.
17. Build Flipper dashboard.
18. Build pet face/mood layer.
19. Implement fixed round-robin channel scheduler.
20. Implement AutoTune-like active+random heuristic.
21. Implement EnvTune-like sliding-window UCB.
22. Implement discounted Thompson sampling on ESP32.
23. Add Flipper slow profile selector.
24. Log everything to SD.
25. Analyze logs on laptop.
26. Tune reward weights offline.
27. Add lab-only action stubs and safety gates.
28. Build controlled lab benchmark with own AP/devices.
29. Enable lab-only active executor behind explicit gates.
30. Compare full optimizer against baselines.
```

---

## 15. Immediate next actions

From the current starting point, the next concrete tasks are:

```text
A. Initialize the Git repo.
B. Add vendor submodules.
C. Add README and docs/vendor_notes.md.
D. Create firmware/flipper_app/ with uFBT.
E. Build and launch hello-world app.
F. Add UART ping/pong skeleton.
G. Set up ESP32 hello-world firmware.
```

This produces the first real milestone:

```text
FlipperGotchi milestone 0:
  Flipper app talks to ESP32 over UART.
  ESP32 replies to commands.
  Flipper displays connection status.
```

Once this works, the project becomes real: all later Wi-Fi telemetry, pet UI, optimization sit on top of this Flipper-ESP32 communication skeleton.
