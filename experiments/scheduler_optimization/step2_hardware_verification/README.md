# Step 2 — hardware verification

Real-hardware run of the information-gain reward, on a Flipper Zero (COM5) driving an
ESP32 Marauder board. Auto Agent left to run ~2 minutes, then stopped and the SD data pulled.

## What the device reported

| ch | action | choice_reason | dwell s | score | novelty | yield (logged) |
|---:|---|---|---:|---:|---:|---:|
| 12 | Beacon Sniffer | no-candidates | 5 | 3.59 | 85 | 1.60 |
| 1 | Beacon Sniffer | unvisited-observed | 5 | **30.57** | **31.55** | 38.80 |
| 11 | Packet Sniffer | unvisited-observed | 5 | 8.74 | 6.24 | **203.28** |
| 6 | Beacon Sniffer | unvisited-observed | 5 | 17.61 | 17.90 | 30.40 |
| 4 | Packet Sniffer | unvisited-observed | 5 | 9.58 | 7.08 | **220.96** |
| 3 | Beacon Sniffer | unvisited-observed | 5 | 3.92 | 1.70 | 4.80 |

## Confirmed on device

1. **The novelty term matches the new formula exactly.** For every one of the 6 windows,
   `score_novelty_x100` equals
   `(1000*new_in_session + 400*(new_in_window-new_in_session) + 60*(uniq_tx+uniq_rx) + 25*aps_seen) / dwell_s`.
   The information-gain composition is live, not just compiled.

2. **The score now tracks information, not throughput.** ch 11 and ch 4 carry by far the most
   frames (yield 203.28 and 220.96) but score 8.74 and 9.58, because their novelty is low.
   ch 1 carries 38.80 yield yet scores highest at 30.57 because its novelty is 31.55. Under
   the pre-Step-2 formula ch 11 and ch 4 would have topped the ranking.

3. **`score_yield_x100` is still logged at the historical weight**, so the throughput series
   stays comparable across the change — it just no longer enters the score.

## Still not reachable

`choice_reason` was `unvisited-observed` on 5 of 6 windows and `no-candidates` on the sixth.
The score branch was reached **zero** times, which is the finding recorded in
`../README.md`: until the candidate population and the unvisited pass are addressed, the
corrected reward cannot influence a channel choice.
