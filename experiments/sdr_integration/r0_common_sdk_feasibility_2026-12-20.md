# R0 offline feasibility — Arduino as an ESP-IDF component (2026-12-20)

Companion: [`docs/sdr_lte_integration_plan.md`](../../docs/sdr_lte_integration_plan.md) §8.2, §8.10–8.11.
**Offline evidence only.** No firmware was flashed, no S3 hardware was used, and no merged image
was built.

## Question

Can the existing Marauder/FlipperGotchi Wi-Fi code keep its Arduino API surface while NoModem's
LTE/SDR stack runs in the same ESP-IDF 6.1.1 image? Option 1 in §8.10 was "Arduino core as an IDF
component"; this test checks whether that option is available on this machine.

## Result: option 1 is not viable with the pinned upstreams

| Core | Evidence | Consequence |
| --- | --- | --- |
| Arduino ESP32 **2.0.11** (installed) | `C:/fg/arduino-data/packages/esp32/hardware/esp32/2.0.11/` contains **no `CMakeLists.txt`** anywhere in the core; `platform.txt` embeds `DIDF_VER="v4.4.5"` | This core is an Arduino build-system platform, not an ESP-IDF component. It cannot be added to an IDF 6.1.1 project without rewriting its build. |
| Arduino ESP32 **3.3.9** (latest available, archive downloaded) | `idf_component.yml` inside `esp32-core-3.3.9.zip` declares `dependencies: idf: ">=5.3,<6.1"`; it does provide a root `CMakeLists.txt` | Its supported IDF range **excludes** NoModem's IDF 6.1.1. |

### Minimal reproduction of the version conflict

A minimal ESP-IDF project was created at `C:/fg/r0_arduino_idf_min` with a local component
`components/arduino/` whose `idf_component.yml` is copied verbatim from the Arduino 3.3.9 archive
and a trivial `arduino_stub.c` source. The project contains no NoModem or Marauder code.

```text
$ idf.py -C C:/fg/r0_arduino_idf_min set-target esp32s3     # IDF v6.1.1
-- Building ESP-IDF components for target esp32s3
...HINT: Please check manifest file of the following component(s): arduino
CMake Error ... ERROR: Version solving failed:
    - no versions of idf match >=5.3,<6.1
    - project depends on idf (>=5.3,<6.1)
  Result: Because project depends on idf (>=5.3,<6.1) which doesn't match any
  versions, version solving failed.
exit=2
```

Full log: `C:/fg/_r0_idf_settarget.txt` (local, not committed).

## Decision for R0

Do **not** plan on "Arduino core as a component inside IDF 6.1.1" as the common firmware
foundation. The two viable paths are:

1. **Migrate the Marauder/FlipperGotchi Wi-Fi functions to public ESP-IDF APIs** and build the
   unified firmware with IDF 6.1.1 (the version NoModem pins). This is the preferred path; it
   keeps NoModem's supported SDK and removes the Arduino build-system dependency, but requires
   porting work per Wi-Fi feature.
2. Pin a *different* upstream combination (e.g. IDF 5.5 + Arduino 4.x) and re-validate NoModem
   against it. Not attempted: NoModem pins 6.1.1, so this is an unsupported upstream change and
   would move the feasibility risk rather than remove it.

Path 1 is a **decision, not a completed port**. No Marauder source was changed and no merged
build was attempted in this experiment.

## Related measurements

- NoModem image sizes and fixed-memory headroom:
  [`r0_s3_memory_baseline_2026-12-20.md`](r0_s3_memory_baseline_2026-12-20.md).
- Toolchain generations: Arduino 2.0.11 → IDF 4.4.5, NoModem → IDF 6.1.1, ESP-SDR pin →
  IDF 6.2.0. The plan's Arduino Core 4.0.0 ↔ IDF 5.5 example does not match this checkout.

## Reproduction

```powershell
# Archive manifest (no full core extraction required)
unzip -p C:/fg/dl/packages/esp32-core-3.3.9.zip esp32-core-3.3.9/idf_component.yml | Select-String 'idf:'

# Minimal project: C:/fg/r0_arduino_idf_min/components/arduino/idf_component.yml
# = verbatim copy of the above manifest; source file arduino_stub.c is trivial.
$env:IDF_TOOLS_PATH='C:\fg\espressif'; $env:IDF_PATH='C:\fg\esp-idf'
. C:\fg\esp-idf\export.ps1
$env:IDF_PATH='C:/fg/esp-idf'; $env:HOME='[local path withheld]'
idf.py -C C:/fg/r0_arduino_idf_min set-target esp32s3
```
