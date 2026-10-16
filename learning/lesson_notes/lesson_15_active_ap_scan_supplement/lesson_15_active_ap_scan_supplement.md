# Lesson 15 Note - Active AP Scan Supplement

## Status

- `current-hardware evidence lesson`
- `active-scan command path validated`
- `active result records not yet retained on the current lesson bundle`

Lesson 15 extends Lesson 3. Lesson 3 explains the passive map. Lesson 15 asks what changes when
the same current hardware performs an explicit active scan.

## Theory Focus

- passive AP inventory observes what is already on the air
- active AP discovery sends probe traffic to elicit responses
- `transport_kind=active` matters because this action is no longer purely observational
- directed active scan is most meaningful when tied to a known or allowlisted target
- active results should stay separate from passive inventory in logs and analysis

## What The Current Hardware Already Proves

The current v0.8 stack now proves all of these on the real Flipper product path:

- `fgscan -type active ...` is emitted from the Flipper app
- `FGSCAN DONE COUNT:<n>` is returned by the ESP32
- `Active Scan` and `Directed Active Scan` module metadata are written with `transport_kind=active`

Current diagnostic runs:

- blind active scan:
  - `experiments/flipper_sd/devrun_2026-06-08_220328_ActScan`
  - raw log shows `FGSCAN DONE COUNT:0`
- directed active scan:
  - `experiments/flipper_sd/devrun_2026-06-08_220419_DirScan`
  - raw log shows `FGSCAN DONE COUNT:0`

So the current lesson result is no longer `the feature is only planned`.

It is now:

- the active-scan command path is real
- the active-scan completion record is real
- the current retained runs did not yet contain a nonzero `FGSCAN RESULT`

## What This Means

This gives us three concrete layers of evidence:

1. action-level evidence
   - Flipper can start `Active Scan` and `Directed Active Scan`
2. firmware-level evidence
   - ESP32 accepts `fgscan` and returns `FGSCAN DONE`
3. lesson-data gap
   - the current retained bundle still lacks a run with one or more emitted `FGSCAN RESULT` lines

## Suggested Comparison To Lesson 3

Compare these current-hardware outcomes:

- passive `AP Scan`
  - many AP rows immediately appear in the retained data
- active `fgscan`
  - current runs complete cleanly, but returned `COUNT:0`

That comparison is already useful, because it teaches that:

- active discovery is not automatically richer than passive discovery
- channel choice, target choice, and firmware behavior matter

## Current Data Status

Lesson-oriented data bundle:

- `docs/lesson_notes/lesson_15_active_ap_scan_supplement/data/`

Current lesson artifact state:

- retained diagnostic runs exist
- no accepted `FGSCAN RESULT` lesson dataset yet

## Suggested Reading Order

1. `docs/lesson_notes/lesson_03_ap_scan_vs_beacon/lesson_3_ap_scan_vs_beacon.md`
2. `docs/lesson_notes/lesson_15_active_ap_scan_supplement/data/README.md`
3. this note
4. `docs/lesson_notes/lesson_15_active_ap_scan_supplement/lesson_15_active_ap_scan_supplement_worked_sheet.md`

## What This Lesson Can Answer

- how active AP discovery differs from passive AP inventory
- what the current hardware already proves on the Flipper product path
- why `FGSCAN DONE COUNT:0` is still real evidence

## Worked Study Sheet

- `docs/lesson_notes/lesson_15_active_ap_scan_supplement/lesson_15_active_ap_scan_supplement_worked_sheet.md`
