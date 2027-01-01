# ESP32-S3 Backpack Enclosure (Flipper Zero with Silicone Sleeve)

A 3D-printed clip-on enclosure that mounts a short-form `57 × 28 mm` ESP32-S3 N16R8 board behind a silicone-sleeved Flipper Zero without stressing the GPIO header. It fits boards with dual USB-C ports, no corner mounting holes, vertically stacked `RST`/`BOOT` buttons, downward pin headers, and an external antenna (modeled on the diymore ESP32-S3 N16R8, ASIN [B0FKBPJRQC](https://www.amazon.fr/dp/B0FKBPJRQC)). A complete kit requires one C-clip, one base, and one thickened lid.

> **Hardware status (2027-01-01):** All four Bambu Studio `.3mf` projects were reopened, re-sliced, and geometrically checked (`0 mm³` nominal overlap across printed parts and hardware envelopes), and physical 3D printing and mechanical assembly were completed by the maintainer (`2027-01-01`). Portable battery Walk Surveys, RF comparisons in the enclosure, and long-term clip wear remain separately tracked.

![Assembly and exploded view](images/assembly.png)

## 1. Files to Print

Open **one** sliced `.3mf` project below in Bambu Studio and keep the project settings. If you already have a working base and C-clip, print only the thickened lid.

| Needed parts | Sliced project (Bambu Studio) | Est. time | Est. Generic PLA |
| --- | --- | ---: | ---: |
| Thickened lid only | [A1_PLA_Lid_57_Thick.3mf](print/3mf/A1_PLA_Lid_57_Thick.3mf) | 33 min | 5.77 g |
| Complete 3-piece kit | [A1_PLA_Full_57.3mf](print/3mf/A1_PLA_Full_57.3mf) | 1 h 53 min | 26.90 g |
| Base only | [A1_PLA_Base_57.3mf](print/3mf/A1_PLA_Base_57.3mf) | 1 h 14 min | 16.29 g |
| C-clip only | [A1_PLA_Clip.3mf](print/3mf/A1_PLA_Clip.3mf) | 31 min | 4.96 g |

- **Slicer profile:** Bambu Lab A1, `0.4 mm` nozzle, Generic PLA, Textured PEI Plate, `0.20 mm` layer height, `4` wall loops, `25%` gyroid infill, `8 mm` outer-only brim (`0 mm` gap), automatic normal supports enabled.
- **Sequential print order (full plate):** The full kit prints **by object** in the sequence **Thick Lid → Base → C-Clip**. Printing the clip last limits the chance of clip bed-lift ruining the other parts. Keep the original plate placement and order; if you change printer, nozzle, filament, or plate, adjust presets, re-slice, and verify toolhead clearance.
- **Thickened lid removal:** The lid prints outer-face down with its roof thickened outward to `3.2 mm` (internal clearance unchanged) using `16` bottom shell layers and `8` top shell layers. Let the build plate cool until parts loosen, then gently flex the plate instead of pulling a warm lid frame.
- **Raw STLs and fit gauges:** [print/stl/](print/stl) provides the three print-oriented STLs (`01_Clip.stl`, `02_Base_57.stl`, `Lid_57_Thick.stl`) in millimetres without slicer presets for custom slicing. [Optional_Fit.3mf](print/3mf/Optional_Fit.3mf) provides four unsliced mechanical fit gauges (`PCB_57`, `Clip_section`, `SMA_6p8`, `Depth_21`).

## 2. Fit Dimensions and Optional Gauges

The enclosure models a `57 × 28 × 1.6 mm` nominal bare PCB (excluding overhanging dual USB-C shells and antenna) inside a `63 mm` overall outer shell length (`32.8 mm` assembled height from base underside to lid exterior). Verify these clearances before printing if your board or sleeve differs:

| Fit feature | Design dimension | Optional gauge in [Optional_Fit.3mf](print/3mf/Optional_Fit.3mf) |
| --- | --- | --- |
| PCB frame and standoffs | 4 posts at `X = ±7 mm, Y = ±16 mm`; inner frame `58.0 × 28.9 mm` | `PCB_57` |
| Sleeved Flipper clip jaw | Short-edge width `43.8 mm`; sleeved bezel thickness `28.6 mm` | `Clip_section` |
| Antenna bulkhead and coax eye | Through-hole `Ø6.8 mm` (`2.2 mm` wall); coax return slot `~6.2 × 8.2 mm` | `SMA_6p8` |
| Under-board jumper clearance | `21.0 mm` PCB underside to floor (`4.5 mm` left with `16.5 mm` connector drop) | `Depth_21` |

You can print individual gauges from [Optional_Fit.3mf](print/3mf/Optional_Fit.3mf): `PCB_57` checks board outline with pin headers passing through the open bottom; `Clip_section` checks sleeved profile fit; `Depth_21` rests its wide foot against the PCB underside beside a plugged header (the triangular notch marks `16.5 mm`, and the tail marks the base floor).

![Print orientation and assembly details](images/print_guide.png)

## 3. Bill of Materials

Complete tabular BOM (Chinese labels matching the diagrams): [BOM.csv](BOM.csv).

| Category | Item | Qty | Specification / Notes |
| --- | --- | ---: | --- |
| Printed part | C-clip | 1 | [01_Clip.stl](print/stl/01_Clip.stl); twin raised ribs face the Flipper GPIO side |
| Printed part | Base | 1 | [02_Base_57.stl](print/stl/02_Base_57.stl); `21.0 mm` under-board clearance |
| Printed part | Thickened lid | 1 | [Lid_57_Thick.stl](print/stl/Lid_57_Thick.stl); `3.2 mm` top roof |
| Device | Flipper Zero with silicone sleeve | 1 | Modeled for `43.8 × 28.6 mm` sleeved cross-section |
| Board | ESP32-S3 N16R8 short board | 1 | `57 × 28 mm`, dual USB-C, no corner holes, vertical `RST`/`BOOT`, headers |
| Fasteners | M3 button-head hex screws | 2 | `M3 × 8 mm` (`~5.9 mm` head dia, `~1.7 mm` head height) |
| Fasteners | M3 hex nuts | 2 | `5.5 mm` across flats, `~2.4 mm` thick; press-fit into base hex pockets |
| RF | External antenna + pigtail | 1 | SMA-style bulkhead (`Ø6.8 mm` hole, `2.2 mm` wall) + matching board RF plug |
| Wiring | Flexible jumper wires | 4 | UART + power; match connector type and verify pinout before power-on |
| Optional | Cable ties | 2 | `2.5 mm` wide for routing harness through base tie slots |
| Optional | Thin non-conductive foam pads | 4 | Only if the PCB shifts below the `3.4 mm` nominal lid lands |
| Optional | Anti-slip pads | 2 | `~6 × 14 mm`, thickness chosen to eliminate end rocking if present |

## 4. Assembly and Wiring Clearance

1. **Power off and clean parts:** Disconnect power and USB from both Flipper Zero and ESP32-S3. Remove brims and supports and inspect screw bores, snap profiles, and clip arms. Seat both M3 nuts in the base hex pockets. Align the clip's twin raised ribs on the same side as the two large cable exits, insert both `M3 × 8 mm` button-head screws from the Flipper-facing side, and tighten gently until the screw heads sit completely recessed.
2. **Mount antenna bulkhead:** Insert the SMA bulkhead from inside the base outward, fit the washer and nut outside, hold the bulkhead body steady, and tighten. Pass the miniature RF plug out through the adjacent oval coax eye so it loops cleanly back into the lid opening without twisting or sharp bends.
3. **Pre-wire and seat the board:** Route the four flexible jumper wires out through the two large cable exits and attach the female header sockets outside the shell. Dress the wires between the four standoffs (optionally secured with `2.5 mm` zip ties through the adjacent tie slots) and place the ESP32-S3 pin-side down on the four posts. Confirm connectors and wires do not lift the PCB.
4. **Connect RF pigtail and close the lid:** Align and gently press the miniature RF connector onto the board. Orient the lid's three vent slots over the dual USB-C end and the opposite saddle opening over the antenna/coax. Before snapping shut, check the lid hold-down lands (`3.4 mm` nominal clearance above PCB top; add thin non-conductive foam only if the board rattles). Confirm `RST`/`BOOT` buttons rebound cleanly and both USB-C ports accept plugs.
5. **Clip onto the sleeved Flipper Zero:** Hook the lower edge of the silicone sleeve first, align the clip's twin raised ribs with the gap between the two Flipper GPIO header groups, and press gently into place. Check screen, button, and port clearance, then support the metal bulkhead while threading on the antenna. Add thin anti-slip pads under the shell ends if any end rocking occurs.
6. **Connect the Flipper UART harness last:** The diagrams show mechanical placement and routing space only. Verify GPIO pinout, logic levels, power supply path, and antenna selection against your actual board documentation and [Quickstart](../../docs/quickstart.md) before applying power.

## 5. Customizing in OpenSCAD

Open [cad/openscad/Backpack.scad](cad/openscad/Backpack.scad) while keeping `clip.scad`, `snap_rail.stl`, and `snap_socket.stl` in the same folder (`snap_rail.stl` and `snap_socket.stl` are local snap profiles for CAD boolean operations; no full upstream case files are required).

- `part = "assembly"` previews the full assembly; `"exploded"` shows the exploded stack (hardware envelopes render in `F5` preview only).
- Export printable STLs (`F6` render) with `part = "lid"`, `"base"`, or `"clip"`; export test gauges with `"board_gauge"`, `"clip_sample"`, `"sma_gauge"`, or `"depth_gauge"`.
- Key enclosure parameters in `Backpack.scad`: `roof = 3.2` (outward lid thickness; `6.2 mm` internal skirt depth stays fixed), `skirt_gap = 0.10` (per-side snap wall clearance), `under_board = 21` (header/wire cavity height), `sma_hole = 6.8` (bulkhead hole diameter).
- Key clip parameters in [cad/openscad/clip.scad](cad/openscad/clip.scad): `sleeve_width = 43.8`, `sleeve_depth = 28.6`, and `jaw_relief = 0.0` (each `+0.1 mm` widens the jaw by `0.2 mm` total).

## 6. Rebuilding From Source and Geometry Verification

Run the rebuild script from the repository root. By default it writes outputs into gitignored `tmp/s3_backpack_rebuilt/` without modifying `print/` or connecting to a printer (use `--output <new_dir>` to target another new directory):

```sh
python hardware/s3_backpack/build/rebuild.py
```

The pipeline runs OpenSCAD rendering (`openscad-wasm` via npm in a temporary directory using `build/package-lock.json`), binary STL export (`stl/`), 3MF plate generation (`3mf/Optional_Fit.3mf`), and Bambu Studio CLI slicing (`3mf/A1_PLA_*.3mf`), writing the lid's per-object `16`/`8` shell layers into the full kit before slicing.

- **STL-only mode (no Bambu Studio required):**
  ```sh
  python hardware/s3_backpack/build/rebuild.py --stl-only --output tmp/s3_backpack_stl
  ```
- **Custom Bambu Studio path:** Set the `BAMBU_STUDIO` environment variable to your Bambu Studio executable if it is not at the platform default (`/Applications/BambuStudio.app/Contents/MacOS/BambuStudio` on macOS or `C:\Program Files\Bambu Studio\bambu-studio.exe` on Windows).
- **Verified reference environment:** macOS, Python `3.15.2`, Node.js `26.12.0`, `openscad-wasm 0.0.4` (OpenSCAD `2025.07.18`, Manifold), Bambu Studio `02.08.02.61`. `rebuild.py` uses Python stdlib only; `build/profiles/` stores the A1 machine, Generic PLA, kit, and thick-lid presets. If you change lid thickness or layer height, update `bottom_shell_layers` in `build/profiles/Lid_57_Thick.json` to match.

### Recorded CAD and Slicing Metrics

| Part | STL print-orientation bounding box (mm) | Solid volume (cm³) |
| --- | --- | ---: |
| C-clip ([01_Clip.stl](print/stl/01_Clip.stl)) | `48.19 × 33.22 × 11.6` | `4.009` |
| Base ([02_Base_57.stl](print/stl/02_Base_57.stl)) | `33.9 × 63.0 × 26.575` | `12.997` |
| Thickened lid ([Lid_57_Thick.stl](print/stl/Lid_57_Thick.stl)) | `33.9 × 63.0 × 9.4` | `4.369` |

- All three STLs are single watertight manifold solids; nominal overlap between printed parts and hardware envelopes measures `0 mm³`.
- Example coax centerline length is `~96 mm`; minimum sampled wire centerline distance to the base shell is `~1.14 mm` (actual wires require subtracting wire radius and leaving bend allowance).
- Re-opening and re-slicing all four `.3mf` projects in Bambu Studio confirmed print order, part heights, zero sparse infill in the lid's first `16` layers, matching filament weights, time estimates within `~10 s`, and no timelapse generated in by-object mode.

### Optional Hardware Clearance Check

[build/check_fit.py](build/check_fit.py) checks nominal part/hardware overlap volumes and wire/coax clearances in a separate Python environment using [build/requirements-fit.txt](build/requirements-fit.txt) (verified on Python `3.14`; not required for slicing):

```sh
python -m pip install -r hardware/s3_backpack/build/requirements-fit.txt
python hardware/s3_backpack/build/check_fit.py
python hardware/s3_backpack/build/check_fit.py tmp/s3_backpack_rebuilt/stl
```

## 7. Attribution and Licensing

The derived snap interfaces (`cad/openscad/snap_rail.stl`, `cad/openscad/snap_socket.stl`) and adapted printable enclosure models (`cad/openscad/*.scad`, `print/stl/*.stl`, `print/3mf/*.3mf`) retain the upstream **CC BY-NC-SA** terms from BDizzle and MisterBeaver. See [ATTRIBUTION.md](ATTRIBUTION.md) for full upstream model links, Bambu Studio preset provenance, Flipper Devices 3D model reference boundaries, and `openscad-wasm` notice, and [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md) for repository-wide provenance.
