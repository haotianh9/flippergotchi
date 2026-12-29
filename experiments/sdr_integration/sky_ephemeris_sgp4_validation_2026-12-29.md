# Sky Ephemeris Validation: Baseline Kepler+J2 vs Clean-Room Standard SGP4 (2026-12-29)

**Offline astrodynamics validation — NOT live RF satellite receptions.** Across four representative LEO orbits evaluated over Marseille (`43.2965 N, 5.3698 E, 12.0 m`) at TLE ages `0 h`, `24 h`, and `72 h` (`24 h` pass windows, `min_el >= 5 deg`), FlipperGotchi's baseline Kepler+J2 propagator (`kepler_j2`) diverges rapidly from clean-room near-Earth SGP4 (`sgp4`, WGS-72): at `72 h` TLE age, time-of-closest-approach (TCA) RMS error reaches **`179.38 s`** (`48.09 deg` peak elevation error; **`1,424.27 Hz`** RMS / **`3,565.65 Hz`** peak Doppler error at `137 MHz`) on sun-synchronous NOAA-19 (`~850 km`, `98.72 deg`), **`93.21 s`** (**`2,846.04 Hz`** RMS / **`7,769.06 Hz`** peak at `437 MHz`) on SO-50 (`~620 km`), **`33.20 s`** (**`1,444.00 Hz`** RMS / **`5,495.46 Hz`** peak at `437 MHz`) on high-drag ISS-class LEO (`~420 km`), and **`16.52 s`** (**`2,679.01 Hz`** RMS / **`9,948.19 Hz`** peak at `1997 MHz`) on a `540 km` LEO Direct-to-Cell (D2C) orbit. Root-cause ablation proves that double-counting first-order $J_2$ mean-motion precession on top of TLE Kozai mean motion $n_0$ accounts for `>95%` of the baseline timing drift on high-inclination orbits (removing `m_dot_j2` drops `72 h` NOAA-19 TCA RMS error from `179.38 s` to **`1.05 s`** and `137 MHz` Doppler RMS error from `1,424.27 Hz` to **`12.70 Hz`**), while omitting $B^*$ atmospheric drag alone adds **`3.26 s`** TCA RMS / **`512.02 Hz`** RMS (**`1,749.40 Hz`** peak) Doppler error at `1997 MHz` on `540 km` LEO D2C and **`8.29 s`** TCA RMS / **`358.77 Hz`** RMS at `437 MHz` on `420 km` ISS-class LEO. Operators should select the clean-room `sgp4` propagator now built into [`analysis/sky_ephemeris.py`](../../analysis/sky_ephemeris.py) and [`tools/radio_observatory_ui.py`](../../tools/radio_observatory_ui.py) for operational pass scheduling and Doppler tracking.

---

## 1. Reference Algorithm, Package Status, and Reproduction Commands

- **Clean-room SGP4 reference (`LicenseRef-MITNC-1.0`):** Implemented in [`analysis/sky_ephemeris.py`](../../analysis/sky_ephemeris.py) directly from the published public-domain mathematical specification in F. R. Hoots & R. L. Roehrich (1980), *Spacetrack Report No. 3: Models for Propagation of NORAD Element Sets*, and D. A. Vallado, P. Crawford, R. Hujsak & T. S. Kelso (2006), *Revisiting Spacetrack Report #3*, AIAA 2006-6753. The implementation uses WGS-72 gravity constants (`mu = 398600.8 km^3/s^2`, `R_E = 6378.135 km`, `J2 = 1.082616e-3`, `J3 = -2.53881e-6`, `J4 = -1.65597e-6`; WGS-84 is also selectable), Brouwer/Kozai mean-motion recovery (`no_unkozai`, `ao`), secular $J_2 / J_2^2 / J_4$ rates, $B^*$ atmospheric drag polynomials ($C_1$–$C_5$, $D_2$–$D_4$), $J_3$ long-period perturbations, $J_2$ short-period osculating corrections, and IAU-1982 GMST TEME-to-ECEF rotation.
- **External Python `sgp4` package status:** Checked dynamically via `sky_ephemeris.get_external_sgp4_info()`. On the validation host (Python `3.13.3`, NumPy `2.5.2`), the third-party `sgp4` package is **not installed** (`installed: false`, `version: null`). When `sgp4` is installed in another environment, `run_sgp4_validation_benchmark()` automatically detects its exact version and cross-checks clean-room SGP4 against it as an external black-box oracle.
- **Test coverage:** [`tests/test_radio_observatory_ui.py`](../../tests/test_radio_observatory_ui.py) (`TestSkyEphemeris.test_cleanroom_sgp4_physics_and_error_comparison`) verifies SGP4 physics checks, error monotonicity across TLE ages, ablation behavior, and `/api/sky/passes?propagator=sgp4` HTTP output.

```powershell
# Self-test including clean-room SGP4 conservation & kinematic checks
python -B analysis/sky_ephemeris.py --selftest

# Full Marseille 0 h / 24 h / 72 h Kepler+J2 vs SGP4 comparison & ablation JSON
python -B analysis/sky_ephemeris.py --validate-sgp4

# Unit tests
python -B -m unittest tests/test_radio_observatory_ui.py -v
```

---

## 2. Independent Physics Verification of Clean-Room SGP4

Because third-party `sgp4` is absent on this offline host, `verify_sgp4_physics()` verifies the clean-room SGP4 equations against four independent analytical and numerical invariants:

| Verification Check | Method & Physical Invariant | Measured Value | Pass Threshold | Result |
| --- | --- | ---: | ---: | :---: |
| Exact two-body reduction | Set $J_2 = J_3 = J_4 = B^* = 0$ on eccentric LEO (`e = 0.0245`) over `0–720 min` vs analytical Kepler `propagate_eci(..., include_j2=False)` | `4.163e-9 km` pos, `4.0e-9 m/s` vel | `< 1e-8 km`, `< 1e-5 m/s` | **PASS** |
| Kinematic derivative consistency | Central difference $(\mathbf{r}(t+\Delta t)-\mathbf{r}(t-\Delta t))/(2\Delta t)$ at $\Delta t = 0.05\ \text{s}$ vs analytical SGP4 $\mathbf{v}(t)$ across 24 orbit points (verifies short-period `mvt`, `rvdot`) | `0.0187 m/s` max mismatch (out of `~7,420 m/s`) | `< 1.5 m/s` | **PASS** |
| $J_2$ energy & $h_z$ conservation | Evaluate $E_{J2} = \frac{1}{2}v^2 - \frac{\mu}{r}(1 - J_2 (R_E/r)^2 \frac{3\sin^2\phi - 1}{2})$ and axial angular momentum $h_z = x v_y - y v_x$ at $B^* = 0$ over `24 h` (confirms $O(J_2)$ short-period oscillations cancel to $O(J_2^2)$) | `1.44e-5` rel. energy spread, `3.74e-6` rel. $h_z$ spread | `< 5e-5` | **PASS** |
| $B^*$ atmospheric drag advance | Compare `zero_bstar=False` vs `zero_bstar=True` at `72 h` on `540 km` LEO-D2C ($B^* = 2.5\times 10^{-4}\ \text{ER}^{-1}$) | `+15.575 km` along-track advance | `> 1.0 km` | **PASS** |

---

## 3. Validation Catalog & Exact-Epoch (`t = epoch + 0 h`) Offset

All four validation TLEs share epoch `2026-12-26T12:00:00Z` (`epoch_day = 360.5`) with realistic non-zero NORAD $B^*$ drag coefficients and checksum-verified lines generated by `get_sgp4_validation_catalog()`. Even at exact TLE epoch `t = epoch + 0 h` (zero elapsed secular drift), `kepler_j2` differs from `sgp4` by `11.76–15.08 km` and `7.48–7.66 m/s` due to unmodeled $J_3$ long-period eccentricity offset, $J_2$ short-period osculating terms, and Kozai vs Brouwer semi-major axis conversion:

| Satellite Profile | NORAD ID | Nominal Freq | Inclination | Perigee Alt | $B^*$ ($\text{ER}^{-1}$) | $\dot{n}/2$ ($\text{rev/day}^2$) | Exact `t = 0 h` ECI Pos Err | Exact `t = 0 h` ECI Vel Err |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| NOAA-19 (Sun-Sync APT) | `33591` | `137.100 MHz` | `98.72 deg` | `840.6 km` | `5.5e-5` | `1.2e-6` | `15.083 km` | `7.628 m/s` |
| SO-50 (Amateur UHF) | `27607` | `436.795 MHz` | `64.56 deg` | `596.3 km` | `1.2e-4` | `3.4e-6` | `13.621 km` | `7.647 m/s` |
| ISS-Class (High-Drag Amateur) | `25544` | `437.800 MHz` | `51.64 deg` | `413.8 km` | `1.8e-4` | `4.5e-5` | `11.755 km` | `7.661 m/s` |
| LEO-D2C Shell (VLEO/LEO) | `99540` | `1997.000 MHz` | `53.20 deg` | `538.6 km` | `2.5e-4` | `2.5e-5` | `12.014 km` | `7.479 m/s` |

---

## 4. Kepler+J2 vs Standard SGP4 Error Over Marseille (`0 h`, `24 h`, `72 h`)

For each TLE age `A in {0 h, 24 h, 72 h}`, complete passes (`max_el >= 5 deg`) are predicted across the `24 h` window `[epoch + A, epoch + A + 24 h]` over Marseille (`43.2965 N, 5.3698 E, 12.0 m`). Timing errors report `kepler_j2 - sgp4` across matched passes; Azimuth (`el < 85 deg` off-zenith), Elevation, ECI state, and Doppler errors are evaluated at identical UTC timestamps every `10 s` from SGP4 AOS to SGP4 LOS.

### 4.1 Pass Timing (AOS / TCA / LOS) & Topocentric Look-Angle Error

| Satellite | TLE Age Window | Matched Passes | AOS RMS / Max (s) | TCA Mean / RMS / Max (s) | LOS RMS / Max (s) | Az RMS / Max (deg) | El RMS / Max (deg) | ECI Pos RMS (km) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| NOAA-19 (`~850 km`, `98.7 deg`) | `0 h` (`0–24 h`) | `5` | `34.12` / `46.40` | `+33.22` / `36.34` / `47.46` | `37.52` / `47.57` | `15.414` / `156.905` | `4.786` / `21.330` | `269.36` |
| NOAA-19 (`~850 km`, `98.7 deg`) | `24 h` (`24–48 h`) | `5` | `81.73` / `97.03` | `+83.25` / `84.56` / `97.14` | `86.68` / `99.37` | `19.829` / `101.993` | `8.574` / `29.163` | `629.85` |
| NOAA-19 (`~850 km`, `98.7 deg`) | `72 h` (`72–96 h`) | `5` | `178.95` / `197.58` | `+178.78` / `179.38` / `196.10` | `179.82` / `198.51` | `39.110` / `141.899` | `16.273` / `48.087` | `1,349.67` |
| SO-50 (`~620 km`, `64.6 deg`) | `0 h` (`0–24 h`) | `6` | `13.65` / `23.44` | `+12.19` / `14.91` / `24.40` | `16.91` / `27.42` | `4.071` / `23.848` | `1.584` / `4.341` | `112.14` |
| SO-50 (`~620 km`, `64.6 deg`) | `24 h` (`24–48 h`) | `6` | `37.57` / `51.33` | `+38.10` / `39.25` / `52.22` | `42.03` / `54.61` | `10.000` / `47.560` | `4.014` / `14.077` | `293.95` |
| SO-50 (`~620 km`, `64.6 deg`) | `72 h` (`72–96 h`) | `6` | `91.12` / `104.53` | `+92.91` / `93.21` / `104.43` | `94.77` / `106.88` | `21.681` / `76.417` | `8.211` / `23.033` | `686.77` |
| ISS-Class (`~420 km`, `51.6 deg`) | `0 h` (`0–24 h`) | `6` | `10.19` / `11.49` | `-7.52` / `7.55` / `8.54` | `4.95` / `6.57` | `2.529` / `10.342` | `1.008` / `3.136` | `56.84` |
| ISS-Class (`~420 km`, `51.6 deg`) | `24 h` (`24–48 h`) | `6` | `19.84` / `21.33` | `-16.83` / `16.83` / `17.20` | `14.31` / `15.23` | `6.964` / `66.804` | `2.656` / `12.686` | `124.85` |
| ISS-Class (`~420 km`, `51.6 deg`) | `72 h` (`72–96 h`) | `6` | `35.88` / `37.03` | `-33.19` / `33.20` / `33.64` | `30.63` / `31.41` | `16.520` / `162.207` | `5.477` / `28.235` | `244.46` |
| LEO-D2C (`~540 km`, `53.2 deg`) | `0 h` (`0–24 h`) | `6` | `5.85` / `6.33` | `-3.10` / `3.12` / `3.61` | `1.16` / `1.88` | `1.511` / `22.253` | `0.519` / `2.221` | `25.25` |
| LEO-D2C (`~540 km`, `53.2 deg`) | `24 h` (`24–48 h`) | `7` | `10.30` / `11.02` | `-7.92` / `7.95` / `8.60` | `5.51` / `6.33` | `2.706` / `25.299` | `1.064` / `4.754` | `58.26` |
| LEO-D2C (`~540 km`, `53.2 deg`) | `72 h` (`72–96 h`) | `7` | `19.17` / `20.63` | `-16.52` / `16.52` / `17.08` | `14.13` / `14.77` | `6.175` / `71.030` | `2.272` / `10.477` | `121.27` |

### 4.2 Instantaneous Doppler Shift Error Across Target RF Bands (`137 / 437 / 1997 MHz`)

Doppler error is computed directly from line-of-sight range-rate error $\Delta \dot{\rho} = \dot{\rho}_{\text{kepler\_j2}} - \dot{\rho}_{\text{sgp4}}$ via $\Delta(\delta f) = -(\Delta \dot{\rho} / c) f_0$ (bold columns indicate each satellite's native operating band):

| Satellite | TLE Age Window | Range-Rate RMS / Max (m/s) | `137 MHz` (NOAA) RMS / Max (Hz) | `437 MHz` (Amateur) RMS / Max (Hz) | `1997 MHz` (LEO D2C) RMS / Max (Hz) |
| --- | --- | ---: | ---: | ---: | ---: |
| NOAA-19 (`137.1 MHz`) | `0 h` (`0–24 h`) | `650.96` / `2,622.36` | **`297.48` / `1,198.37`** | `948.89` / `3,822.54` | `4,336.22` / `17,468.23` |
| NOAA-19 (`137.1 MHz`) | `24 h` (`24–48 h`) | `1,500.49` / `4,979.78` | **`685.70` / `2,275.68`** | `2,187.22` / `7,258.91` | `9,995.16` / `33,171.70` |
| NOAA-19 (`137.1 MHz`) | `72 h` (`72–96 h`) | `3,116.68` / `7,802.60` | **`1,424.27` / `3,565.65`** | `4,543.10` / `11,373.66` | `20,761.04` / `51,975.26` |
| SO-50 (`436.8 MHz`) | `0 h` (`0–24 h`) | `341.30` / `1,328.10` | `155.97` / `606.92` | **`497.51` / `1,935.94`** | `2,273.51` / `8,846.83` |
| SO-50 (`436.8 MHz`) | `24 h` (`24–48 h`) | `875.76` / `3,299.19` | `400.21` / `1,507.67` | **`1,276.58` / `4,809.14`** | `5,833.69` / `21,976.80` |
| SO-50 (`436.8 MHz`) | `72 h` (`72–96 h`) | `1,952.46` / `5,329.76` | `892.24` / `2,435.61` | **`2,846.04` / `7,769.06`** | `13,005.84` / `35,502.99` |
| ISS-Class (`437.8 MHz`) | `0 h` (`0–24 h`) | `230.48` / `723.52` | `105.33` / `330.64` | **`335.97` / `1,054.66`** | `1,535.32` / `4,819.57` |
| ISS-Class (`437.8 MHz`) | `24 h` (`24–48 h`) | `506.40` / `1,982.15` | `231.42` / `905.81` | **`738.17` / `2,889.33`** | `3,373.28` / `13,203.65` |
| ISS-Class (`437.8 MHz`) | `72 h` (`72–96 h`) | `990.62` / `3,770.02` | `452.70` / `1,722.83` | **`1,444.00` / `5,495.46`** | `6,598.79` / `25,113.11` |
| LEO-D2C (`1997.0 MHz`) | `0 h` (`0–24 h`) | `83.96` / `279.95` | `38.37` / `127.93` | `122.39` / `408.08` | **`559.31` / `1,864.84`** |
| LEO-D2C (`1997.0 MHz`) | `24 h` (`24–48 h`) | `192.89` / `672.79` | `88.15` / `307.45` | `281.17` / `980.70` | **`1,284.88` / `4,481.61`** |
| LEO-D2C (`1997.0 MHz`) | `72 h` (`72–96 h`) | `402.18` / `1,493.44` | `183.79` / `682.48` | `586.24` / `2,176.95` | **`2,679.01` / `9,948.19`** |

---

## 5. Physical Root-Cause Ablation (`24 h` & `72 h`)

Two controlled ablations isolate why `kepler_j2` diverges from `sgp4`:

1. **Kozai $n_0$ / `m_dot_j2` double-counting (`kepler_j2_no_mdot` vs `sgp4`):** NORAD TLE mean motion $n_0$ is already a Kozai mean motion containing first-order $J_2$ drift ($n_0 \approx n_0''(1 + \delta_0)$). Adding `m_dot_j2` on top of $n_0$ double-counts $\delta_0 n_0 \propto (3\cos^2 i - 1)$. For polar sun-synchronous NOAA-19 ($i = 98.72^\circ$, $3\cos^2 i - 1 = -0.931$), this injects a `-51 s/day` secular mean-anomaly bias (late passes, positive TCA error); for ISS ($i = 51.64^\circ$, $3\cos^2 i - 1 = +0.155$), the sign flips (early passes, negative TCA error).
2. **Missing $B^*$ atmospheric drag (`sgp4_zero_bstar` vs `sgp4`):** Setting $B^* = 0$ inside SGP4 isolates pure atmospheric drag deceleration/along-track acceleration over `24–72 h`.

| Satellite (Native Band) | Age | Model Variant | TCA RMS (s) | El RMS (deg) | ECI Pos RMS (km) | Native Doppler RMS / Max (Hz) | Dominant Error Mechanism |
| --- | ---: | --- | ---: | ---: | ---: | ---: | --- |
| NOAA-19 (`137.1 MHz`) | `72 h` | `kepler_j2` (baseline) | `179.38` | `16.273` | `1,349.67` | `1,425.31` / `3,568.26` | Kozai $n_0$ double-counting (`>99%`) |
| NOAA-19 (`137.1 MHz`) | `72 h` | `kepler_j2_no_mdot` | **`1.05`** | **`0.160`** | `10.66` | **`12.71` / `38.95`** | $J_2$ short-period + $J_3$ + $J_2^2/J_4$ |
| NOAA-19 (`137.1 MHz`) | `72 h` | `sgp4_zero_bstar` | `0.81` | `0.008` | `0.60` | `0.66` / `1.79` | Weak drag at `850 km` (`B* = 5.5e-5`) |
| SO-50 (`436.8 MHz`) | `72 h` | `kepler_j2` (baseline) | `93.21` | `8.211` | `686.77` | `2,844.71` / `7,765.41` | Kozai $n_0$ double-counting (`>98%`) |
| SO-50 (`436.8 MHz`) | `72 h` | `kepler_j2_no_mdot` | **`1.16`** | **`0.173`** | `9.38` | **`39.35` / `135.93`** | $J_2$ short-period + $J_3$ + drag mismatch |
| SO-50 (`436.8 MHz`) | `72 h` | `sgp4_zero_bstar` | `1.16` | `0.062` | `5.00` | `21.32` / `57.39` | Moderate drag at `620 km` (`B* = 1.2e-4`) |
| ISS-Class (`437.8 MHz`) | `72 h` | `kepler_j2` (baseline) | `33.20` | `5.477` | `244.46` | `1,446.64` / `5,505.52` | Kozai double-counting + $B^*$ drag |
| ISS-Class (`437.8 MHz`) | `72 h` | `kepler_j2_no_mdot` | `4.19` | `0.673` | `30.96` | `181.69` / `608.94` | `ndot/2` vs full $B^*$ drag divergence |
| ISS-Class (`437.8 MHz`) | `72 h` | `sgp4_zero_bstar` | `8.29` | `1.398` | `60.33` | `359.43` / `1,336.36` | Strong drag at `420 km` (`B* = 1.8e-4`) |
| LEO-D2C (`1997.0 MHz`) | `24 h` | `kepler_j2` (baseline) | `7.95` | `1.064` | `58.26` | `1,284.88` / `4,481.61` | Kozai double-counting + $B^*$ drag |
| LEO-D2C (`1997.0 MHz`) | `24 h` | `kepler_j2_no_mdot` | `0.83` | `0.229` | `8.62` | `176.34` / `638.18` | $J_2$ short-period + $J_3$ terms |
| LEO-D2C (`1997.0 MHz`) | `24 h` | `sgp4_zero_bstar` | `0.76` | `0.095` | `4.96` | `110.35` / `458.61` | Drag at `540 km` (`B* = 2.5e-4`) |
| LEO-D2C (`1997.0 MHz`) | `72 h` | `kepler_j2` (baseline) | `16.52` | `2.272` | `121.27` | `2,679.01` / `9,948.19` | Kozai double-counting + $B^*$ drag |
| LEO-D2C (`1997.0 MHz`) | `72 h` | `kepler_j2_no_mdot` | **`0.98`** | **`0.231`** | `10.39` | **`214.80` / `843.38`** | Short-period + `ndot/2` vs $B^*$ residual |
| LEO-D2C (`1997.0 MHz`) | `72 h` | `sgp4_zero_bstar` | `3.26` | `0.420` | `23.20` | `512.02` / `1,749.41` | $B^*$ drag alone = `1.75 kHz` peak @ `1997 MHz` |

---

## 6. Operational Implications for FlipperGotchi SDR & Cellular Reception

- **VHF `137 MHz` NOAA APT / LRPT (`~34–40 kHz` IF bandwidth, `±3.1 kHz` total Doppler swing):** At `72 h`, `kepler_j2` misses NOAA-19 pass timing by `~3 min` and mispredicts Doppler by up to `3.57 kHz` (exceeding the full half-pass Doppler swing). Switching to `propagator="sgp4"` removes both the Kozai double-counting bias and $J_2$/$J_3$ osculating errors.
- **UHF `437 MHz` Narrowband Amateur Satellites (`12.5–25 kHz` FM / `2.4 kHz` SSB):** Even at `24 h`, `kepler_j2` introduces `1.28 kHz` RMS (`4.81 kHz` peak) Doppler error on SO-50, which shifts a narrowband SSB passband completely off-channel; `sgp4` is required for closed-loop Doppler tuning.
- **LEO Direct-to-Cell `1997 MHz` (`15 kHz` LTE/NR subcarrier spacing; cf. [Stage 3/4 Benchmark](space_observatory_cleanroom_benchmark_2026-12-28.md)):** At `72 h`, `kepler_j2` produces `9.95 kHz` peak Doppler error (two-thirds of one `15 kHz` LTE subcarrier), and even without Kozai double-counting, omitting $B^*$ drag adds `1.75 kHz` peak error at `540 km`. Using `sgp4` with TLEs fresher than `24–48 h` keeps orbital Doppler prediction error well below a single LTE subcarrier while the host WP3 wide-CFO decoder absorbs residual receiver crystal offset.

---

## 7. Honest Limits

- **No third-party `sgp4` binary oracle on this host:** Because `pip` package `sgp4` was not installed in this offline Python `3.13.3` environment, the baseline comparison used FlipperGotchi's clean-room pure-MITNC SGP4 implementation (`Hoots & Roehrich 1980` / `Vallado et al. 2006`). Independent two-body reduction (`4.16e-9 km`), central-difference velocity consistency (`0.0187 m/s`), $J_2$ energy/$h_z$ conservation (`1.44e-5` / `3.74e-6`), and $B^*$ drag checks all pass; running `python -B analysis/sky_ephemeris.py --validate-sgp4` on a machine with Python `sgp4` installed automatically executes the external black-box oracle check as well.
- **Near-Earth LEO scope only:** Clean-room SGP4 implements the near-Earth model (orbital period `< 225 min`, covering all LEO weather, amateur, ISS, and D2C constellations). Deep-space SDP4 lunar/solar resonances (`period >= 225 min`, e.g., GPS/MEO/GEO) are explicitly rejected with `ValueError`.
- **Frame & timing simplifications:** TEME-to-ECEF conversion uses IAU-1982 GMST with `UT1 = UTC` and omits sub-arcsecond EOP polar motion (`xp, yp`) and atmospheric refraction below `5 deg` elevation; these introduce `< 10 m` position error, well below typical `~1 km` NORAD TLE accuracy.
- **Offline synthetic TLE validation:** Validation TLEs use representative orbital elements and $B^*$ values rather than live Space-Track pulls or real over-the-air satellite Doppler recordings.
