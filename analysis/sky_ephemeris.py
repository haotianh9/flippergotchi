#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Original clean-room LEO Keplerian/TLE and SGP4 orbit propagator & Doppler predictor.

Provides offline, stdlib-only satellite orbital pass prediction, topocentric
azimuth/elevation look angles, slant range, line-of-sight range rate, and
Doppler shift curves:

    delta_f(t) = -(v_los(t) / c) * f_0

Includes:
1. Baseline two-body Keplerian + secular J2 propagator with WGS-84 ECEF/ENU
   coordinate transforms (``kepler_j2``).
2. Clean-room pure-MITNC near-Earth SGP4 propagator (``sgp4``) implemented from
   the published public-domain mathematical formulation in Hoots & Roehrich
   (1980), *Spacetrack Report No. 3*, and Vallado, Crawford, Hujsak & Kelso
   (2006), *Revisiting Spacetrack Report #3* (AIAA 2006-6753): Brouwer/Kozai
   mean-motion recovery, secular J2/J2^2/J4 rates, B* atmospheric drag
   polynomials (C1-C5, D2-D4), J3 long-period perturbations, and J2
   short-period osculating corrections.
3. Optional external Python ``sgp4`` black-box oracle hook when installed, plus
   quantitative pass-timing, Az/El, and Doppler error comparison routines.

Contains zero third-party GPL code and requires zero network access.

Usage:
    python -B analysis/sky_ephemeris.py --selftest
    python -B analysis/sky_ephemeris.py --validate-sgp4
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from dataclasses import dataclass
from typing import Any, Sequence

# WGS-84 & Earth gravitational constants (standard textbook values).
MU_EARTH_KM3_S2: float = 398600.4418
R_EARTH_EQ_KM: float = 6378.137
WGS84_FLATTENING: float = 1.0 / 298.257223563
WGS84_E2: float = WGS84_FLATTENING * (2.0 - WGS84_FLATTENING)
J2_EARTH: float = 1.08262668e-3
OMEGA_EARTH_RAD_S: float = 7.2921150e-5
SPEED_OF_LIGHT_M_S: float = 299_792_458.0
SECONDS_PER_DAY: float = 86_400.0

# Default observatory location: Marseille, France (user-configurable).
DEFAULT_OBSERVER_NAME: str = "Marseille"
DEFAULT_OBSERVER_LAT: float = 43.2965
DEFAULT_OBSERVER_LON: float = 5.3698
DEFAULT_OBSERVER_ALT_M: float = 12.0

# TLE staleness thresholds & fail-closed signal attribution defaults.
TLE_FRESH_MAX_HOURS: float = 24.0
TLE_AGING_MAX_HOURS: float = 72.0
# Legacy constant retained for backwards compatibility with existing UI callers;
# prefer ReceiverCalibrationModel in attribute_signal_to_pass().
DEFAULT_RX_XTAL_UNCERTAINTY_HZ: float = 2_500.0
DEFAULT_BAND_TOLERANCE_MHZ: float = 0.5

# Space-Track Alpha-5 catalog number alphabet (excludes 'I' and 'O').
_ALPHA5_ALPHABET: str = "0123456789ABCDEFGHJKLMNPQRSTUVWXYZ"
_ALPHA5_TO_INT: dict[str, int] = {ch: idx for idx, ch in enumerate(_ALPHA5_ALPHABET)}


@dataclass(frozen=True)
class ReceiverCalibrationModel:
    """Bounded receiver frequency-offset and drift calibration model.

    Computes carrier-dependent offset bound:
        B_0(f_MHz) = fixed_offset_uncertainty_hz + ppm_uncertainty * f_MHz
    and linear drift bound ``B_1 = drift_bound_hz_s`` so attribution never relies
    on an unphysical carrier-independent constant such as a hardcoded 2500 Hz.
    """

    name: str = "esp32s3_uncalibrated_40mhz_xtal"
    ppm_uncertainty: float = 25.0
    fixed_offset_uncertainty_hz: float = 500.0
    drift_bound_hz_s: float = 2.0
    calibrated: bool = False
    reference_source: str = "uncalibrated_crystal_spec"

    def offset_bound_hz(self, carrier_freq_mhz: float) -> float:
        """Return total receiver offset bound B_0 in Hz at ``carrier_freq_mhz``."""
        f_mhz = max(0.0, float(carrier_freq_mhz))
        return float(self.fixed_offset_uncertainty_hz) + abs(float(self.ppm_uncertainty)) * f_mhz

    def to_dict(self, carrier_freq_mhz: float | None = None) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "ppm_uncertainty": round(float(self.ppm_uncertainty), 4),
            "fixed_offset_uncertainty_hz": round(float(self.fixed_offset_uncertainty_hz), 2),
            "drift_bound_hz_s": round(float(self.drift_bound_hz_s), 4),
            "calibrated": bool(self.calibrated),
            "reference_source": self.reference_source,
        }
        if carrier_freq_mhz is not None:
            out["carrier_freq_mhz"] = round(float(carrier_freq_mhz), 6)
            out["effective_b0_hz"] = round(self.offset_bound_hz(carrier_freq_mhz), 2)
        return out


DEFAULT_RX_CALIBRATION_MODEL = ReceiverCalibrationModel()

RX_CALIBRATION_PRESETS: dict[str, ReceiverCalibrationModel] = {
    "esp32s3_uncalibrated": DEFAULT_RX_CALIBRATION_MODEL,
    "esp32s3_lte_calibrated": ReceiverCalibrationModel(
        name="esp32s3_lte_calibrated",
        ppm_uncertainty=2.0,
        fixed_offset_uncertainty_hz=300.0,
        drift_bound_hz_s=1.0,
        calibrated=True,
        reference_source="lte_terrestrial_reference_calibration",
    ),
    "esp32s3_ble_calibrated": ReceiverCalibrationModel(
        name="esp32s3_ble_calibrated",
        ppm_uncertainty=5.0,
        fixed_offset_uncertainty_hz=500.0,
        drift_bound_hz_s=1.5,
        calibrated=True,
        reference_source="ble_advertising_reference_calibration",
    ),
    "flipper_cc1101": ReceiverCalibrationModel(
        name="flipper_cc1101_subghz",
        ppm_uncertainty=15.0,
        fixed_offset_uncertainty_hz=1000.0,
        drift_bound_hz_s=2.0,
        calibrated=False,
        reference_source="cc1101_26mhz_xtal_spec",
    ),
}


def resolve_rx_calibration_model(
    model: ReceiverCalibrationModel | dict[str, Any] | str | None = None,
) -> ReceiverCalibrationModel:
    """Normalize a preset name, dict, or ReceiverCalibrationModel instance."""
    if model is None:
        return DEFAULT_RX_CALIBRATION_MODEL
    if isinstance(model, ReceiverCalibrationModel):
        return model
    if isinstance(model, str):
        key = model.strip().lower()
        if key in RX_CALIBRATION_PRESETS:
            return RX_CALIBRATION_PRESETS[key]
        raise ValueError(
            f"unknown receiver calibration preset {model!r}; expected one of {sorted(RX_CALIBRATION_PRESETS)}"
        )
    if isinstance(model, dict):
        if "b0_hz" in model or "B0_hz" in model or "b0_bound_hz" in model:
            b0 = float(model.get("b0_hz", model.get("B0_hz", model.get("b0_bound_hz", 0.0))))
            b1 = float(model.get("b1_hz_s", model.get("B1_hz_s", model.get("b1_bound_hz_s", model.get("drift_bound_hz_s", 2.0)))))
            if not (math.isfinite(b0) and b0 >= 0.0 and math.isfinite(b1) and b1 >= 0.0):
                raise ValueError("receiver calibration bounds must be finite and non-negative")
            return ReceiverCalibrationModel(
                name=str(model.get("name", "explicit_bounds")),
                ppm_uncertainty=0.0,
                fixed_offset_uncertainty_hz=b0,
                drift_bound_hz_s=b1,
                calibrated=bool(model.get("calibrated", True)),
                reference_source=str(model.get("reference_source", "caller_explicit_bounds")),
            )
        ppm = float(model.get("ppm_uncertainty", DEFAULT_RX_CALIBRATION_MODEL.ppm_uncertainty))
        fixed = float(
            model.get(
                "fixed_offset_uncertainty_hz",
                DEFAULT_RX_CALIBRATION_MODEL.fixed_offset_uncertainty_hz,
            )
        )
        drift = float(
            model.get("drift_bound_hz_s", model.get("b1_hz_s", DEFAULT_RX_CALIBRATION_MODEL.drift_bound_hz_s))
        )
        if not (
            math.isfinite(ppm)
            and ppm >= 0.0
            and math.isfinite(fixed)
            and fixed >= 0.0
            and math.isfinite(drift)
            and drift >= 0.0
        ):
            raise ValueError("receiver calibration model values must be finite and non-negative")
        return ReceiverCalibrationModel(
            name=str(model.get("name", "custom_rx_calibration")),
            ppm_uncertainty=ppm,
            fixed_offset_uncertainty_hz=fixed,
            drift_bound_hz_s=drift,
            calibrated=bool(model.get("calibrated", False)),
            reference_source=str(model.get("reference_source", "custom_dict")),
        )
    raise TypeError(f"unsupported rx_calibration_model type: {type(model).__name__}")


def encode_norad_alpha5(norad_id: int) -> str:
    """Encode a NORAD catalog ID (0..339999) into a 5-char TLE / Alpha-5 string."""
    nid = int(norad_id)
    if nid < 0 or nid > 339_999:
        raise ValueError(f"NORAD ID {nid} exceeds 5-char Alpha-5 TLE range [0, 339999]")
    if nid <= 99_999:
        return f"{nid:05d}"
    lead = nid // 10_000
    rem = nid % 10_000
    return f"{_ALPHA5_ALPHABET[lead]}{rem:04d}"


def decode_norad_alpha5(field: str) -> int:
    """Decode a 5-char numeric or Alpha-5 NORAD catalog number."""
    s = field.strip().upper()
    if not s:
        raise ValueError("empty NORAD catalog number field")
    if s.isdigit():
        return int(s, 10)
    if len(s) == 5 and s[0] in _ALPHA5_TO_INT and s[1:].isdigit():
        return _ALPHA5_TO_INT[s[0]] * 10_000 + int(s[1:], 10)
    raise ValueError(f"invalid NORAD / Alpha-5 catalog number: {field!r}")


@dataclass(frozen=True)
class TLEElement:
    """Parsed NORAD Two-Line Element orbital parameter set."""

    name: str
    norad_id: int
    classification: str
    intl_designator: str
    epoch_year: int
    epoch_day: float
    epoch_utc: dt.datetime
    ndot_over_2: float
    nddot_over_6: float
    bstar: float
    inclination_deg: float
    raan_deg: float
    eccentricity: float
    arg_perigee_deg: float
    mean_anomaly_deg: float
    mean_motion_rev_day: float
    rev_number: int
    line1: str
    line2: str
    nominal_freq_mhz: float = 137.100
    band_label: str = "VHF LEO"
    source_format: str = "tle"
    object_id: str = ""

    @property
    def mean_motion_rad_s(self) -> float:
        return (2.0 * math.pi * self.mean_motion_rev_day) / SECONDS_PER_DAY

    @property
    def semi_major_axis_km(self) -> float:
        n = self.mean_motion_rad_s
        return (MU_EARTH_KM3_S2 / (n * n)) ** (1.0 / 3.0)

    @property
    def orbital_period_s(self) -> float:
        return SECONDS_PER_DAY / self.mean_motion_rev_day

    @property
    def perigee_alt_km(self) -> float:
        return self.semi_major_axis_km * (1.0 - self.eccentricity) - R_EARTH_EQ_KM

    @property
    def apogee_alt_km(self) -> float:
        return self.semi_major_axis_km * (1.0 + self.eccentricity) - R_EARTH_EQ_KM

    def to_summary_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "norad_id": self.norad_id,
            "intl_designator": self.intl_designator,
            "epoch_utc": self.epoch_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "inclination_deg": round(self.inclination_deg, 4),
            "eccentricity": round(self.eccentricity, 7),
            "mean_motion_rev_day": round(self.mean_motion_rev_day, 8),
            "bstar": self.bstar,
            "period_min": round(self.orbital_period_s / 60.0, 2),
            "perigee_alt_km": round(self.perigee_alt_km, 1),
            "apogee_alt_km": round(self.apogee_alt_km, 1),
            "nominal_freq_mhz": self.nominal_freq_mhz,
            "band_label": self.band_label,
            "source_format": self.source_format,
            "object_id": self.object_id or self.intl_designator,
            "line1": self.line1,
            "line2": self.line2,
        }


def tle_checksum(line: str) -> int:
    """Compute NORAD TLE modulo-10 checksum over the first 68 characters."""
    if len(line) < 68:
        raise ValueError(f"TLE line too short for checksum ({len(line)} < 68)")
    total = 0
    for ch in line[:68]:
        if ch.isdigit():
            total += int(ch)
        elif ch == "-":
            total += 1
    return total % 10


def _parse_tle_exp(field: str) -> float:
    """Parse TLE assumed-decimal exponential field like ' 12345-4' or '-00000-0'."""
    s = field.strip()
    if not s:
        return 0.0
    sign = -1.0 if s[0] == "-" else 1.0
    if s[0] in "+-":
        s = s[1:]
    exp_pos = max(s.rfind("+"), s.rfind("-"))
    if exp_pos > 0:
        mant_str = s[:exp_pos]
        exp_val = int(s[exp_pos:])
    else:
        mant_str = s
        exp_val = 0
    mant = float(f"0.{mant_str}") if mant_str else 0.0
    return sign * mant * (10.0 ** exp_val)


def _format_tle_exp(value: float) -> str:
    """Format a floating-point number into an 8-char TLE assumed-decimal exponential field."""
    if abs(value) < 1e-12:
        return " 00000-0"
    sign = "-" if value < 0.0 else " "
    abs_v = abs(value)
    exp = int(math.floor(math.log10(abs_v))) + 1
    mant_scaled = int(round((abs_v / (10.0 ** exp)) * 100_000.0))
    if mant_scaled >= 100_000:
        mant_scaled = 10_000
        exp += 1
    if exp < -9 or exp > 9:
        raise ValueError(f"TLE exponential field out of single-digit exponent range: {value!r}")
    exp_sign = "-" if exp < 0 else "+"
    return f"{sign}{mant_scaled:05d}{exp_sign}{abs(exp):1d}"


def build_tle_lines(
    *,
    norad_id: int,
    intl_designator: str,
    epoch_year: int,
    epoch_day: float,
    inclination_deg: float,
    raan_deg: float,
    eccentricity: float,
    arg_perigee_deg: float,
    mean_anomaly_deg: float,
    mean_motion_rev_day: float,
    ndot_over_2: float = 0.00000100,
    bstar: float = 0.0,
    rev_number: int = 10000,
) -> tuple[str, str]:
    """Construct a checksum-verified NORAD 2-line element pair."""
    yy = epoch_year % 100
    ndot_abs = abs(ndot_over_2)
    ndot_sign = "-" if ndot_over_2 < 0.0 else " "
    ndot_frac = f"{ndot_abs:.8f}".lstrip("0")
    if not ndot_frac.startswith("."):
        ndot_frac = "." + ndot_frac
    ndot_field = f"{ndot_sign}{ndot_frac[:9]:9s}"
    bstar_field = _format_tle_exp(bstar)

    norad_field = encode_norad_alpha5(norad_id)
    l1_body = (
        f"1 {norad_field}U {intl_designator:<8.8s} "
        f"{yy:02d}{epoch_day:012.8f} {ndot_field}  00000-0 {bstar_field} 0  999"
    )
    if len(l1_body) != 68:
        raise ValueError(f"internal TLE line1 width mismatch: {len(l1_body)}")
    l1 = f"{l1_body}{tle_checksum(l1_body)}"

    ecc_digits = int(round(eccentricity * 1e7))
    l2_body = (
        f"2 {norad_field} "
        f"{inclination_deg:8.4f} "
        f"{raan_deg % 360.0:8.4f} "
        f"{ecc_digits:07d} "
        f"{arg_perigee_deg % 360.0:8.4f} "
        f"{mean_anomaly_deg % 360.0:8.4f} "
        f"{mean_motion_rev_day:11.8f}"
        f"{rev_number % 100000:5d}"
    )
    if len(l2_body) != 68:
        raise ValueError(f"internal TLE line2 width mismatch: {len(l2_body)}")
    l2 = f"{l2_body}{tle_checksum(l2_body)}"
    return l1, l2


def parse_tle(
    line1: str,
    line2: str,
    name: str = "",
    *,
    nominal_freq_mhz: float = 137.100,
    band_label: str = "VHF LEO",
    verify_checksum: bool = True,
) -> TLEElement:
    """Parse and validate a NORAD Two-Line Element pair."""
    l1 = line1.rstrip("\r\n")
    l2 = line2.rstrip("\r\n")
    if len(l1) < 68 or len(l2) < 68:
        raise ValueError("TLE lines must be at least 68 characters long")
    if l1[0] != "1" or l2[0] != "2":
        raise ValueError("TLE must begin with line indicators '1' and '2'")

    if verify_checksum:
        if len(l1) >= 69 and l1[68].isdigit():
            exp1 = tle_checksum(l1)
            if int(l1[68]) != exp1:
                raise ValueError(f"TLE line 1 checksum mismatch: got {l1[68]}, expected {exp1}")
        if len(l2) >= 69 and l2[68].isdigit():
            exp2 = tle_checksum(l2)
            if int(l2[68]) != exp2:
                raise ValueError(f"TLE line 2 checksum mismatch: got {l2[68]}, expected {exp2}")

    sat1 = decode_norad_alpha5(l1[2:7])
    sat2 = decode_norad_alpha5(l2[2:7])
    if sat1 != sat2:
        raise ValueError(f"TLE catalog number mismatch between lines ({sat1} != {sat2})")

    classification = l1[7:8].strip() or "U"
    intl_des = l1[9:17].strip()
    yy = int(l1[18:20].strip())
    epoch_year = 1900 + yy if yy >= 57 else 2000 + yy
    epoch_day = float(l1[20:32].strip())
    epoch_utc = dt.datetime(epoch_year, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(
        days=epoch_day - 1.0
    )

    ndot_over_2 = float(l1[33:43].strip())
    nddot_over_6 = _parse_tle_exp(l1[44:52])
    bstar = _parse_tle_exp(l1[53:61])

    inclination_deg = float(l2[8:16].strip())
    raan_deg = float(l2[17:25].strip())
    eccentricity = float(f"0.{l2[26:33].strip()}")
    arg_perigee_deg = float(l2[34:42].strip())
    mean_anomaly_deg = float(l2[43:51].strip())
    mean_motion_rev_day = float(l2[52:63].strip())
    rev_str = l2[63:68].strip()
    rev_number = int(rev_str) if rev_str.isdigit() else 0

    if not (0.0 <= eccentricity < 1.0):
        raise ValueError(f"invalid elliptical eccentricity: {eccentricity}")
    if mean_motion_rev_day <= 0.0:
        raise ValueError(f"mean motion must be positive, got {mean_motion_rev_day}")

    sat_name = name.strip() or f"SAT-{sat1}"
    tle = TLEElement(
        name=sat_name,
        norad_id=sat1,
        classification=classification,
        intl_designator=intl_des,
        epoch_year=epoch_year,
        epoch_day=epoch_day,
        epoch_utc=epoch_utc,
        ndot_over_2=ndot_over_2,
        nddot_over_6=nddot_over_6,
        bstar=bstar,
        inclination_deg=inclination_deg,
        raan_deg=raan_deg,
        eccentricity=eccentricity,
        arg_perigee_deg=arg_perigee_deg,
        mean_anomaly_deg=mean_anomaly_deg,
        mean_motion_rev_day=mean_motion_rev_day,
        rev_number=rev_number,
        line1=l1,
        line2=l2,
        nominal_freq_mhz=float(nominal_freq_mhz),
        band_label=band_label,
    )
    if tle.semi_major_axis_km <= R_EARTH_EQ_KM:
        raise ValueError("orbit semi-major axis lies inside Earth radius")
    return tle


def parse_tle_text(
    text: str,
    *,
    default_freq_mhz: float = 145.800,
    band_label: str = "Custom TLE",
    verify_checksum: bool = True,
) -> list[TLEElement]:
    """Parse one or more 2-line or 3-line TLE entries from raw text."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out: list[TLEElement] = []
    idx = 0
    while idx < len(lines):
        if lines[idx].startswith("1 ") and idx + 1 < len(lines) and lines[idx + 1].startswith("2 "):
            out.append(
                parse_tle(
                    lines[idx],
                    lines[idx + 1],
                    nominal_freq_mhz=default_freq_mhz,
                    band_label=band_label,
                    verify_checksum=verify_checksum,
                )
            )
            idx += 2
        elif (
            idx + 2 < len(lines)
            and lines[idx + 1].startswith("1 ")
            and lines[idx + 2].startswith("2 ")
        ):
            out.append(
                parse_tle(
                    lines[idx + 1],
                    lines[idx + 2],
                    name=lines[idx],
                    nominal_freq_mhz=default_freq_mhz,
                    band_label=band_label,
                    verify_checksum=verify_checksum,
                )
            )
            idx += 3
        else:
            raise ValueError(f"malformed TLE block near line {idx + 1}: {lines[idx]!r}")
    if not out:
        raise ValueError("no TLE entries found in input text")
    return out


def _compact_intl_designator(object_id: str) -> str:
    """Convert CCSDS OMM OBJECT_ID like '1998-067A' into compact TLE form '98067A'."""
    raw = str(object_id or "").strip()
    if not raw:
        return ""
    if "-" in raw:
        yr_part, rest = raw.split("-", 1)
        if len(yr_part) == 4 and yr_part.isdigit():
            return f"{yr_part[2:]}{rest}"[:8]
    return raw[:8]


def parse_omm_record(
    record: dict[str, Any],
    *,
    nominal_freq_mhz: float = 137.100,
    band_label: str = "OMM Catalog",
) -> TLEElement:
    """Parse a single CCSDS / CelesTrak OMM GP JSON object into a ``TLEElement``.

    Supports arbitrary integer NORAD catalog IDs including >5-digit IDs
    (Alpha-5 and 6-to-9-digit catalog numbers) without truncating precision.
    """
    if not isinstance(record, dict):
        raise ValueError("OMM record must be a JSON object")

    req_fields = (
        "EPOCH",
        "MEAN_MOTION",
        "ECCENTRICITY",
        "INCLINATION",
        "RA_OF_ASC_NODE",
        "ARG_OF_PERICENTER",
        "MEAN_ANOMALY",
        "NORAD_CAT_ID",
    )
    missing = [f for f in req_fields if record.get(f) is None]
    if missing:
        raise ValueError(f"OMM record missing required field(s): {', '.join(missing)}")

    norad_id = int(record["NORAD_CAT_ID"])
    if norad_id <= 0:
        raise ValueError(f"OMM NORAD_CAT_ID must be positive, got {norad_id}")

    epoch_utc = _parse_utc_timestamp(str(record["EPOCH"]))
    jan1 = dt.datetime(epoch_utc.year, 1, 1, tzinfo=dt.timezone.utc)
    epoch_day = 1.0 + (epoch_utc - jan1).total_seconds() / SECONDS_PER_DAY

    name = str(record.get("OBJECT_NAME") or f"SAT-{norad_id}").strip()
    object_id = str(record.get("OBJECT_ID") or "").strip()
    intl_des = _compact_intl_designator(object_id)
    classification = str(record.get("CLASSIFICATION_TYPE") or "U").strip()[:1] or "U"

    inc = float(record["INCLINATION"])
    raan = float(record["RA_OF_ASC_NODE"])
    ecc = float(record["ECCENTRICITY"])
    argp = float(record["ARG_OF_PERICENTER"])
    mean_anom = float(record["MEAN_ANOMALY"])
    mean_motion = float(record["MEAN_MOTION"])
    ndot_over_2 = float(record.get("MEAN_MOTION_DOT") or 0.0)
    nddot_over_6 = float(record.get("MEAN_MOTION_DDOT") or 0.0)
    bstar = float(record.get("BSTAR") or 0.0)
    rev_number = int(record.get("REV_AT_EPOCH") or 0)

    if not (0.0 <= ecc < 1.0):
        raise ValueError(f"invalid elliptical eccentricity in OMM record: {ecc}")
    if mean_motion <= 0.0:
        raise ValueError(f"OMM MEAN_MOTION must be positive, got {mean_motion}")

    # Synthesize valid TLE lines when representable (including Alpha-5 up to 339999);
    # for >339999 IDs or extreme B* exponents, retain exact OMM identity strings.
    line1 = f"OMM1:{norad_id}:{epoch_utc.strftime('%Y-%m-%dT%H:%M:%S.%fZ')}"
    line2 = f"OMM2:{norad_id}:{inc:.6f}:{raan:.6f}:{ecc:.8f}:{mean_motion:.8f}"
    if 0 <= norad_id <= 339_999:
        try:
            line1, line2 = build_tle_lines(
                norad_id=norad_id,
                intl_designator=intl_des,
                epoch_year=epoch_utc.year,
                epoch_day=epoch_day,
                inclination_deg=inc,
                raan_deg=raan,
                eccentricity=ecc,
                arg_perigee_deg=argp,
                mean_anomaly_deg=mean_anom,
                mean_motion_rev_day=mean_motion,
                ndot_over_2=ndot_over_2,
                bstar=bstar,
                rev_number=rev_number,
            )
        except ValueError:
            pass

    elem = TLEElement(
        name=name,
        norad_id=norad_id,
        classification=classification,
        intl_designator=intl_des,
        epoch_year=epoch_utc.year,
        epoch_day=epoch_day,
        epoch_utc=epoch_utc,
        ndot_over_2=ndot_over_2,
        nddot_over_6=nddot_over_6,
        bstar=bstar,
        inclination_deg=inc,
        raan_deg=raan,
        eccentricity=ecc,
        arg_perigee_deg=argp,
        mean_anomaly_deg=mean_anom,
        mean_motion_rev_day=mean_motion,
        rev_number=rev_number,
        line1=line1,
        line2=line2,
        nominal_freq_mhz=float(nominal_freq_mhz),
        band_label=band_label,
        source_format="omm_json",
        object_id=object_id,
    )
    if elem.semi_major_axis_km <= R_EARTH_EQ_KM:
        raise ValueError("OMM orbit semi-major axis lies inside Earth radius")
    return elem


def parse_omm_json(
    payload: str | bytes | Sequence[dict[str, Any]] | dict[str, Any],
    *,
    default_freq_mhz: float = 137.100,
    band_label: str = "OMM Catalog",
) -> list[TLEElement]:
    """Parse a CelesTrak / CCSDS OMM JSON array (or single object) into ``TLEElement``s."""
    if isinstance(payload, (bytes, bytearray)):
        data = json.loads(payload.decode("utf-8"))
    elif isinstance(payload, str):
        data = json.loads(payload)
    else:
        data = payload

    if isinstance(data, dict):
        if "records" in data and isinstance(data["records"], list):
            records = data["records"]
        elif "data" in data and isinstance(data["data"], list):
            records = data["data"]
        else:
            records = [data]
    elif isinstance(data, Sequence):
        records = list(data)
    else:
        raise ValueError("OMM JSON payload must be a JSON object or array of objects")

    out = [
        parse_omm_record(rec, nominal_freq_mhz=default_freq_mhz, band_label=band_label)
        for rec in records
    ]
    if not out:
        raise ValueError("no OMM entries found in JSON payload")
    return out


# =====================================================================
# Time & Coordinate Conversions (UTC -> JD -> GMST -> ECI/ECEF/ENU)
# =====================================================================


def ensure_utc(ts: dt.datetime | None) -> dt.datetime:
    """Normalize a datetime to timezone-aware UTC (defaulting to current UTC)."""
    if ts is None:
        return dt.datetime.now(dt.timezone.utc)
    if ts.tzinfo is None:
        return ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc)


def _parse_utc_timestamp(value: dt.datetime | str | None) -> dt.datetime:
    """Parse an ISO-8601 UTC string or datetime into timezone-aware UTC."""
    if value is None or isinstance(value, dt.datetime):
        return ensure_utc(value)
    text = str(value).strip()
    if not text:
        raise ValueError("empty UTC timestamp string")
    norm = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = dt.datetime.fromisoformat(norm)
    except ValueError as exc:
        raise ValueError(f"invalid ISO-8601 UTC timestamp: {value!r}") from exc
    return ensure_utc(parsed)


def compute_tle_staleness(
    tle: TLEElement,
    ref_utc: dt.datetime | str | None = None,
    *,
    propagator: str = "sgp4",
) -> dict[str, Any]:
    """Classify TLE epoch age and provide SGP4 timing/Doppler drift guidance.

    Classification thresholds (symmetric in ``|ref_utc - tle.epoch_utc|``):
      - ``< 24 h``: ``fresh`` (nominal operational SGP4 accuracy)
      - ``24 h <= age <= 72 h``: ``aging`` (growing atmospheric B* drag uncertainty)
      - ``> 72 h``: ``stale`` (TLE refresh required; elevated pass/Doppler drift)

    Expected timing and Doppler drift guidance is grounded in FlipperGotchi's
    offline Marseille SGP4 validation report (0 h / 24 h / 72 h across NOAA-19,
    SO-50, ISS-class 420 km high-drag LEO, and 540 km 1997 MHz LEO-D2C).
    """
    ref = _parse_utc_timestamp(ref_utc)
    prop_key = str(propagator or "sgp4").strip().lower()
    if prop_key not in PROPAGATOR_LABELS:
        raise ValueError(
            f"unsupported propagator {propagator!r}; expected one of {sorted(PROPAGATOR_LABELS)}"
        )

    signed_age_h = (ref - tle.epoch_utc).total_seconds() / 3600.0
    age_h = abs(signed_age_h)
    age_d = age_h / 24.0

    if age_h < TLE_FRESH_MAX_HOURS:
        status = "fresh"
        severity = "ok"
    elif age_h <= TLE_AGING_MAX_HOURS:
        status = "aging"
        severity = "warn"
    else:
        status = "stale"
        severity = "err"

    perigee_km = tle.perigee_alt_km
    if perigee_km < 550.0:
        drag_regime = "high_drag_vleo"
    elif perigee_km < 750.0:
        drag_regime = "mid_leo"
    else:
        drag_regime = "high_leo"

    # Expected TCA timing drift (s) calibrated to verified SGP4 validation report.
    if prop_key.startswith("sgp4"):
        if drag_regime == "high_drag_vleo":
            # Grounded in 420-540 km SGP4 B* drag ablation (3.26-8.29 s full-drag at 72 h).
            tca_rms_s = 0.15 + 0.35 * age_d + 0.40 * (age_d * age_d)
        elif drag_regime == "mid_leo":
            tca_rms_s = 0.10 + 0.18 * age_d + 0.15 * (age_d * age_d)
        else:
            tca_rms_s = 0.08 + 0.10 * age_d + 0.08 * (age_d * age_d)
        tca_peak_s = tca_rms_s * 2.2
    else:
        # Baseline kepler_j2 suffers linear Kozai n0 / m_dot_j2 double-counting drift:
        # ~55 s/day polar (NOAA-19: 179.4 s @ 72 h), ~30 s/day mid-inc (SO-50: 93.2 s),
        # ~5.5-11 s/day at 51.6-53.2 deg (LEO-D2C/ISS: 16.5-33.2 s).
        cos_i = math.cos(math.radians(tle.inclination_deg))
        kozai_factor = max(0.12, abs(3.0 * cos_i * cos_i - 1.0))
        tca_rms_s = 1.5 + 58.0 * kozai_factor * age_d
        tca_peak_s = tca_rms_s * 1.25

    # Convert timing drift to RMS / peak Doppler drift across target bands:
    # empirical pass-averaged LEO slope ~0.075 Hz/(s*MHz) RMS, ~0.21 Hz/(s*MHz) peak.
    def _doppler_err(f_mhz: float) -> dict[str, float]:
        return {
            "rms_hz": round(tca_rms_s * 0.075 * f_mhz, 1),
            "peak_hz": round(tca_peak_s * 0.21 * f_mhz, 1),
        }

    nom_f = float(tle.nominal_freq_mhz)
    doppler_guidance = {
        "nominal_freq_mhz": round(nom_f, 3),
        "nominal_band": _doppler_err(nom_f),
        "vhf_137mhz": _doppler_err(137.0),
        "uhf_437mhz": _doppler_err(437.0),
        "d2c_1997mhz": _doppler_err(1997.0),
    }

    nom_rms = doppler_guidance["nominal_band"]["rms_hz"]
    nom_peak = doppler_guidance["nominal_band"]["peak_hz"]
    d2c_rms = doppler_guidance["d2c_1997mhz"]["rms_hz"]
    prop_tag = "SGP4" if prop_key.startswith("sgp4") else prop_key
    if status == "fresh":
        guidance = (
            f"FRESH TLE ({age_h:.1f} h < 24 h, {prop_tag}, {drag_regime}): "
            f"expected TCA drift ~{tca_rms_s:.2f} s RMS (~{nom_rms:.0f} Hz RMS / {nom_peak:.0f} Hz peak "
            f"at {nom_f:.1f} MHz; ~{d2c_rms:.0f} Hz RMS at 1997 MHz). Suitable for pass tracking and attribution."
        )
    elif status == "aging":
        guidance = (
            f"AGING TLE ({age_h:.1f} h in 24-72 h, {prop_tag}, {drag_regime}): "
            f"B* atmospheric drag uncertainty grows quadratically; expected TCA drift ~{tca_rms_s:.1f} s RMS "
            f"(~{nom_rms:.0f} Hz RMS / {nom_peak:.0f} Hz peak at {nom_f:.1f} MHz; ~{d2c_rms:.0f} Hz RMS at 1997 MHz). "
            "Refresh TLE before narrowband UHF or 1997 MHz D2C tracking."
        )
    else:
        guidance = (
            f"STALE TLE ({age_h:.1f} h > 72 h, {prop_tag}, {drag_regime}): "
            f"drag/maneuver extrapolation unreliable; expected TCA drift >={tca_rms_s:.1f} s RMS "
            f"(>={nom_rms:.0f} Hz RMS / {nom_peak:.0f} Hz peak at {nom_f:.1f} MHz; >={d2c_rms:.0f} Hz RMS at 1997 MHz). "
            "Load fresh NORAD TLEs (< 24 h) before operational pass tracking or signal attribution."
        )

    return {
        "schema": "fg-tle-staleness-v1",
        "satellite": tle.name,
        "norad_id": tle.norad_id,
        "epoch_utc": tle.epoch_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "ref_utc": ref.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "propagator": prop_key,
        "signed_age_hours": round(signed_age_h, 3),
        "age_hours": round(age_h, 3),
        "age_days": round(age_d, 3),
        "status": status,
        "classification": status,
        "severity": severity,
        "is_stale": status == "stale",
        "recommended_refresh": status != "fresh",
        "drag_regime": drag_regime,
        "perigee_alt_km": round(perigee_km, 1),
        "bstar": tle.bstar,
        "expected_tca_drift_s": {
            "rms": round(tca_rms_s, 2),
            "peak": round(tca_peak_s, 2),
        },
        "expected_doppler_drift_hz": doppler_guidance,
        "thresholds_hours": {
            "fresh_lt": TLE_FRESH_MAX_HOURS,
            "aging_le": TLE_AGING_MAX_HOURS,
            "stale_gt": TLE_AGING_MAX_HOURS,
        },
        "guidance": guidance,
    }


def summarize_tle_staleness(
    satellites: Sequence[TLEElement],
    ref_utc: dt.datetime | str | None = None,
    *,
    propagator: str = "sgp4",
) -> dict[str, Any]:
    """Summarize TLE staleness across a catalog of satellites."""
    items = [compute_tle_staleness(sat, ref_utc, propagator=propagator) for sat in satellites]
    counts = {"fresh": 0, "aging": 0, "stale": 0}
    for it in items:
        counts[it["status"]] += 1

    if counts["stale"] > 0:
        overall_status = "stale"
        overall_severity = "err"
    elif counts["aging"] > 0:
        overall_status = "aging"
        overall_severity = "warn"
    else:
        overall_status = "fresh"
        overall_severity = "ok"

    ages = [it["age_hours"] for it in items]
    worst = max(items, key=lambda x: x["age_hours"]) if items else None
    return {
        "status": overall_status,
        "classification": overall_status,
        "severity": overall_severity,
        "is_stale": overall_status == "stale",
        "counts": counts,
        "satellite_count": len(items),
        "min_age_hours": round(min(ages), 2) if ages else 0.0,
        "max_age_hours": round(max(ages), 2) if ages else 0.0,
        "thresholds_hours": {
            "fresh_lt": TLE_FRESH_MAX_HOURS,
            "aging_le": TLE_AGING_MAX_HOURS,
            "stale_gt": TLE_AGING_MAX_HOURS,
        },
        "guidance": worst["guidance"] if worst is not None else "No TLEs loaded.",
        "per_satellite": items,
    }


def _interpolate_pass_at_time(
    pass_obj: dict[str, Any],
    obs_t: dt.datetime,
) -> dict[str, Any] | None:
    """Interpolate topocentric elevation, azimuth, Doppler, and Doppler rate from a pass track."""
    aos_s = pass_obj.get("aos_utc")
    los_s = pass_obj.get("los_utc")
    track = pass_obj.get("track")
    if not aos_s or not los_s or not isinstance(track, list) or len(track) < 2:
        return None

    aos_t = _parse_utc_timestamp(aos_s)
    los_t = _parse_utc_timestamp(los_s)
    if obs_t < aos_t or obs_t > los_t:
        return None

    t_off = (obs_t - aos_t).total_seconds()
    pts_t: list[float] = []
    for pt in track:
        if "t_offset_s" in pt and pt["t_offset_s"] is not None:
            pts_t.append(float(pt["t_offset_s"]))
        elif pt.get("t_utc"):
            pts_t.append((_parse_utc_timestamp(pt["t_utc"]) - aos_t).total_seconds())
        else:
            return None

    if t_off < pts_t[0] - 0.5 or t_off > pts_t[-1] + 0.5:
        return None

    # Locate bracketing interval [i, i + 1].
    idx = 0
    for k in range(len(pts_t) - 1):
        if pts_t[k] <= t_off <= pts_t[k + 1]:
            idx = k
            break
    else:
        idx = len(pts_t) - 2

    p0 = track[idx]
    p1 = track[idx + 1]
    dt_seg = max(1e-6, pts_t[idx + 1] - pts_t[idx])
    frac = max(0.0, min(1.0, (t_off - pts_t[idx]) / dt_seg))

    def _lerp(key: str) -> float:
        return float(p0[key]) + (float(p1[key]) - float(p0[key])) * frac

    # Azimuth wrap-aware linear interpolation.
    az0 = float(p0["az_deg"])
    az1 = float(p1["az_deg"])
    d_az = ((az1 - az0 + 180.0) % 360.0) - 180.0
    az_deg = (az0 + d_az * frac) % 360.0

    # Local Doppler rate (Hz/s) using central difference across neighbors when interior.
    if 0 < idx < len(track) - 2:
        dt_cen = max(1e-6, pts_t[idx + 2] - pts_t[idx - 1])
        # Use bracketing segment derivative blended smoothly with wider stencil for stability.
        rate_seg = (float(p1["doppler_hz"]) - float(p0["doppler_hz"])) / dt_seg
        rate_wide = (float(track[idx + 2]["doppler_hz"]) - float(track[idx - 1]["doppler_hz"])) / dt_cen
        doppler_rate_hz_s = 0.7 * rate_seg + 0.3 * rate_wide
    else:
        doppler_rate_hz_s = (float(p1["doppler_hz"]) - float(p0["doppler_hz"])) / dt_seg

    return {
        "t_offset_s": round(t_off, 2),
        "el_deg": round(_lerp("el_deg"), 3),
        "az_deg": round(az_deg, 3),
        "range_km": round(_lerp("range_km"), 3),
        "range_rate_m_s": round(_lerp("range_rate_m_s"), 3),
        "doppler_hz": round(_lerp("doppler_hz"), 3),
        "doppler_rate_hz_s": round(doppler_rate_hz_s, 4),
    }


def _estimate_observed_doppler_rate(
    observations: Sequence[dict[str, Any]],
) -> tuple[float, float, dt.datetime, float]:
    """Fit linear Doppler rate (Hz/s) from >=2 timestamped CFO observations.

    Returns ``(slope_hz_s, cfo_at_mid_hz, t_mid_utc, span_s)``.
    """
    pts: list[tuple[dt.datetime, float]] = []
    for item in observations:
        if not isinstance(item, dict):
            raise ValueError("each observation entry must be an object with obs_time_utc and observed_cfo_hz")
        t_raw = item.get("obs_time_utc") or item.get("t_utc") or item.get("time_utc")
        cfo_raw = item.get("observed_cfo_hz")
        if cfo_raw is None:
            cfo_raw = item.get("cfo_hz")
        if t_raw is None or cfo_raw is None:
            raise ValueError("each observation requires obs_time_utc and observed_cfo_hz")
        cfo_v = float(cfo_raw)
        if not math.isfinite(cfo_v):
            raise ValueError("non-finite observed_cfo_hz in observations")
        pts.append((_parse_utc_timestamp(t_raw), cfo_v))

    if len(pts) < 2:
        raise ValueError("observations must contain at least 2 points to estimate Doppler rate")
    pts.sort(key=lambda x: x[0])
    t0 = pts[0][0]
    xs = [(t - t0).total_seconds() for t, _ in pts]
    ys = [c for _, c in pts]
    span_s = xs[-1] - xs[0]
    if span_s < 1.0:
        raise ValueError(f"observation span {span_s:.3f} s too short (< 1.0 s) to estimate Doppler rate")

    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)
    sxx = sum((x - x_mean) ** 2 for x in xs)
    sxy = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys))
    slope = sxy / max(sxx, 1e-12)
    t_mid = t0 + dt.timedelta(seconds=x_mean)
    return slope, y_mean, t_mid, span_s


def attribute_signal_to_pass(
    observed_freq_mhz: float,
    observed_cfo_hz: float | None,
    obs_time_utc: dt.datetime | str | None,
    passes: Sequence[dict[str, Any]],
    rx_xtal_uncertainty_hz: float | None = None,
    *,
    rx_calibration_model: ReceiverCalibrationModel | dict[str, Any] | str | None = None,
    observed_doppler_rate_hz_s: float | None = None,
    observations: Sequence[dict[str, Any]] | None = None,
    band_tolerance_mhz: float = DEFAULT_BAND_TOLERANCE_MHZ,
    min_elevation_deg: float = 0.0,
    max_doppler_rate_rel_err: float = 0.50,
    require_doppler_rate: bool = False,
    reject_stale_tle: bool = True,
) -> dict[str, Any]:
    """Fail-closed satellite pass signal attribution guard.

    Verifies EVERY condition before confirming attribution of an observed RF
    carrier to a satellite pass:
      1. Pass visibility: ``obs_time_utc`` inside ``[AOS, LOS]`` and interpolated
         elevation strictly ``> max(0.0, min_elevation_deg)``.
      2. Carrier band match: ``|observed_freq_mhz - pass.freq_mhz| <= band_tolerance_mhz``.
      3. TLE freshness: ``reject_stale_tle=True`` by default so stale TLEs (> 72 h)
         cannot produce confirmed attribution.
      4. Receiver calibration uncertainty: when ``rx_xtal_uncertainty_hz`` is
         omitted, derives carrier-dependent ``B_0(f_MHz)`` from
         ``rx_calibration_model`` (defaulting to ``DEFAULT_RX_CALIBRATION_MODEL``)
         instead of a hardcoded 2500 Hz constant.
      5. Exact predicted pass Doppler profile ``D_s(t)``:
         - For multi-epoch ``observations``, evaluates ``D_s(t_i)`` at every
           timestamp, fits bounded receiver offset ``b_0 in [-B_0, B_0]``, and
           verifies both profile consistency and superiority over a constant-
           frequency terrestrial null without assuming ``dD_s/dt`` is always
           negative.
         - When explicit ``observed_doppler_rate_hz_s`` is supplied, compares
           against the pass's exact predicted ``dD_s/dt`` (sign and magnitude),
           always rejecting zero-rate terrestrial signals when ``|dD_s/dt|`` is
           non-trivial.
         - Single-epoch CFO without measured Doppler rate or multi-epoch
           observations is strictly downgraded to ``"candidate_only"`` (never
           ``"confirmed"``).
      6. Uniqueness: simultaneous ambiguous matches across distinct satellites
         fail closed.
    """
    obs_freq = float(observed_freq_mhz)
    if not math.isfinite(obs_freq) or obs_freq <= 0.0:
        raise ValueError(f"observed_freq_mhz must be positive and finite, got {observed_freq_mhz!r}")

    cal_model = resolve_rx_calibration_model(rx_calibration_model)
    if rx_xtal_uncertainty_hz is None:
        rx_unc = cal_model.offset_bound_hz(obs_freq)
        rx_unc_source = f"calibration_model:{cal_model.name}"
    else:
        rx_unc = float(rx_xtal_uncertainty_hz)
        if not math.isfinite(rx_unc) or rx_unc < 0.0:
            raise ValueError(
                f"rx_xtal_uncertainty_hz must be non-negative and finite, got {rx_xtal_uncertainty_hz!r}"
            )
        rx_unc_source = "explicit_rx_xtal_uncertainty_hz"

    band_tol = float(band_tolerance_mhz)
    if not math.isfinite(band_tol) or band_tol <= 0.0:
        raise ValueError(f"band_tolerance_mhz must be positive, got {band_tolerance_mhz!r}")
    min_el = max(0.0, float(min_elevation_deg))

    eff_rate: float | None = None
    rate_source = "none"
    obs_span_s: float | None = None
    eff_cfo: float | None = float(observed_cfo_hz) if observed_cfo_hz is not None else None
    if eff_cfo is not None and not math.isfinite(eff_cfo):
        raise ValueError(f"observed_cfo_hz must be finite, got {observed_cfo_hz!r}")

    if observed_doppler_rate_hz_s is not None:
        eff_rate = float(observed_doppler_rate_hz_s)
        if not math.isfinite(eff_rate):
            raise ValueError(
                f"observed_doppler_rate_hz_s must be finite, got {observed_doppler_rate_hz_s!r}"
            )
        rate_source = "explicit"

    obs_t: dt.datetime | None = None
    parsed_obs_pts: list[tuple[dt.datetime, float]] = []
    if observations is not None and len(observations) > 0:
        slope, mid_cfo, t_mid, span_s = _estimate_observed_doppler_rate(observations)
        obs_span_s = round(span_s, 2)
        for item in observations:
            t_raw = item.get("obs_time_utc") or item.get("t_utc") or item.get("time_utc")
            cfo_raw = item.get("observed_cfo_hz")
            if cfo_raw is None:
                cfo_raw = item.get("cfo_hz")
            parsed_obs_pts.append((_parse_utc_timestamp(t_raw), float(cfo_raw)))
        parsed_obs_pts.sort(key=lambda x: x[0])
        if eff_rate is None:
            eff_rate = slope
            rate_source = "multi_epoch_observations"
        if eff_cfo is None:
            eff_cfo = mid_cfo
        if obs_time_utc is None:
            obs_t = t_mid

    if obs_t is None:
        obs_t = _parse_utc_timestamp(obs_time_utc)

    base_input = {
        "observed_freq_mhz": round(obs_freq, 6),
        "observed_cfo_hz": round(eff_cfo, 3) if eff_cfo is not None else None,
        "obs_time_utc": obs_t.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rx_xtal_uncertainty_hz": round(rx_unc, 2),
        "rx_uncertainty_source": rx_unc_source,
        "rx_calibration_model": cal_model.to_dict(obs_freq),
        "observed_doppler_rate_hz_s": round(eff_rate, 4) if eff_rate is not None else None,
        "doppler_rate_source": rate_source,
        "observation_span_s": obs_span_s,
        "observation_count": len(parsed_obs_pts) if parsed_obs_pts else (1 if eff_cfo is not None else 0),
        "band_tolerance_mhz": round(band_tol, 4),
        "min_elevation_deg": round(min_el, 2),
        "require_doppler_rate": bool(require_doppler_rate),
        "reject_stale_tle": bool(reject_stale_tle),
    }

    if eff_cfo is None:
        return {
            "schema": "fg-sky-signal-attribution-v1",
            "attributed": False,
            "confirmed": False,
            "attribution_status": "rejected",
            "fail_closed": True,
            "verdict": "rejected_missing_cfo",
            "confidence": "none",
            "doppler_rate_verified": False,
            "input": base_input,
            "matched_pass": None,
            "candidate_pass": None,
            "candidate_count": len(passes),
            "evaluated": [],
            "rejection_reasons": ["missing_observed_cfo"],
            "explanation": "Fail-closed rejection: observed_cfo_hz is missing.",
        }

    if not passes:
        return {
            "schema": "fg-sky-signal-attribution-v1",
            "attributed": False,
            "confirmed": False,
            "attribution_status": "rejected",
            "fail_closed": True,
            "verdict": "rejected_no_passes",
            "confidence": "none",
            "doppler_rate_verified": False,
            "input": base_input,
            "matched_pass": None,
            "candidate_pass": None,
            "candidate_count": 0,
            "evaluated": [],
            "rejection_reasons": ["no_predicted_passes"],
            "explanation": "Fail-closed rejection: no predicted satellite passes available for comparison.",
        }

    evaluated: list[dict[str, Any]] = []
    passing_candidates: list[dict[str, Any]] = []
    terrestrial_rate_rejected = False
    terrestrial_ambiguous_rejected = False

    for p in passes:
        pass_id = str(p.get("pass_id") or f"{p.get('norad_id', 'sat')}-{p.get('aos_utc', '')}")
        sat_name = str(p.get("satellite") or "unknown")
        norad_id = p.get("norad_id")
        pass_freq_mhz = float(p.get("freq_mhz") or p.get("nominal_freq_mhz") or 0.0)
        tle_stale_info = p.get("tle_staleness") if isinstance(p.get("tle_staleness"), dict) else None
        tle_status = str(
            p.get("tle_staleness_status")
            or (tle_stale_info.get("status") if tle_stale_info else "unknown")
        )

        reasons: list[str] = []
        checks = {
            "in_pass_window": False,
            "elevation_positive": False,
            "carrier_band_match": False,
            "tle_freshness_ok": True,
            "doppler_offset_consistent": False,
            "doppler_rate_consistent": False,
        }

        # 1. Carrier band check (always evaluate for diagnostics).
        freq_diff_mhz = abs(obs_freq - pass_freq_mhz) if pass_freq_mhz > 0.0 else float("inf")
        if pass_freq_mhz > 0.0 and freq_diff_mhz <= band_tol:
            checks["carrier_band_match"] = True
        else:
            reasons.append(
                f"carrier_band_mismatch (obs={obs_freq:.3f} MHz vs pass={pass_freq_mhz:.3f} MHz, "
                f"|df|={freq_diff_mhz:.3f} > {band_tol:.3f} MHz)"
            )

        # 2. Visibility & elevation > 0 check.
        interp = _interpolate_pass_at_time(p, obs_t)
        if interp is None:
            reasons.append("outside_pass_window_or_below_horizon")
            evaluated.append({
                "pass_id": pass_id,
                "satellite": sat_name,
                "norad_id": norad_id,
                "pass_freq_mhz": round(pass_freq_mhz, 6),
                "tle_staleness_status": tle_status,
                "checks": checks,
                "passed": False,
                "reasons": reasons,
            })
            continue

        checks["in_pass_window"] = True
        el_deg = float(interp["el_deg"])
        if el_deg > min_el:
            checks["elevation_positive"] = True
        else:
            reasons.append(f"elevation_not_positive (el={el_deg:.2f} deg <= {min_el:.2f} deg)")

        # 3. Stale-TLE guard (default enabled for confirmed attribution).
        if reject_stale_tle and tle_status == "stale":
            checks["tle_freshness_ok"] = False
            reasons.append("stale_tle_rejected")

        # 4. Exact Doppler profile D_s(t) & offset consistency check.
        pred_doppler_hz = float(interp["doppler_hz"])
        pred_rate_hz_s = float(interp["doppler_rate_hz_s"])
        doppler_span_hz = abs(float(p.get("doppler_span_hz") or 0.0))
        ephem_margin_hz = max(25.0, min(500.0, 0.02 * doppler_span_hz))
        offset_err_hz = eff_cfo - pred_doppler_hz
        offset_tol_hz = rx_unc + ephem_margin_hz

        profile_rms_hz: float | None = None
        terrestrial_null_rms_hz: float | None = None
        fitted_b0_hz: float | None = None
        profile_matched = False

        if len(parsed_obs_pts) >= 2:
            # Evaluate exact predicted pass Doppler profile D_s(t_i) across all epochs.
            pred_series: list[float] = []
            obs_series_vals: list[float] = []
            all_visible = True
            for pt_t, pt_cfo in parsed_obs_pts:
                pt_interp = _interpolate_pass_at_time(p, pt_t)
                if pt_interp is None or float(pt_interp["el_deg"]) <= min_el:
                    all_visible = False
                    break
                pred_series.append(float(pt_interp["doppler_hz"]))
                obs_series_vals.append(pt_cfo)

            if all_visible and len(pred_series) >= 2:
                raw_diffs = [o - d for o, d in zip(obs_series_vals, pred_series)]
                mean_diff = sum(raw_diffs) / len(raw_diffs)
                # Bounded receiver offset b_0 in [-offset_tol_hz, +offset_tol_hz].
                b0_clamped = max(-offset_tol_hz, min(offset_tol_hz, mean_diff))
                fitted_b0_hz = b0_clamped
                res_sat = [o - d - b0_clamped for o, d in zip(obs_series_vals, pred_series)]
                profile_rms_hz = _rms(res_sat)

                obs_mean = sum(obs_series_vals) / len(obs_series_vals)
                res_terr = [o - obs_mean for o in obs_series_vals]
                terrestrial_null_rms_hz = _rms(res_terr)
                pred_mean = sum(pred_series) / len(pred_series)
                pred_variation_rms = _rms([d - pred_mean for d in pred_series])
                profile_tol_hz = max(
                    ephem_margin_hz,
                    0.35 * max(pred_variation_rms, 1.0),
                )
                if abs(mean_diff) <= offset_tol_hz:
                    checks["doppler_offset_consistent"] = True
                else:
                    reasons.append(
                        f"doppler_offset_mismatch (mean_b0={mean_diff:+.1f} Hz, "
                        f"|err|={abs(mean_diff):.1f} > tol={offset_tol_hz:.1f} Hz)"
                    )
                if (
                    pred_variation_rms >= 5.0
                    and profile_rms_hz <= profile_tol_hz
                    and profile_rms_hz < terrestrial_null_rms_hz * 0.65
                ):
                    profile_matched = True
            else:
                checks["in_pass_window"] = False
                reasons.append("multi_epoch_points_outside_pass_window")
        else:
            if abs(offset_err_hz) <= offset_tol_hz:
                checks["doppler_offset_consistent"] = True
            else:
                reasons.append(
                    f"doppler_offset_mismatch (obs={eff_cfo:+.1f} Hz vs pred={pred_doppler_hz:+.1f} Hz, "
                    f"|err|={abs(offset_err_hz):.1f} > tol={offset_tol_hz:.1f} Hz)"
                )

        # 5. Exact D_s(t) rate / profile consistency & stationary terrestrial rejection
        #    (uses predicted dD_s/dt sign & magnitude instead of assuming rate < 0).
        rate_verified = False
        rate_err_hz_s: float | None = None
        abs_pred_rate = abs(pred_rate_hz_s)
        min_expected_rate = max(0.5, 0.20 * abs_pred_rate)
        rate_tol_hz_s = max(2.5, max_doppler_rate_rel_err * abs_pred_rate)

        if eff_rate is not None:
            rate_err_hz_s = eff_rate - pred_rate_hz_s
            if profile_matched:
                checks["doppler_rate_consistent"] = True
                rate_verified = True
            elif abs_pred_rate >= 0.5 and (
                abs(eff_rate) < min_expected_rate or (eff_rate * pred_rate_hz_s) <= 0.0
            ):
                terrestrial_rate_rejected = True
                reasons.append(
                    f"terrestrial_zero_or_non_matching_doppler_rate (obs_rate={eff_rate:+.2f} Hz/s, "
                    f"expected pass D_s(t) slope {pred_rate_hz_s:+.2f} Hz/s)"
                )
            elif abs(rate_err_hz_s) > rate_tol_hz_s:
                reasons.append(
                    f"doppler_rate_mismatch (obs_rate={eff_rate:+.2f} Hz/s vs pred={pred_rate_hz_s:+.2f} Hz/s, "
                    f"|err|={abs(rate_err_hz_s):.2f} > tol={rate_tol_hz_s:.2f} Hz/s)"
                )
            else:
                checks["doppler_rate_consistent"] = True
                rate_verified = True
        else:
            if require_doppler_rate:
                reasons.append("missing_doppler_rate_required")
            elif (
                abs(eff_cfo) <= rx_unc
                or abs(pred_doppler_hz) <= rx_unc
                or (eff_cfo * pred_doppler_hz) <= 0.0
            ):
                terrestrial_ambiguous_rejected = True
                reasons.append(
                    "terrestrial_ambiguous_requires_doppler_rate "
                    f"(|obs_cfo|={abs(eff_cfo):.1f} Hz or |pred_doppler|={abs(pred_doppler_hz):.1f} Hz "
                    f"not separable from zero-Doppler terrestrial signal under rx_xtal_uncertainty={rx_unc:.1f} Hz)"
                )
            else:
                checks["doppler_rate_consistent"] = True

        passed_all = all(checks.values())
        score = (
            abs(offset_err_hz) / max(offset_tol_hz, 1.0)
            + (freq_diff_mhz / max(band_tol, 1e-6)) * 0.5
            + (
                (profile_rms_hz / max(ephem_margin_hz, 10.0))
                if profile_rms_hz is not None
                else ((abs(rate_err_hz_s) / max(rate_tol_hz_s, 1.0)) if rate_err_hz_s is not None else 0.5)
            )
        )
        cand_rec = {
            "pass_id": pass_id,
            "satellite": sat_name,
            "norad_id": norad_id,
            "band_label": p.get("band_label", ""),
            "pass_freq_mhz": round(pass_freq_mhz, 6),
            "freq_diff_mhz": round(freq_diff_mhz, 6),
            "el_deg": interp["el_deg"],
            "az_deg": interp["az_deg"],
            "range_km": interp["range_km"],
            "range_rate_m_s": interp["range_rate_m_s"],
            "predicted_doppler_hz": round(pred_doppler_hz, 2),
            "predicted_doppler_rate_hz_s": round(pred_rate_hz_s, 4),
            "doppler_offset_error_hz": round(offset_err_hz, 2),
            "doppler_offset_tolerance_hz": round(offset_tol_hz, 2),
            "doppler_rate_error_hz_s": round(rate_err_hz_s, 4) if rate_err_hz_s is not None else None,
            "doppler_profile_rms_hz": round(profile_rms_hz, 3) if profile_rms_hz is not None else None,
            "terrestrial_null_rms_hz": (
                round(terrestrial_null_rms_hz, 3) if terrestrial_null_rms_hz is not None else None
            ),
            "fitted_rx_offset_b0_hz": round(fitted_b0_hz, 2) if fitted_b0_hz is not None else None,
            "doppler_rate_verified": rate_verified,
            "tle_staleness_status": tle_status,
            "tle_age_hours": p.get("tle_age_hours"),
            "checks": checks,
            "score": round(score, 4),
            "passed": passed_all,
            "reasons": reasons,
        }
        evaluated.append(cand_rec)
        if passed_all:
            passing_candidates.append(cand_rec)

    if not passing_candidates:
        if terrestrial_rate_rejected:
            verdict = "rejected_terrestrial_zero_doppler_rate"
            explanation = (
                "Fail-closed rejection: observed Doppler rate/profile is zero or inconsistent with "
                "the predicted pass Doppler profile D_s(t) (consistent with a stationary terrestrial emitter)."
            )
            top_reasons = ["terrestrial_zero_or_non_matching_doppler_rate"]
        elif terrestrial_ambiguous_rejected:
            verdict = "rejected_terrestrial_ambiguous"
            explanation = (
                "Fail-closed rejection: single-epoch CFO cannot be separated from a zero-Doppler "
                "terrestrial signal under the receiver calibration uncertainty bound; provide multi-epoch "
                "observations or measured Doppler rate."
            )
            top_reasons = ["terrestrial_ambiguous_requires_doppler_rate"]
        else:
            verdict = "rejected_no_matching_pass"
            unique_reasons: list[str] = []
            for ev in evaluated:
                for r in ev["reasons"]:
                    tag = r.split(" ", 1)[0]
                    if tag not in unique_reasons:
                        unique_reasons.append(tag)
            top_reasons = unique_reasons or ["no_matching_pass"]
            explanation = (
                "Fail-closed rejection: no predicted pass satisfied elevation > 0, TLE freshness, "
                "carrier band match, and exact D_s(t) Doppler consistency."
            )
        return {
            "schema": "fg-sky-signal-attribution-v1",
            "attributed": False,
            "confirmed": False,
            "attribution_status": "rejected",
            "fail_closed": True,
            "verdict": verdict,
            "confidence": "none",
            "doppler_rate_verified": False,
            "input": base_input,
            "matched_pass": None,
            "candidate_pass": None,
            "candidate_count": len(passes),
            "evaluated": evaluated,
            "rejection_reasons": top_reasons,
            "explanation": explanation,
        }

    passing_candidates.sort(key=lambda item: item["score"])
    best = passing_candidates[0]
    distinct_sats = [c for c in passing_candidates[1:] if c["norad_id"] != best["norad_id"]]
    if distinct_sats and (distinct_sats[0]["score"] - best["score"]) < 0.15:
        return {
            "schema": "fg-sky-signal-attribution-v1",
            "attributed": False,
            "confirmed": False,
            "attribution_status": "rejected",
            "fail_closed": True,
            "verdict": "rejected_ambiguous_multiple_passes",
            "confidence": "none",
            "doppler_rate_verified": bool(best["doppler_rate_verified"]),
            "input": base_input,
            "matched_pass": None,
            "candidate_pass": None,
            "candidate_count": len(passes),
            "evaluated": evaluated,
            "rejection_reasons": ["ambiguous_multiple_passes"],
            "explanation": (
                f"Fail-closed rejection: multiple simultaneous passes ({best['satellite']} and "
                f"{distinct_sats[0]['satellite']}) match within tolerance."
            ),
        }

    warnings: list[str] = []
    if best["tle_staleness_status"] == "stale":
        warnings.append("matched pass uses a STALE TLE (> 72 h); refresh TLE for operational verification")
    elif best["tle_staleness_status"] == "aging":
        warnings.append("matched pass uses an AGING TLE (24-72 h); drag drift may affect Doppler residual")

    # Single-epoch CFO without verified Doppler profile/rate is strictly downgraded to candidate_only!
    if not best["doppler_rate_verified"]:
        warnings.append(
            "single-epoch CFO offset match without multi-epoch D_s(t) profile verification is strictly "
            "candidate_only (never confirmed); collect multi-epoch bursts to rule out terrestrial emitters"
        )
        return {
            "schema": "fg-sky-signal-attribution-v1",
            "attributed": False,
            "confirmed": False,
            "attribution_status": "candidate_only",
            "fail_closed": True,
            "verdict": "candidate_only",
            "confidence": "candidate_only",
            "doppler_rate_verified": False,
            "warnings": warnings,
            "input": base_input,
            "matched_pass": None,
            "candidate_pass": best,
            "candidate_count": len(passes),
            "evaluated": evaluated,
            "rejection_reasons": ["single_epoch_cfo_candidate_only"],
            "explanation": (
                f"Candidate-only (unconfirmed) match to {best['satellite']} (NORAD {best['norad_id']}) "
                f"at El={best['el_deg']:.1f} deg, pred Doppler={best['predicted_doppler_hz']:+.1f} Hz "
                f"(err={best['doppler_offset_error_hz']:+.1f} Hz): single-epoch CFO cannot confirm "
                "satellite attribution without multi-epoch Doppler profile verification."
            ),
        }

    confidence = "degraded_stale_tle" if best["tle_staleness_status"] == "stale" else "high_rate_verified"
    is_confirmed = best["tle_staleness_status"] != "stale"
    return {
        "schema": "fg-sky-signal-attribution-v1",
        "attributed": True,
        "confirmed": is_confirmed,
        "attribution_status": "confirmed" if is_confirmed else "candidate_only",
        "fail_closed": True,
        "verdict": "attributed_to_pass",
        "confidence": confidence,
        "doppler_rate_verified": True,
        "warnings": warnings,
        "input": base_input,
        "matched_pass": best,
        "candidate_pass": best,
        "candidate_count": len(passes),
        "evaluated": evaluated,
        "rejection_reasons": [],
        "explanation": (
            f"Attributed to {best['satellite']} (NORAD {best['norad_id']}) at El={best['el_deg']:.1f} deg, "
            f"pred Doppler={best['predicted_doppler_hz']:+.1f} Hz (err={best['doppler_offset_error_hz']:+.1f} Hz), "
            f"pred rate={best['predicted_doppler_rate_hz_s']:+.2f} Hz/s (D_s(t) rate/profile verified)."
        ),
    }


def datetime_to_julian_date(ts_utc: dt.datetime) -> float:
    """Convert UTC datetime to Julian Date (valid for Gregorian calendar)."""
    t = ensure_utc(ts_utc)
    year = t.year
    month = t.month
    day = t.day
    if month <= 2:
        year -= 1
        month += 12
    a = year // 100
    b = 2 - a + (a // 4)
    day_frac = (
        t.hour
        + t.minute / 60.0
        + (t.second + t.microsecond / 1_000_000.0) / 3600.0
    ) / 24.0
    jd = (
        math.floor(365.25 * (year + 4716))
        + math.floor(30.6001 * (month + 1))
        + day
        + day_frac
        + b
        - 1524.5
    )
    return float(jd)


def gmst_rad(ts_utc: dt.datetime) -> float:
    """Compute Greenwich Mean Sidereal Time (GMST) in radians [0, 2*pi)."""
    jd = datetime_to_julian_date(ts_utc)
    d = jd - 2451545.0
    t_cent = d / 36525.0
    theta_deg = (
        280.46061837
        + 360.98564736629 * d
        + 0.000387933 * (t_cent * t_cent)
        - (t_cent * t_cent * t_cent) / 38_710_000.0
    ) % 360.0
    return math.radians(theta_deg)


def solve_kepler(mean_anomaly_rad: float, eccentricity: float) -> float:
    """Solve Kepler's equation ``E - e*sin(E) = M`` via Newton-Raphson."""
    m = mean_anomaly_rad % (2.0 * math.pi)
    if eccentricity < 1e-12:
        return m
    e_anom = m if eccentricity < 0.8 else math.pi
    for _ in range(32):
        f_val = e_anom - eccentricity * math.sin(e_anom) - m
        f_der = 1.0 - eccentricity * math.cos(e_anom)
        delta = f_val / f_der
        e_anom -= delta
        if abs(delta) < 1e-12:
            break
    return e_anom


def propagate_eci(
    tle: TLEElement,
    ts_utc: dt.datetime,
    *,
    include_j2: bool = True,
    include_mdot_j2: bool = True,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Propagate ``tle`` to ``ts_utc`` in ECI frame, returning ``(r_km, v_km_s)``."""
    t = ensure_utc(ts_utc)
    dt_s = (t - tle.epoch_utc).total_seconds()

    a = tle.semi_major_axis_km
    e = tle.eccentricity
    inc = math.radians(tle.inclination_deg)
    n0 = tle.mean_motion_rad_s
    p = a * (1.0 - e * e)

    if include_j2:
        j2_fac = 1.5 * J2_EARTH * ((R_EARTH_EQ_KM / p) ** 2) * n0
        cos_i = math.cos(inc)
        raan_dot = -j2_fac * cos_i
        argp_dot = 0.5 * j2_fac * (5.0 * cos_i * cos_i - 1.0)
        m_dot_j2 = (
            0.5 * j2_fac * math.sqrt(max(1e-12, 1.0 - e * e)) * (3.0 * cos_i * cos_i - 1.0)
            if include_mdot_j2
            else 0.0
        )
    else:
        raan_dot = 0.0
        argp_dot = 0.0
        m_dot_j2 = 0.0

    # Apply mild drag term bounded to +/-30 days around TLE epoch so offline demo
    # TLEs never suffer runaway secular drift when evaluated at later dates.
    dt_drag_s = max(-30.0 * SECONDS_PER_DAY, min(30.0 * SECONDS_PER_DAY, dt_s))
    ndot_rad_s2 = (2.0 * math.pi * (2.0 * tle.ndot_over_2)) / (SECONDS_PER_DAY * SECONDS_PER_DAY)

    raan = math.radians(tle.raan_deg) + raan_dot * dt_s
    argp = math.radians(tle.arg_perigee_deg) + argp_dot * dt_s
    mean_anom = (
        math.radians(tle.mean_anomaly_deg)
        + (n0 + m_dot_j2) * dt_s
        + 0.5 * ndot_rad_s2 * (dt_drag_s * dt_drag_s)
    ) % (2.0 * math.pi)

    ecc_anom = solve_kepler(mean_anom, e)
    cos_e = math.cos(ecc_anom)
    sin_e = math.sin(ecc_anom)
    sqrt_1me2 = math.sqrt(max(1e-12, 1.0 - e * e))

    # Perifocal (PQW) position [km] and velocity [km/s].
    r_norm = a * (1.0 - e * cos_e)
    x_p = a * (cos_e - e)
    y_p = a * sqrt_1me2 * sin_e
    v_scale = math.sqrt(MU_EARTH_KM3_S2 * a) / r_norm
    vx_p = -v_scale * sin_e
    vy_p = v_scale * sqrt_1me2 * cos_e

    # PQW -> ECI basis vectors P and Q.
    cos_o = math.cos(raan)
    sin_o = math.sin(raan)
    cos_w = math.cos(argp)
    sin_w = math.sin(argp)
    cos_i = math.cos(inc)
    sin_i = math.sin(inc)

    px = cos_o * cos_w - sin_o * sin_w * cos_i
    py = sin_o * cos_w + cos_o * sin_w * cos_i
    pz = sin_w * sin_i

    qx = -cos_o * sin_w - sin_o * cos_w * cos_i
    qy = -sin_o * sin_w + cos_o * cos_w * cos_i
    qz = cos_w * sin_i

    r_eci = (x_p * px + y_p * qx, x_p * py + y_p * qy, x_p * pz + y_p * qz)
    v_eci = (vx_p * px + vy_p * qx, vx_p * py + vy_p * qy, vx_p * pz + vy_p * qz)
    return r_eci, v_eci


# =====================================================================
# Clean-Room Pure-MITNC Near-Earth SGP4 Propagator
# Reference:
#   - Hoots, F. R. & Roehrich, R. L. (1980), "Spacetrack Report No. 3:
#     Models for Propagation of NORAD Element Sets", Project Spacetrack.
#   - Vallado, D. A., Crawford, P., Hujsak, R. & Kelso, T. S. (2006),
#     "Revisiting Spacetrack Report #3", AIAA 2006-6753.
# =====================================================================

SGP4_ALGORITHM_CITATION = (
    "Clean-room pure-MITNC near-Earth SGP4 implemented from Hoots & Roehrich (1980) "
    "Spacetrack Report No. 3 and Vallado, Crawford, Hujsak & Kelso (2006) AIAA 2006-6753 "
    "(WGS-72 default gravity constants, Brouwer/Kozai mean-motion recovery, secular J2/J2^2/J4, "
    "B* atmospheric drag C1-C5/D2-D4, J3 long-period and J2 short-period osculating terms)."
)


@dataclass(frozen=True)
class SGP4Gravity:
    """Earth gravity model constants for SGP4 propagation."""

    name: str
    mu_km3_s2: float
    radius_km: float
    j2: float
    j3: float
    j4: float

    @property
    def xke(self) -> float:
        return 60.0 / math.sqrt((self.radius_km ** 3) / self.mu_km3_s2)

    @property
    def j3oj2(self) -> float:
        return (self.j3 / self.j2) if abs(self.j2) > 1e-18 else 0.0

    @property
    def vkmpersec(self) -> float:
        return self.radius_km * self.xke / 60.0


# Vallado et al. (2006) AIAA 2006-6753 Table 1 constants.
SGP4_WGS72 = SGP4Gravity(
    name="wgs72",
    mu_km3_s2=398600.8,
    radius_km=6378.135,
    j2=0.001082616,
    j3=-0.00000253881,
    j4=-0.00000165597,
)

SGP4_WGS84 = SGP4Gravity(
    name="wgs84",
    mu_km3_s2=398600.5,
    radius_km=6378.137,
    j2=0.00108262998905,
    j3=-0.00000253215306,
    j4=-0.00000161098761,
)

SGP4_TWOBODY = SGP4Gravity(
    name="twobody",
    mu_km3_s2=MU_EARTH_KM3_S2,
    radius_km=R_EARTH_EQ_KM,
    j2=0.0,
    j3=0.0,
    j4=0.0,
)


@dataclass(frozen=True)
class SGP4Model:
    """Precomputed near-Earth SGP4 secular, drag, and periodic coefficients."""

    gravity: SGP4Gravity
    epoch_utc: dt.datetime
    bstar: float
    inclo: float
    nodeo: float
    ecco: float
    argpo: float
    mo: float
    no_unkozai: float
    ao: float
    isimp: bool
    cosio: float
    sinio: float
    cosio2: float
    x3thm1: float
    x1mth2: float
    x7thm1: float
    mdot: float
    argpdot: float
    nodedot: float
    cc1: float
    cc4: float
    cc5: float
    d2: float
    d3: float
    d4: float
    delmo: float
    eta: float
    omgcof: float
    sinmao: float
    t2cof: float
    t3cof: float
    t4cof: float
    t5cof: float
    xmcof: float
    nodecf: float
    aycof: float
    xlcof: float


_SGP4_MODEL_CACHE: dict[tuple[Any, ...], SGP4Model] = {}


def _resolve_sgp4_gravity(gravity: str | SGP4Gravity) -> SGP4Gravity:
    if isinstance(gravity, SGP4Gravity):
        return gravity
    key = gravity.strip().lower()
    if key == "wgs72":
        return SGP4_WGS72
    if key == "wgs84":
        return SGP4_WGS84
    if key == "twobody":
        return SGP4_TWOBODY
    raise ValueError(f"unsupported SGP4 gravity model: {gravity!r}")


def init_sgp4_model(
    tle: TLEElement,
    *,
    gravity: str | SGP4Gravity = "wgs72",
    zero_bstar: bool = False,
) -> SGP4Model:
    """Initialize near-Earth SGP4 coefficients from a parsed NORAD TLE or OMM element."""
    grav = _resolve_sgp4_gravity(gravity)
    cache_key = (
        tle.norad_id,
        tle.epoch_utc.isoformat(),
        tle.inclination_deg,
        tle.raan_deg,
        tle.eccentricity,
        tle.arg_perigee_deg,
        tle.mean_anomaly_deg,
        tle.mean_motion_rev_day,
        tle.bstar,
        grav.name,
        bool(zero_bstar),
    )
    cached = _SGP4_MODEL_CACHE.get(cache_key)
    if cached is not None:
        return cached

    xke = grav.xke
    j2 = grav.j2
    j4 = grav.j4
    j3oj2 = grav.j3oj2
    re_km = grav.radius_km

    inclo = math.radians(tle.inclination_deg)
    nodeo = math.radians(tle.raan_deg)
    ecco = float(tle.eccentricity)
    argpo = math.radians(tle.arg_perigee_deg)
    mo = math.radians(tle.mean_anomaly_deg)
    no_kozai = (tle.mean_motion_rev_day * 2.0 * math.pi) / 1440.0  # rad / min
    bstar = 0.0 if zero_bstar else float(tle.bstar)

    cosio = math.cos(inclo)
    sinio = math.sin(inclo)
    cosio2 = cosio * cosio
    cosio4 = cosio2 * cosio2
    x3thm1 = 3.0 * cosio2 - 1.0
    x1mth2 = 1.0 - cosio2
    x7thm1 = 7.0 * cosio2 - 1.0
    con42 = 1.0 - 5.0 * cosio2

    eccsq = ecco * ecco
    omeosq = max(1e-12, 1.0 - eccsq)
    rteosq = math.sqrt(omeosq)

    # Un-Kozai mean motion recovery (Hoots & Roehrich 1980; Vallado 2006).
    a1 = (xke / no_kozai) ** (2.0 / 3.0)
    d1 = 0.75 * j2 * x3thm1 / (rteosq * omeosq)
    del1 = d1 / (a1 * a1)
    ao_tmp = a1 * (1.0 - del1 * ((1.0 / 3.0) + del1 * (1.0 + (134.0 / 81.0) * del1)))
    delo = d1 / (ao_tmp * ao_tmp)
    no_unkozai = no_kozai / (1.0 + delo)
    ao = (xke / no_unkozai) ** (2.0 / 3.0)

    period_min = (2.0 * math.pi) / no_unkozai
    if period_min >= 225.0:
        raise ValueError(
            f"near-Earth SGP4 requires orbital period < 225 min (got {period_min:.2f} min; "
            "deep-space SDP4 is outside LEO scope)"
        )

    # Atmospheric density parameters based on perigee height.
    perige_km = (ao * (1.0 - ecco) - 1.0) * re_km
    if perige_km < 156.0:
        sfour_km = 20.0 if perige_km < 98.0 else (perige_km - 78.0)
        qzms24 = ((120.0 - sfour_km) / re_km) ** 4
        sfour = sfour_km / re_km + 1.0
    else:
        sfour = 78.0 / re_km + 1.0
        qzms24 = ((120.0 - 78.0) / re_km) ** 4

    isimp = (ao * (1.0 - ecco)) < (220.0 / re_km + 1.0)

    pinvsq = 1.0 / (ao * ao * omeosq * omeosq)
    tsi = 1.0 / max(1e-9, ao - sfour)
    eta = ao * ecco * tsi
    etasq = eta * eta
    eeta = ecco * eta
    psisq = max(1e-12, abs(1.0 - etasq))
    coef = qzms24 * (tsi ** 4)
    coef1 = coef / (psisq ** 3.5)

    cc2 = (
        coef1
        * no_unkozai
        * (
            ao * (1.0 + 1.5 * etasq + eeta * (4.0 + etasq))
            + 0.375 * j2 * tsi / psisq * x3thm1 * (8.0 + 3.0 * etasq * (8.0 + etasq))
        )
    )
    cc1 = bstar * cc2
    cc3 = (-2.0 * coef * tsi * j3oj2 * no_unkozai * sinio / ecco) if ecco > 1.0e-4 else 0.0
    cc4 = (
        2.0
        * no_unkozai
        * coef1
        * ao
        * omeosq
        * (
            eta * (2.0 + 0.5 * etasq)
            + ecco * (0.5 + 2.0 * etasq)
            - j2
            * tsi
            / (ao * psisq)
            * (
                -3.0 * x3thm1 * (1.0 - 2.0 * eeta + etasq * (1.5 - 0.5 * eeta))
                + 0.75 * x1mth2 * (2.0 * etasq - eeta * (1.0 + etasq)) * math.cos(2.0 * argpo)
            )
        )
    )
    cc5 = 2.0 * coef1 * ao * omeosq * (1.0 + 2.75 * (etasq + eeta) + eeta * etasq)

    # Secular gravity rates (J2, J2^2, J4).
    temp1 = 1.5 * j2 * pinvsq * no_unkozai
    temp2 = 0.5 * temp1 * j2 * pinvsq
    temp3 = -0.46875 * j4 * pinvsq * pinvsq * no_unkozai

    mdot = (
        no_unkozai
        + 0.5 * temp1 * rteosq * x3thm1
        + 0.0625 * temp2 * rteosq * (13.0 - 78.0 * cosio2 + 137.0 * cosio4)
    )
    argpdot = (
        -0.5 * temp1 * con42
        + 0.0625 * temp2 * (7.0 - 114.0 * cosio2 + 395.0 * cosio4)
        + temp3 * (3.0 - 36.0 * cosio2 + 49.0 * cosio4)
    )
    xhdot1 = -temp1 * cosio
    nodedot = (
        xhdot1
        + (0.5 * temp2 * (4.0 - 19.0 * cosio2) + 2.0 * temp3 * (3.0 - 7.0 * cosio2)) * cosio
    )

    omgcof = bstar * cc3 * math.cos(argpo)
    xmcof = (-(2.0 / 3.0) * coef * bstar / eeta) if (ecco > 1.0e-4 and abs(eeta) > 1e-12) else 0.0
    nodecf = 3.5 * omeosq * xhdot1 * cc1
    t2cof = 1.5 * cc1

    # Long-period J3 coefficients.
    denom_xl = (1.0 + cosio) if abs(cosio + 1.0) > 1.5e-12 else 1.5e-12
    xlcof = -0.25 * j3oj2 * sinio * (3.0 + 5.0 * cosio) / denom_xl
    aycof = -0.5 * j3oj2 * sinio

    delmo = (1.0 + eta * math.cos(mo)) ** 3
    sinmao = math.sin(mo)

    if not isimp:
        cc1sq = cc1 * cc1
        d2 = 4.0 * ao * tsi * cc1sq
        temp = d2 * tsi * cc1 / 3.0
        d3 = (17.0 * ao + sfour) * temp
        d4 = 0.5 * temp * ao * tsi * (221.0 * ao + 31.0 * sfour) * cc1
        t3cof = d2 + 2.0 * cc1sq
        t4cof = 0.25 * (3.0 * d3 + cc1 * (12.0 * d2 + 10.0 * cc1sq))
        t5cof = 0.2 * (
            3.0 * d4
            + 12.0 * cc1 * d3
            + 6.0 * d2 * d2
            + 15.0 * cc1sq * (2.0 * d2 + cc1sq)
        )
    else:
        d2 = d3 = d4 = 0.0
        t3cof = t4cof = t5cof = 0.0

    model = SGP4Model(
        gravity=grav,
        epoch_utc=tle.epoch_utc,
        bstar=bstar,
        inclo=inclo,
        nodeo=nodeo,
        ecco=ecco,
        argpo=argpo,
        mo=mo,
        no_unkozai=no_unkozai,
        ao=ao,
        isimp=isimp,
        cosio=cosio,
        sinio=sinio,
        cosio2=cosio2,
        x3thm1=x3thm1,
        x1mth2=x1mth2,
        x7thm1=x7thm1,
        mdot=mdot,
        argpdot=argpdot,
        nodedot=nodedot,
        cc1=cc1,
        cc4=cc4,
        cc5=cc5,
        d2=d2,
        d3=d3,
        d4=d4,
        delmo=delmo,
        eta=eta,
        omgcof=omgcof,
        sinmao=sinmao,
        t2cof=t2cof,
        t3cof=t3cof,
        t4cof=t4cof,
        t5cof=t5cof,
        xmcof=xmcof,
        nodecf=nodecf,
        aycof=aycof,
        xlcof=xlcof,
    )
    _SGP4_MODEL_CACHE[cache_key] = model
    return model


def propagate_sgp4_eci(
    tle: TLEElement,
    ts_utc: dt.datetime,
    *,
    gravity: str | SGP4Gravity = "wgs72",
    zero_bstar: bool = False,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Propagate ``tle`` to ``ts_utc`` using clean-room near-Earth SGP4 (TEME km, km/s)."""
    m = init_sgp4_model(tle, gravity=gravity, zero_bstar=zero_bstar)
    t_utc = ensure_utc(ts_utc)
    tsince = (t_utc - m.epoch_utc).total_seconds() / 60.0  # minutes

    grav = m.gravity
    xke = grav.xke
    j2 = grav.j2
    re_km = grav.radius_km
    twopi = 2.0 * math.pi

    # Secular gravity and atmospheric drag updates.
    xmdf = m.mo + m.mdot * tsince
    argpdf = m.argpo + m.argpdot * tsince
    nodedf = m.nodeo + m.nodedot * tsince
    argpm = argpdf
    mm = xmdf
    t2 = tsince * tsince
    nodem = nodedf + m.nodecf * t2
    tempa = 1.0 - m.cc1 * tsince
    tempe = m.bstar * m.cc4 * tsince
    templ = m.t2cof * t2

    if not m.isimp:
        delomg = m.omgcof * tsince
        delmtemp = 1.0 + m.eta * math.cos(xmdf)
        delm = m.xmcof * (delmtemp * delmtemp * delmtemp - m.delmo)
        temp = delomg + delm
        mm = xmdf + temp
        argpm = argpdf - temp
        t3 = t2 * tsince
        t4 = t3 * tsince
        tempa = tempa - m.d2 * t2 - m.d3 * t3 - m.d4 * t4
        tempe = tempe + m.bstar * m.cc5 * (math.sin(mm) - m.sinmao)
        templ = templ + m.t3cof * t3 + t4 * (m.t4cof + tsince * m.t5cof)

    nm = m.no_unkozai
    am = ((xke / nm) ** (2.0 / 3.0)) * tempa * tempa
    if am <= 0.0:
        raise ValueError("SGP4 orbit decayed (non-positive semi-major axis)")
    nm = xke / (am ** 1.5)
    em = m.ecco - tempe
    if em >= 1.0 or em < -0.001:
        raise ValueError(f"SGP4 eccentricity out of elliptical bounds: {em}")
    if em < 1.0e-6:
        em = 1.0e-6

    mm = mm + m.no_unkozai * templ
    xlm = (mm + argpm + nodem) % twopi
    nodem = nodem % twopi
    argpm = argpm % twopi
    mm = (xlm - argpm - nodem) % twopi

    # Long-period J3 periodic terms.
    sinim = m.sinio
    cosim = m.cosio
    axnl = em * math.cos(argpm)
    temp = 1.0 / (am * (1.0 - em * em))
    aynl = em * math.sin(argpm) + temp * m.aycof
    xl = (mm + argpm + nodem + temp * m.xlcof * axnl) % twopi

    # Solve Kepler's equation in equinoctial longitude U = L - Omega.
    u = (xl - nodem) % twopi
    eo1 = u
    sineo1 = 0.0
    coseo1 = 1.0
    for _ in range(16):
        sineo1 = math.sin(eo1)
        coseo1 = math.cos(eo1)
        denom = 1.0 - coseo1 * axnl - sineo1 * aynl
        tem5 = (u - aynl * coseo1 + axnl * sineo1 - eo1) / denom
        if tem5 > 0.95:
            tem5 = 0.95
        elif tem5 < -0.95:
            tem5 = -0.95
        eo1 += tem5
        if abs(tem5) < 1e-12:
            break

    # Short-period preliminary quantities.
    ecose = axnl * coseo1 + aynl * sineo1
    esine = axnl * sineo1 - aynl * coseo1
    el2 = axnl * axnl + aynl * aynl
    pl = am * (1.0 - el2)
    if pl <= 0.0:
        raise ValueError("SGP4 semi-latus rectum non-positive (decayed)")
    rl = am * (1.0 - ecose)
    rdotl = math.sqrt(am) * esine / rl
    rvdotl = math.sqrt(pl) / rl
    betal = math.sqrt(max(1e-12, 1.0 - el2))
    temp = esine / (1.0 + betal)
    sinu = (am / rl) * (sineo1 - aynl - axnl * temp)
    cosu = (am / rl) * (coseo1 - axnl + aynl * temp)
    su = math.atan2(sinu, cosu)
    sin2u = (cosu + cosu) * sinu
    cos2u = 1.0 - 2.0 * sinu * sinu

    # Short-period J2 osculating corrections.
    temp = 1.0 / pl
    temp1 = 0.5 * j2 * temp
    temp2 = temp1 * temp
    mrt = rl * (1.0 - 1.5 * temp2 * betal * m.x3thm1) + 0.5 * temp1 * m.x1mth2 * cos2u
    if mrt < 1.0:
        raise ValueError(f"SGP4 satellite radius decayed below Earth surface: {mrt * re_km:.2f} km")
    su = su - 0.25 * temp2 * m.x7thm1 * sin2u
    xnode = nodem + 1.5 * temp2 * cosim * sin2u
    xinc = m.inclo + 1.5 * temp2 * cosim * sinim * cos2u
    mvt = rdotl - nm * temp1 * m.x1mth2 * sin2u / xke
    rvdot = rvdotl + nm * temp1 * (m.x1mth2 * cos2u + 1.5 * m.x3thm1) / xke

    # Orientation unit vectors in TEME frame.
    sinsu = math.sin(su)
    cossu = math.cos(su)
    snod = math.sin(xnode)
    cnod = math.cos(xnode)
    sini = math.sin(xinc)
    cosi = math.cos(xinc)

    xmx = -snod * cosi
    xmy = cnod * cosi
    ux = xmx * sinsu + cnod * cossu
    uy = xmy * sinsu + snod * cossu
    uz = sini * sinsu
    vx = xmx * cossu - cnod * sinsu
    vy = xmy * cossu - snod * sinsu
    vz = sini * cossu

    r_km = (mrt * re_km * ux, mrt * re_km * uy, mrt * re_km * uz)
    v_scale = grav.vkmpersec
    v_km_s = (
        (mvt * ux + rvdot * vx) * v_scale,
        (mvt * uy + rvdot * vy) * v_scale,
        (mvt * uz + rvdot * vz) * v_scale,
    )
    return r_km, v_km_s


def get_external_sgp4_info() -> dict[str, Any]:
    """Detect whether the optional third-party Python ``sgp4`` oracle is installed."""
    try:
        import sgp4  # type: ignore[import-not-found]
        from sgp4.api import Satrec, jday  # type: ignore[import-not-found]

        _ = (Satrec, jday)
        return {
            "installed": True,
            "package": "sgp4",
            "version": getattr(sgp4, "__version__", "unknown"),
            "note": "Optional third-party Python sgp4 package available as external black-box oracle.",
        }
    except ImportError:
        return {
            "installed": False,
            "package": "sgp4",
            "version": None,
            "note": (
                "Third-party Python sgp4 package is not installed; using clean-room pure-MITNC "
                "near-Earth SGP4 (Hoots & Roehrich 1980 / Vallado et al. AIAA 2006-6753)."
            ),
        }


def propagate_external_sgp4_eci(
    tle: TLEElement,
    ts_utc: dt.datetime,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Propagate ``tle`` using external Python ``sgp4`` package if installed."""
    try:
        from sgp4.api import Satrec, jday  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("optional third-party python 'sgp4' package is not installed") from exc

    t = ensure_utc(ts_utc)
    sat = Satrec.twoline2rv(tle.line1, tle.line2)
    sec = t.second + t.microsecond / 1_000_000.0
    jd, fr = jday(t.year, t.month, t.day, t.hour, t.minute, sec)
    err, r_vec, v_vec = sat.sgp4(jd, fr)
    if err != 0:
        raise ValueError(f"external sgp4 error code {err}")
    return (float(r_vec[0]), float(r_vec[1]), float(r_vec[2])), (
        float(v_vec[0]),
        float(v_vec[1]),
        float(v_vec[2]),
    )


PROPAGATOR_LABELS: dict[str, str] = {
    "kepler_j2": "keplerian_j2_wgs84_cleanroom",
    "kepler_j2_no_mdot": "keplerian_j2_no_mdot_ablation",
    "sgp4": "sgp4_wgs72_cleanroom",
    "sgp4_wgs84": "sgp4_wgs84_cleanroom",
    "sgp4_zero_bstar": "sgp4_wgs72_zero_bstar_ablation",
    "sgp4_external": "sgp4_external_oracle",
}


def _propagate_by_mode(
    tle: TLEElement,
    ts_utc: dt.datetime,
    propagator: str = "kepler_j2",
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    key = propagator.strip().lower()
    if key == "kepler_j2":
        return propagate_eci(tle, ts_utc, include_j2=True, include_mdot_j2=True)
    if key == "kepler_j2_no_mdot":
        return propagate_eci(tle, ts_utc, include_j2=True, include_mdot_j2=False)
    if key == "sgp4":
        return propagate_sgp4_eci(tle, ts_utc, gravity="wgs72", zero_bstar=False)
    if key == "sgp4_wgs84":
        return propagate_sgp4_eci(tle, ts_utc, gravity="wgs84", zero_bstar=False)
    if key == "sgp4_zero_bstar":
        return propagate_sgp4_eci(tle, ts_utc, gravity="wgs72", zero_bstar=True)
    if key == "sgp4_external":
        return propagate_external_sgp4_eci(tle, ts_utc)
    raise ValueError(
        f"unsupported propagator {propagator!r}; choose from {sorted(PROPAGATOR_LABELS)}"
    )


def observer_ecef(obs_lat: float, obs_lon: float, alt_m: float = 0.0) -> tuple[float, float, float]:
    """Convert observer WGS-84 geodetic coordinates to ECEF position in km."""
    phi = math.radians(obs_lat)
    lam = math.radians(obs_lon)
    h_km = alt_m / 1000.0
    sin_phi = math.sin(phi)
    cos_phi = math.cos(phi)
    n_curv = R_EARTH_EQ_KM / math.sqrt(1.0 - WGS84_E2 * sin_phi * sin_phi)
    x = (n_curv + h_km) * cos_phi * math.cos(lam)
    y = (n_curv + h_km) * cos_phi * math.sin(lam)
    z = (n_curv * (1.0 - WGS84_E2) + h_km) * sin_phi
    return (x, y, z)


def eci_to_ecef(
    r_eci: tuple[float, float, float],
    v_eci: tuple[float, float, float],
    ts_utc: dt.datetime,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Transform ECI position/velocity (km, km/s) to rotating ECEF frame."""
    theta = gmst_rad(ts_utc)
    c = math.cos(theta)
    s = math.sin(theta)

    rx = r_eci[0] * c + r_eci[1] * s
    ry = -r_eci[0] * s + r_eci[1] * c
    rz = r_eci[2]

    vx_rot = v_eci[0] * c + v_eci[1] * s
    vy_rot = -v_eci[0] * s + v_eci[1] * c
    vz_rot = v_eci[2]

    # v_ecef = R_z(theta) * v_eci - omega_earth x r_ecef
    vx = vx_rot + OMEGA_EARTH_RAD_S * ry
    vy = vy_rot - OMEGA_EARTH_RAD_S * rx
    vz = vz_rot
    return (rx, ry, rz), (vx, vy, vz)


def doppler_shift_hz(range_rate_m_s: float, freq_mhz: float) -> float:
    """Compute relativistic-first-order Doppler shift ``-(v_los / c) * f_0`` in Hz.

    Sign convention:
      - ``range_rate_m_s < 0`` (satellite approaching) -> positive Doppler shift.
      - ``range_rate_m_s > 0`` (satellite receding)    -> negative Doppler shift.
    """
    return -(range_rate_m_s / SPEED_OF_LIGHT_M_S) * (freq_mhz * 1_000_000.0)


def look_angles(
    tle: TLEElement,
    ts_utc: dt.datetime,
    obs_lat: float = DEFAULT_OBSERVER_LAT,
    obs_lon: float = DEFAULT_OBSERVER_LON,
    alt_m: float = DEFAULT_OBSERVER_ALT_M,
    *,
    freq_mhz: float | None = None,
    propagator: str = "kepler_j2",
) -> dict[str, Any]:
    """Compute topocentric Az/El, slant range, range-rate, and Doppler at ``ts_utc``."""
    t = ensure_utc(ts_utc)
    r_eci, v_eci = _propagate_by_mode(tle, t, propagator=propagator)
    r_ecef, v_ecef = eci_to_ecef(r_eci, v_eci, t)
    obs = observer_ecef(obs_lat, obs_lon, alt_m)

    dx = r_ecef[0] - obs[0]
    dy = r_ecef[1] - obs[1]
    dz = r_ecef[2] - obs[2]
    slant_km = math.sqrt(dx * dx + dy * dy + dz * dz)

    phi = math.radians(obs_lat)
    lam = math.radians(obs_lon)
    sin_phi, cos_phi = math.sin(phi), math.cos(phi)
    sin_lam, cos_lam = math.sin(lam), math.cos(lam)

    # Local East-North-Up (ENU) components of slant vector.
    east = -sin_lam * dx + cos_lam * dy
    north = -sin_phi * cos_lam * dx - sin_phi * sin_lam * dy + cos_phi * dz
    up = cos_phi * cos_lam * dx + cos_phi * sin_lam * dy + sin_phi * dz

    el_rad = math.asin(max(-1.0, min(1.0, up / max(slant_km, 1e-12))))
    az_rad = math.atan2(east, north) % (2.0 * math.pi)

    range_rate_km_s = (dx * v_ecef[0] + dy * v_ecef[1] + dz * v_ecef[2]) / max(slant_km, 1e-12)
    range_rate_m_s = range_rate_km_s * 1000.0
    f0_mhz = tle.nominal_freq_mhz if freq_mhz is None else float(freq_mhz)
    df_hz = doppler_shift_hz(range_rate_m_s, f0_mhz)

    # Approximate spherical sub-satellite geodetic coordinates for display.
    r_sat_km = math.sqrt(r_ecef[0] ** 2 + r_ecef[1] ** 2 + r_ecef[2] ** 2)
    sub_lat = math.degrees(math.asin(max(-1.0, min(1.0, r_ecef[2] / max(r_sat_km, 1e-12)))))
    sub_lon = math.degrees(math.atan2(r_ecef[1], r_ecef[0]))

    return {
        "t_utc": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "az_deg": round(math.degrees(az_rad), 3),
        "el_deg": round(math.degrees(el_rad), 3),
        "range_km": round(slant_km, 3),
        "range_rate_m_s": round(range_rate_m_s, 3),
        "doppler_hz": round(df_hz, 3),
        "freq_mhz": round(f0_mhz, 6),
        "rx_freq_mhz": round(f0_mhz + df_hz / 1_000_000.0, 6),
        "sub_lat": round(sub_lat, 3),
        "sub_lon": round(sub_lon, 3),
        "sat_alt_km": round(r_sat_km - R_EARTH_EQ_KM, 2),
    }


def _elevation_deg(
    tle: TLEElement,
    t_epoch_s: float,
    t0_utc: dt.datetime,
    obs_lat: float,
    obs_lon: float,
    alt_m: float,
    propagator: str = "kepler_j2",
) -> float:
    ts = t0_utc + dt.timedelta(seconds=t_epoch_s)
    return float(look_angles(tle, ts, obs_lat, obs_lon, alt_m, propagator=propagator)["el_deg"])


def _bisect_crossing(
    tle: TLEElement,
    t_lo: float,
    t_hi: float,
    target_el: float,
    t0_utc: dt.datetime,
    obs_lat: float,
    obs_lon: float,
    alt_m: float,
    *,
    rising: bool,
    propagator: str = "kepler_j2",
) -> float:
    """Refine AOS/LOS horizon crossing time to < 0.25 s via bisection."""
    lo, hi = t_lo, t_hi
    for _ in range(16):
        mid = 0.5 * (lo + hi)
        el_mid = _elevation_deg(tle, mid, t0_utc, obs_lat, obs_lon, alt_m, propagator=propagator)
        if rising:
            if el_mid < target_el:
                lo = mid
            else:
                hi = mid
        else:
            if el_mid >= target_el:
                lo = mid
            else:
                hi = mid
        if hi - lo < 0.25:
            break
    return 0.5 * (lo + hi)


def _find_tca(
    tle: TLEElement,
    t_aos: float,
    t_los: float,
    t0_utc: dt.datetime,
    obs_lat: float,
    obs_lon: float,
    alt_m: float,
    *,
    propagator: str = "kepler_j2",
) -> float:
    """Refine time of closest approach (maximum elevation) via golden-section search."""
    inv_phi = (math.sqrt(5.0) - 1.0) / 2.0
    a, b = t_aos, t_los
    c = b - inv_phi * (b - a)
    d = a + inv_phi * (b - a)
    fc = _elevation_deg(tle, c, t0_utc, obs_lat, obs_lon, alt_m, propagator=propagator)
    fd = _elevation_deg(tle, d, t0_utc, obs_lat, obs_lon, alt_m, propagator=propagator)
    for _ in range(20):
        if fc < fd:
            a = c
            c = d
            fc = fd
            d = a + inv_phi * (b - a)
            fd = _elevation_deg(tle, d, t0_utc, obs_lat, obs_lon, alt_m, propagator=propagator)
        else:
            b = d
            d = c
            fd = fc
            c = b - inv_phi * (b - a)
            fc = _elevation_deg(tle, c, t0_utc, obs_lat, obs_lon, alt_m, propagator=propagator)
        if b - a < 0.5:
            break
    return 0.5 * (a + b)


def predict_passes(
    satellites: Sequence[TLEElement] | None = None,
    *,
    obs_lat: float = DEFAULT_OBSERVER_LAT,
    obs_lon: float = DEFAULT_OBSERVER_LON,
    alt_m: float = DEFAULT_OBSERVER_ALT_M,
    start_utc: dt.datetime | None = None,
    hours: float = 12.0,
    min_elevation_deg: float = 5.0,
    freq_mhz_override: float | None = None,
    step_s: float | None = None,
    track_points: int = 33,
    propagator: str = "kepler_j2",
) -> dict[str, Any]:
    """Predict visible LEO satellite passes and Doppler curves for an observer."""
    if not (-90.0 <= obs_lat <= 90.0):
        raise ValueError(f"observer lat out of range [-90, 90]: {obs_lat}")
    if not (-180.0 <= obs_lon <= 180.0):
        raise ValueError(f"observer lon out of range [-180, 180]: {obs_lon}")
    if not (0.25 <= hours <= 168.0):
        raise ValueError(f"hours must lie in [0.25, 168.0], got {hours}")
    if not (0.0 <= min_elevation_deg < 90.0):
        raise ValueError(f"min_elevation_deg must lie in [0, 90), got {min_elevation_deg}")
    if freq_mhz_override is not None and freq_mhz_override <= 0.0:
        raise ValueError(f"freq_mhz_override must be positive, got {freq_mhz_override}")
    prop_key = propagator.strip().lower()
    if prop_key not in PROPAGATOR_LABELS:
        raise ValueError(
            f"unsupported propagator {propagator!r}; expected one of {sorted(PROPAGATOR_LABELS)}"
        )

    sats = list(satellites) if satellites is not None else get_builtin_catalog()
    t0 = ensure_utc(start_utc)
    total_s = hours * 3600.0
    dt_step = (30.0 if hours <= 24.0 else 60.0) if step_s is None else max(5.0, float(step_s))
    n_steps = int(math.ceil(total_s / dt_step))
    n_pts = max(5, min(121, int(track_points)))

    current_positions: list[dict[str, Any]] = []
    all_passes: list[dict[str, Any]] = []

    for sat in sats:
        f0 = sat.nominal_freq_mhz if freq_mhz_override is None else float(freq_mhz_override)
        now_ang = look_angles(sat, t0, obs_lat, obs_lon, alt_m, freq_mhz=f0, propagator=prop_key)
        current_positions.append({
            "satellite": sat.name,
            "norad_id": sat.norad_id,
            "band_label": sat.band_label,
            "visible": now_ang["el_deg"] >= min_elevation_deg,
            **now_ang,
        })

        # Coarse scan above horizon (0 deg) so passes peaking >= min_elevation_deg are captured cleanly.
        prev_t = 0.0
        prev_el = now_ang["el_deg"]
        in_pass = prev_el >= 0.0
        pass_aos: float = 0.0 if in_pass else -1.0

        def _finalize_pass(t_aos: float, t_los: float) -> None:
            if t_los <= t_aos + 1.0:
                return
            t_tca = _find_tca(sat, t_aos, t_los, t0, obs_lat, obs_lon, alt_m, propagator=prop_key)
            tca_ang = look_angles(
                sat,
                t0 + dt.timedelta(seconds=t_tca),
                obs_lat,
                obs_lon,
                alt_m,
                freq_mhz=f0,
                propagator=prop_key,
            )
            if tca_ang["el_deg"] < min_elevation_deg:
                return
            aos_ang = look_angles(
                sat,
                t0 + dt.timedelta(seconds=t_aos),
                obs_lat,
                obs_lon,
                alt_m,
                freq_mhz=f0,
                propagator=prop_key,
            )
            los_ang = look_angles(
                sat,
                t0 + dt.timedelta(seconds=t_los),
                obs_lat,
                obs_lon,
                alt_m,
                freq_mhz=f0,
                propagator=prop_key,
            )

            track: list[dict[str, Any]] = []
            span = t_los - t_aos
            for k in range(n_pts):
                tk = t_aos + (span * k) / (n_pts - 1)
                pt = look_angles(
                    sat,
                    t0 + dt.timedelta(seconds=tk),
                    obs_lat,
                    obs_lon,
                    alt_m,
                    freq_mhz=f0,
                    propagator=prop_key,
                )
                pt["t_offset_s"] = round(tk - t_aos, 2)
                track.append(pt)

            dops = [p["doppler_hz"] for p in track]
            tca_dt = t0 + dt.timedelta(seconds=t_tca)
            pass_staleness = compute_tle_staleness(sat, tca_dt, propagator=prop_key)
            all_passes.append({
                "pass_id": f"{sat.norad_id}-{int(round(t_aos))}",
                "satellite": sat.name,
                "norad_id": sat.norad_id,
                "band_label": sat.band_label,
                "nominal_freq_mhz": sat.nominal_freq_mhz,
                "freq_mhz": round(f0, 6),
                "aos_utc": aos_ang["t_utc"],
                "tca_utc": tca_ang["t_utc"],
                "los_utc": los_ang["t_utc"],
                "aos_offset_s": round(t_aos, 2),
                "tca_offset_s": round(t_tca, 2),
                "los_offset_s": round(t_los, 2),
                "duration_s": round(span, 2),
                "aos_az_deg": aos_ang["az_deg"],
                "tca_az_deg": tca_ang["az_deg"],
                "los_az_deg": los_ang["az_deg"],
                "max_elevation_deg": tca_ang["el_deg"],
                "min_range_km": tca_ang["range_km"],
                "tca_doppler_hz": tca_ang["doppler_hz"],
                "max_doppler_hz": round(max(dops), 3),
                "min_doppler_hz": round(min(dops), 3),
                "doppler_span_hz": round(max(dops) - min(dops), 3),
                "tle_age_hours": pass_staleness["age_hours"],
                "tle_staleness_status": pass_staleness["status"],
                "tle_staleness": pass_staleness,
                "track": track,
            })

        for step_idx in range(1, n_steps + 1):
            cur_t = min(total_s, step_idx * dt_step)
            cur_el = _elevation_deg(sat, cur_t, t0, obs_lat, obs_lon, alt_m, propagator=prop_key)
            if not in_pass and cur_el >= 0.0:
                pass_aos = _bisect_crossing(
                    sat, prev_t, cur_t, 0.0, t0, obs_lat, obs_lon, alt_m, rising=True, propagator=prop_key
                )
                in_pass = True
            elif in_pass and cur_el < 0.0:
                pass_los = _bisect_crossing(
                    sat, prev_t, cur_t, 0.0, t0, obs_lat, obs_lon, alt_m, rising=False, propagator=prop_key
                )
                _finalize_pass(pass_aos, pass_los)
                in_pass = False
                pass_aos = -1.0
            prev_t = cur_t
            prev_el = cur_el

        if in_pass and pass_aos >= 0.0:
            _finalize_pass(pass_aos, total_s)

    all_passes.sort(key=lambda item: (item["aos_offset_s"], item["norad_id"]))
    staleness_summary = summarize_tle_staleness(sats, t0, propagator=prop_key)
    stale_by_norad = {
        (item["norad_id"], item["epoch_utc"]): item for item in staleness_summary["per_satellite"]
    }
    catalog_entries: list[dict[str, Any]] = []
    for s in sats:
        entry = s.to_summary_dict()
        entry["tle_staleness"] = stale_by_norad.get((s.norad_id, entry["epoch_utc"]))
        catalog_entries.append(entry)

    return {
        "schema": "fg-sky-ephemeris-v1",
        "propagator": PROPAGATOR_LABELS[prop_key],
        "propagator_mode": prop_key,
        "offline_demo_note": (
            SGP4_ALGORITHM_CITATION
            if prop_key.startswith("sgp4")
            else (
                "Keplerian + secular J2 orbital propagator with built-in offline sample "
                "LEO catalog. Supply fresh TLEs for operational live pass tracking."
            )
        ),
        "observer": {
            "name": (
                DEFAULT_OBSERVER_NAME
                if abs(obs_lat - DEFAULT_OBSERVER_LAT) < 1e-3
                and abs(obs_lon - DEFAULT_OBSERVER_LON) < 1e-3
                else "Custom Observer"
            ),
            "lat": round(obs_lat, 5),
            "lon": round(obs_lon, 5),
            "alt_m": round(alt_m, 2),
        },
        "start_utc": t0.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hours": hours,
        "min_elevation_deg": min_elevation_deg,
        "freq_mhz_override": freq_mhz_override,
        "tle_staleness": staleness_summary,
        "catalog": catalog_entries,
        "current_positions": current_positions,
        "pass_count": len(all_passes),
        "passes": all_passes,
    }


# =====================================================================
# Built-in Offline Sample LEO TLE Catalog (NOAA / Amateur / LEO Demo)
# =====================================================================

_BUILTIN_SPEC: tuple[dict[str, Any], ...] = (
    {
        "name": "NOAA-19 (APT Demo)",
        "norad_id": 33591,
        "intl_designator": "09005A",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 98.7200,
        "raan_deg": 48.2500,
        "eccentricity": 0.0014200,
        "arg_perigee_deg": 122.4000,
        "mean_anomaly_deg": 237.8000,
        "mean_motion_rev_day": 14.12480000,
        "ndot_over_2": 0.00000120,
        "rev_number": 92140,
        "nominal_freq_mhz": 137.100,
        "band_label": "VHF Weather APT (137 MHz)",
    },
    {
        "name": "METEOR-M2-4 (LRPT Demo)",
        "norad_id": 59051,
        "intl_designator": "24039A",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 98.7600,
        "raan_deg": 162.8000,
        "eccentricity": 0.0008500,
        "arg_perigee_deg": 84.1000,
        "mean_anomaly_deg": 276.0000,
        "mean_motion_rev_day": 14.21240000,
        "ndot_over_2": 0.00000110,
        "rev_number": 14820,
        "nominal_freq_mhz": 137.900,
        "band_label": "VHF Weather LRPT (137 MHz)",
    },
    {
        "name": "NOAA-20 (HRPT Demo)",
        "norad_id": 43013,
        "intl_designator": "17073A",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 98.7400,
        "raan_deg": 295.4000,
        "eccentricity": 0.0001600,
        "arg_perigee_deg": 92.3000,
        "mean_anomaly_deg": 267.8000,
        "mean_motion_rev_day": 14.19550000,
        "ndot_over_2": 0.00000090,
        "rev_number": 47120,
        "nominal_freq_mhz": 1702.500,
        "band_label": "L-Band Weather HRPT (1.7 GHz)",
    },
    {
        "name": "ISS (ZARYA Amateur Demo)",
        "norad_id": 25544,
        "intl_designator": "98067A",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 51.6416,
        "raan_deg": 118.4000,
        "eccentricity": 0.0006200,
        "arg_perigee_deg": 210.5000,
        "mean_anomaly_deg": 149.6000,
        "mean_motion_rev_day": 15.49560000,
        "ndot_over_2": 0.00004500,
        "rev_number": 54310,
        "nominal_freq_mhz": 145.800,
        "band_label": "2m Amateur FM (145.8 MHz)",
    },
    {
        "name": "SO-50 (Amateur UHF Demo)",
        "norad_id": 27607,
        "intl_designator": "02058C",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 64.5600,
        "raan_deg": 232.1000,
        "eccentricity": 0.0052000,
        "arg_perigee_deg": 45.2000,
        "mean_anomaly_deg": 315.4000,
        "mean_motion_rev_day": 14.78920000,
        "ndot_over_2": 0.00000340,
        "rev_number": 88420,
        "nominal_freq_mhz": 436.795,
        "band_label": "70cm Amateur FM (436.8 MHz)",
    },
    {
        "name": "AO-91 (Elliptical LEO Demo)",
        "norad_id": 43017,
        "intl_designator": "17073E",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 97.6200,
        "raan_deg": 18.9000,
        "eccentricity": 0.0245000,
        "arg_perigee_deg": 155.0000,
        "mean_anomaly_deg": 205.0000,
        "mean_motion_rev_day": 14.82100000,
        "ndot_over_2": 0.00000500,
        "rev_number": 49110,
        "nominal_freq_mhz": 145.960,
        "band_label": "2m Amateur Elliptical LEO",
    },
)

_BUILTIN_CATALOG_CACHE: list[TLEElement] | None = None


def get_builtin_catalog() -> list[TLEElement]:
    """Return the built-in offline sample LEO TLE catalog (validated on load)."""
    global _BUILTIN_CATALOG_CACHE
    if _BUILTIN_CATALOG_CACHE is not None:
        return list(_BUILTIN_CATALOG_CACHE)
    catalog: list[TLEElement] = []
    for spec in _BUILTIN_SPEC:
        l1, l2 = build_tle_lines(
            norad_id=spec["norad_id"],
            intl_designator=spec["intl_designator"],
            epoch_year=spec["epoch_year"],
            epoch_day=spec["epoch_day"],
            inclination_deg=spec["inclination_deg"],
            raan_deg=spec["raan_deg"],
            eccentricity=spec["eccentricity"],
            arg_perigee_deg=spec["arg_perigee_deg"],
            mean_anomaly_deg=spec["mean_anomaly_deg"],
            mean_motion_rev_day=spec["mean_motion_rev_day"],
            ndot_over_2=spec["ndot_over_2"],
            rev_number=spec["rev_number"],
        )
        catalog.append(
            parse_tle(
                l1,
                l2,
                name=spec["name"],
                nominal_freq_mhz=spec["nominal_freq_mhz"],
                band_label=spec["band_label"],
                verify_checksum=True,
            )
        )
    _BUILTIN_CATALOG_CACHE = catalog
    return list(catalog)


# =====================================================================
# Clean-Room SGP4 Physics Verification & Kepler+J2 vs SGP4 Comparison
# =====================================================================

_SGP4_VALIDATION_SPEC: tuple[dict[str, Any], ...] = (
    {
        "name": "NOAA-19 (VHF APT 137 MHz, Sun-Sync ~850 km)",
        "short_id": "noaa19_137mhz",
        "norad_id": 33591,
        "intl_designator": "09005A",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 98.7200,
        "raan_deg": 48.2500,
        "eccentricity": 0.0014200,
        "arg_perigee_deg": 122.4000,
        "mean_anomaly_deg": 237.8000,
        "mean_motion_rev_day": 14.12480000,
        "ndot_over_2": 0.00000120,
        "bstar": 5.5e-5,
        "rev_number": 92140,
        "nominal_freq_mhz": 137.100,
        "band_label": "VHF Weather APT (137 MHz)",
    },
    {
        "name": "SO-50 (Amateur UHF 437 MHz, Mid-LEO ~620 km)",
        "short_id": "so50_437mhz",
        "norad_id": 27607,
        "intl_designator": "02058C",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 64.5600,
        "raan_deg": 232.1000,
        "eccentricity": 0.0052000,
        "arg_perigee_deg": 45.2000,
        "mean_anomaly_deg": 315.4000,
        "mean_motion_rev_day": 14.78920000,
        "ndot_over_2": 0.00000340,
        "bstar": 1.2e-4,
        "rev_number": 88420,
        "nominal_freq_mhz": 436.795,
        "band_label": "70cm Amateur UHF (437 MHz)",
    },
    {
        "name": "ISS-Class Amateur (UHF 437.8 MHz, High-Drag ~420 km)",
        "short_id": "iss_437mhz_highdrag",
        "norad_id": 25544,
        "intl_designator": "98067A",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 51.6416,
        "raan_deg": 118.4000,
        "eccentricity": 0.0006200,
        "arg_perigee_deg": 210.5000,
        "mean_anomaly_deg": 149.6000,
        "mean_motion_rev_day": 15.49560000,
        "ndot_over_2": 0.00004500,
        "bstar": 1.8e-4,
        "rev_number": 54310,
        "nominal_freq_mhz": 437.800,
        "band_label": "70cm Amateur High-Drag LEO (437.8 MHz)",
    },
    {
        "name": "LEO-D2C Shell (1997 MHz, VLEO/LEO ~540 km)",
        "short_id": "leo_d2c_1997mhz",
        "norad_id": 99540,
        "intl_designator": "26054A",
        "epoch_year": 2026,
        "epoch_day": 360.50000000,
        "inclination_deg": 53.2000,
        "raan_deg": 84.5000,
        "eccentricity": 0.0001800,
        "arg_perigee_deg": 90.0000,
        "mean_anomaly_deg": 270.0000,
        "mean_motion_rev_day": 15.08800000,
        "ndot_over_2": 0.00002500,
        "bstar": 2.5e-4,
        "rev_number": 12000,
        "nominal_freq_mhz": 1997.000,
        "band_label": "LEO Direct-to-Cell (1997 MHz)",
    },
)


def get_sgp4_validation_catalog() -> list[TLEElement]:
    """Return representative LEO validation TLEs with realistic non-zero B* drag terms."""
    out: list[TLEElement] = []
    for spec in _SGP4_VALIDATION_SPEC:
        l1, l2 = build_tle_lines(
            norad_id=spec["norad_id"],
            intl_designator=spec["intl_designator"],
            epoch_year=spec["epoch_year"],
            epoch_day=spec["epoch_day"],
            inclination_deg=spec["inclination_deg"],
            raan_deg=spec["raan_deg"],
            eccentricity=spec["eccentricity"],
            arg_perigee_deg=spec["arg_perigee_deg"],
            mean_anomaly_deg=spec["mean_anomaly_deg"],
            mean_motion_rev_day=spec["mean_motion_rev_day"],
            ndot_over_2=spec["ndot_over_2"],
            bstar=spec["bstar"],
            rev_number=spec["rev_number"],
        )
        out.append(
            parse_tle(
                l1,
                l2,
                name=spec["name"],
                nominal_freq_mhz=spec["nominal_freq_mhz"],
                band_label=spec["band_label"],
                verify_checksum=True,
            )
        )
    return out


def _wrap_angle_deg(delta_deg: float) -> float:
    return ((delta_deg + 180.0) % 360.0) - 180.0


def _rms(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    return math.sqrt(sum(v * v for v in values) / len(values))


def verify_sgp4_physics() -> dict[str, Any]:
    """Independently verify clean-room SGP4 conservation, kinematics, drag, and optional oracle."""
    val_sats = get_sgp4_validation_catalog()
    noaa = val_sats[0]
    leo_d2c = val_sats[3]
    checks: dict[str, Any] = {}

    # 1. Zero-perturbation reduction: SGP4(twobody, B*=0) == propagate_eci(include_j2=False).
    max_tb_pos_km = 0.0
    max_tb_vel_m_s = 0.0
    tle_zero_ndot_l1, tle_zero_ndot_l2 = build_tle_lines(
        norad_id=noaa.norad_id,
        intl_designator=noaa.intl_designator,
        epoch_year=noaa.epoch_year,
        epoch_day=noaa.epoch_day,
        inclination_deg=noaa.inclination_deg,
        raan_deg=noaa.raan_deg,
        eccentricity=0.0245,
        arg_perigee_deg=noaa.arg_perigee_deg,
        mean_anomaly_deg=noaa.mean_anomaly_deg,
        mean_motion_rev_day=noaa.mean_motion_rev_day,
        ndot_over_2=0.0,
        bstar=0.0,
        rev_number=noaa.rev_number,
    )
    tle_tb = parse_tle(tle_zero_ndot_l1, tle_zero_ndot_l2, name="TWOBODY-CHECK")
    for mins in (0.0, 17.0, 53.0, 145.0, 720.0):
        t = tle_tb.epoch_utc + dt.timedelta(minutes=mins)
        r_kep, v_kep = propagate_eci(tle_tb, t, include_j2=False)
        r_sgp, v_sgp = propagate_sgp4_eci(tle_tb, t, gravity=SGP4_TWOBODY, zero_bstar=True)
        dp = math.sqrt(sum((a - b) ** 2 for a, b in zip(r_kep, r_sgp)))
        dv = math.sqrt(sum((a - b) ** 2 for a, b in zip(v_kep, v_sgp))) * 1000.0
        max_tb_pos_km = max(max_tb_pos_km, dp)
        max_tb_vel_m_s = max(max_tb_vel_m_s, dv)
    checks["twobody_reduction"] = {
        "max_pos_diff_km": round(max_tb_pos_km, 12),
        "max_vel_diff_m_s": round(max_tb_vel_m_s, 9),
        "ok": max_tb_pos_km < 1e-8 and max_tb_vel_m_s < 1e-5,
    }

    # 2. Central-difference kinematic consistency dr/dt == v across full orbit (verifies mvt & rvdot).
    dt_fd = 0.05  # seconds
    max_fd_vel_err_m_s = 0.0
    for step in range(24):
        t = noaa.epoch_utc + dt.timedelta(minutes=step * 5.0)
        r_m, _ = propagate_sgp4_eci(noaa, t - dt.timedelta(seconds=dt_fd), gravity="wgs72")
        r_p, _ = propagate_sgp4_eci(noaa, t + dt.timedelta(seconds=dt_fd), gravity="wgs72")
        _, v_ana = propagate_sgp4_eci(noaa, t, gravity="wgs72")
        v_fd = tuple((rp - rm) / (2.0 * dt_fd) for rp, rm in zip(r_p, r_m))
        err_m_s = math.sqrt(sum((a - b) ** 2 for a, b in zip(v_fd, v_ana))) * 1000.0
        max_fd_vel_err_m_s = max(max_fd_vel_err_m_s, err_m_s)
    checks["kinematic_drdt_consistency"] = {
        "dt_s": dt_fd,
        "max_vel_mismatch_m_s": round(max_fd_vel_err_m_s, 4),
        "ok": max_fd_vel_err_m_s < 1.5,
    }

    # 3. J2 mechanical energy & axial angular momentum h_z conservation at B* = 0 over 24 h.
    # Verifies short-period J2 terms cancel O(J2) oscillations down to O(J2^2).
    g = SGP4_WGS72
    energies: list[float] = []
    hz_vals: list[float] = []
    for step in range(48):
        t = noaa.epoch_utc + dt.timedelta(minutes=step * 30.0)
        r, v = propagate_sgp4_eci(noaa, t, gravity=g, zero_bstar=True)
        rmag = math.sqrt(r[0] ** 2 + r[1] ** 2 + r[2] ** 2)
        v2 = v[0] ** 2 + v[1] ** 2 + v[2] ** 2
        sin_lat = r[2] / rmag
        u_j2 = -(g.mu_km3_s2 / rmag) * (
            1.0 - g.j2 * ((g.radius_km / rmag) ** 2) * (1.5 * sin_lat * sin_lat - 0.5)
        )
        energies.append(0.5 * v2 + u_j2)
        hz_vals.append(r[0] * v[1] - r[1] * v[0])
    e_rel_spread = (max(energies) - min(energies)) / abs(energies[0])
    hz_rel_spread = (max(hz_vals) - min(hz_vals)) / max(abs(hz_vals[0]), 1e-12)
    checks["j2_energy_and_hz_conservation"] = {
        "energy_rel_spread_24h": round(e_rel_spread, 9),
        "hz_rel_spread_24h": round(hz_rel_spread, 9),
        "ok": e_rel_spread < 5e-5 and hz_rel_spread < 5e-5,
    }

    # 4. B* atmospheric drag sign & quadratic along-track advance at 72 h on LEO-D2C.
    t72 = leo_d2c.epoch_utc + dt.timedelta(hours=72.0)
    r_drag, v_drag = propagate_sgp4_eci(leo_d2c, t72, gravity="wgs72", zero_bstar=False)
    r_nodrag, _ = propagate_sgp4_eci(leo_d2c, t72, gravity="wgs72", zero_bstar=True)
    dr_vec = tuple(a - b for a, b in zip(r_drag, r_nodrag))
    v_mag = math.sqrt(sum(c * c for c in v_drag))
    along_track_km = sum(d * v for d, v in zip(dr_vec, v_drag)) / max(v_mag, 1e-12)
    checks["bstar_drag_along_track_72h"] = {
        "satellite": leo_d2c.name,
        "bstar": leo_d2c.bstar,
        "along_track_advance_km": round(along_track_km, 3),
        "ok": along_track_km > 1.0,
    }

    # 5. Optional external Python `sgp4` black-box oracle check if installed.
    ext_info = get_external_sgp4_info()
    if ext_info["installed"]:
        max_ext_pos_m = 0.0
        max_ext_vel_mm_s = 0.0
        for sat in val_sats:
            for h in (0.0, 24.0, 72.0):
                t = sat.epoch_utc + dt.timedelta(hours=h)
                r_cr, v_cr = propagate_sgp4_eci(sat, t, gravity="wgs72")
                r_ex, v_ex = propagate_external_sgp4_eci(sat, t)
                dp_m = math.sqrt(sum((a - b) ** 2 for a, b in zip(r_cr, r_ex))) * 1000.0
                dv_mm = math.sqrt(sum((a - b) ** 2 for a, b in zip(v_cr, v_ex))) * 1_000_000.0
                max_ext_pos_m = max(max_ext_pos_m, dp_m)
                max_ext_vel_mm_s = max(max_ext_vel_mm_s, dv_mm)
        checks["external_sgp4_oracle"] = {
            **ext_info,
            "max_pos_diff_m": round(max_ext_pos_m, 4),
            "max_vel_diff_mm_s": round(max_ext_vel_mm_s, 4),
            "ok": max_ext_pos_m < 10.0,
        }
    else:
        checks["external_sgp4_oracle"] = {
            **ext_info,
            "ok": True,
        }

    return {
        "schema": "fg-sgp4-physics-verification-v1",
        "algorithm_citation": SGP4_ALGORITHM_CITATION,
        "external_sgp4": ext_info,
        "passed": all(bool(c.get("ok")) for c in checks.values()),
        "checks": checks,
    }


def compare_propagators_for_satellite(
    tle: TLEElement,
    *,
    test_propagator: str = "kepler_j2",
    ref_propagator: str = "sgp4",
    tle_age_hours: float = 0.0,
    window_hours: float = 24.0,
    obs_lat: float = DEFAULT_OBSERVER_LAT,
    obs_lon: float = DEFAULT_OBSERVER_LON,
    alt_m: float = DEFAULT_OBSERVER_ALT_M,
    min_elevation_deg: float = 5.0,
    sample_step_s: float = 10.0,
    ref_freqs_mhz: Sequence[float] = (137.0, 437.0, 1997.0),
) -> dict[str, Any]:
    """Quantify pass-timing, Az/El, ECI state, and Doppler error between two propagators."""
    t_start = tle.epoch_utc + dt.timedelta(hours=float(tle_age_hours))
    ref_pred = predict_passes(
        [tle],
        obs_lat=obs_lat,
        obs_lon=obs_lon,
        alt_m=alt_m,
        start_utc=t_start,
        hours=window_hours,
        min_elevation_deg=min_elevation_deg,
        propagator=ref_propagator,
    )
    test_pred = predict_passes(
        [tle],
        obs_lat=obs_lat,
        obs_lon=obs_lon,
        alt_m=alt_m,
        start_utc=t_start,
        hours=window_hours,
        min_elevation_deg=min_elevation_deg,
        propagator=test_propagator,
    )

    ref_passes = [
        p
        for p in ref_pred["passes"]
        if p["aos_offset_s"] > 1.0 and p["los_offset_s"] < window_hours * 3600.0 - 1.0
    ]
    test_passes = list(test_pred["passes"])

    aos_errs: list[float] = []
    tca_errs: list[float] = []
    los_errs: list[float] = []
    az_errs_all: list[float] = []
    az_errs_offzenith: list[float] = []
    el_errs: list[float] = []
    pos_errs_km: list[float] = []
    vel_errs_m_s: list[float] = []
    range_rate_errs_m_s: list[float] = []
    nom_doppler_errs_hz: list[float] = []
    matched_count = 0

    for rp in ref_passes:
        # Match nearest test pass within +/- 15 min around TCA.
        best_tp: dict[str, Any] | None = None
        best_dt = 900.0
        for tp in test_passes:
            dt_tca = abs(tp["tca_offset_s"] - rp["tca_offset_s"])
            if dt_tca < best_dt:
                best_dt = dt_tca
                best_tp = tp
        if best_tp is not None:
            matched_count += 1
            aos_errs.append(best_tp["aos_offset_s"] - rp["aos_offset_s"])
            tca_errs.append(best_tp["tca_offset_s"] - rp["tca_offset_s"])
            los_errs.append(best_tp["los_offset_s"] - rp["los_offset_s"])

        # Evaluate instantaneous look-angle, ECI state, and Doppler error along reference pass.
        t_off = rp["aos_offset_s"]
        while t_off <= rp["los_offset_s"] + 1e-6:
            ts = t_start + dt.timedelta(seconds=t_off)
            a_ref = look_angles(
                tle, ts, obs_lat, obs_lon, alt_m, freq_mhz=tle.nominal_freq_mhz, propagator=ref_propagator
            )
            a_tst = look_angles(
                tle, ts, obs_lat, obs_lon, alt_m, freq_mhz=tle.nominal_freq_mhz, propagator=test_propagator
            )
            r_ref, v_ref = _propagate_by_mode(tle, ts, propagator=ref_propagator)
            r_tst, v_tst = _propagate_by_mode(tle, ts, propagator=test_propagator)

            d_az = _wrap_angle_deg(a_tst["az_deg"] - a_ref["az_deg"])
            d_el = a_tst["el_deg"] - a_ref["el_deg"]
            d_rr = a_tst["range_rate_m_s"] - a_ref["range_rate_m_s"]
            d_df = a_tst["doppler_hz"] - a_ref["doppler_hz"]
            dp_km = math.sqrt(sum((a - b) ** 2 for a, b in zip(r_tst, r_ref)))
            dv_ms = math.sqrt(sum((a - b) ** 2 for a, b in zip(v_tst, v_ref))) * 1000.0

            az_errs_all.append(d_az)
            if a_ref["el_deg"] < 85.0:
                az_errs_offzenith.append(d_az)
            el_errs.append(d_el)
            range_rate_errs_m_s.append(d_rr)
            nom_doppler_errs_hz.append(d_df)
            pos_errs_km.append(dp_km)
            vel_errs_m_s.append(dv_ms)
            t_off += sample_step_s

    def _stats(vals: Sequence[float], digits: int = 3) -> dict[str, float | None]:
        if not vals:
            return {"mean": None, "rms": None, "max_abs": None}
        return {
            "mean": round(sum(vals) / len(vals), digits),
            "rms": round(_rms(vals), digits),
            "max_abs": round(max(abs(v) for v in vals), digits),
        }

    doppler_by_band_hz: dict[str, dict[str, float | None]] = {}
    for f_mhz in ref_freqs_mhz:
        scaled = [doppler_shift_hz(d_rr, float(f_mhz)) for d_rr in range_rate_errs_m_s]
        doppler_by_band_hz[f"{int(round(f_mhz))}mhz"] = _stats(scaled, digits=2)

    return {
        "satellite": tle.name,
        "norad_id": tle.norad_id,
        "nominal_freq_mhz": tle.nominal_freq_mhz,
        "inclination_deg": tle.inclination_deg,
        "perigee_alt_km": round(tle.perigee_alt_km, 1),
        "bstar": tle.bstar,
        "test_propagator": test_propagator,
        "ref_propagator": ref_propagator,
        "tle_age_hours": float(tle_age_hours),
        "window_hours": float(window_hours),
        "ref_pass_count": len(ref_passes),
        "matched_pass_count": matched_count,
        "sample_count": len(el_errs),
        "aos_err_s": _stats(aos_errs, digits=2),
        "tca_err_s": _stats(tca_errs, digits=2),
        "los_err_s": _stats(los_errs, digits=2),
        "az_err_deg": _stats(az_errs_offzenith or az_errs_all, digits=3),
        "az_err_all_deg": _stats(az_errs_all, digits=3),
        "el_err_deg": _stats(el_errs, digits=3),
        "eci_pos_err_km": _stats(pos_errs_km, digits=3),
        "eci_vel_err_m_s": _stats(vel_errs_m_s, digits=3),
        "range_rate_err_m_s": _stats(range_rate_errs_m_s, digits=3),
        "nominal_doppler_err_hz": _stats(nom_doppler_errs_hz, digits=2),
        "doppler_err_by_band_hz": doppler_by_band_hz,
    }


def run_sgp4_validation_benchmark(
    *,
    obs_lat: float = DEFAULT_OBSERVER_LAT,
    obs_lon: float = DEFAULT_OBSERVER_LON,
    alt_m: float = DEFAULT_OBSERVER_ALT_M,
    ages_hours: Sequence[float] = (0.0, 24.0, 72.0),
    window_hours: float = 24.0,
    min_elevation_deg: float = 5.0,
) -> dict[str, Any]:
    """Run full Marseille Kepler+J2 vs Standard SGP4 error quantification & ablation."""
    physics = verify_sgp4_physics()
    ext_info = get_external_sgp4_info()
    ref_mode = "sgp4_external" if ext_info["installed"] else "sgp4"
    val_sats = get_sgp4_validation_catalog()

    comparisons: list[dict[str, Any]] = []
    ablations: list[dict[str, Any]] = []
    epoch_instant_errors: list[dict[str, Any]] = []
    for sat in val_sats:
        # Exact t = epoch + 0 h instantaneous difference (pure short/long-period + gravity model).
        r_k0, v_k0 = _propagate_by_mode(sat, sat.epoch_utc, propagator="kepler_j2")
        r_s0, v_s0 = _propagate_by_mode(sat, sat.epoch_utc, propagator=ref_mode)
        dp0_km = math.sqrt(sum((a - b) ** 2 for a, b in zip(r_k0, r_s0)))
        dv0_ms = math.sqrt(sum((a - b) ** 2 for a, b in zip(v_k0, v_s0))) * 1000.0
        epoch_instant_errors.append({
            "satellite": sat.name,
            "norad_id": sat.norad_id,
            "eci_pos_err_0h_km": round(dp0_km, 3),
            "eci_vel_err_0h_m_s": round(dv0_ms, 3),
        })
        for age_h in ages_hours:
            comparisons.append(
                compare_propagators_for_satellite(
                    sat,
                    test_propagator="kepler_j2",
                    ref_propagator=ref_mode,
                    tle_age_hours=age_h,
                    window_hours=window_hours,
                    obs_lat=obs_lat,
                    obs_lon=obs_lon,
                    alt_m=alt_m,
                    min_elevation_deg=min_elevation_deg,
                )
            )
        # Error decomposition ablation at 24 h and 72 h:
        # 1) Removing Kozai n0 / m_dot_j2 double-counting (`kepler_j2_no_mdot`)
        # 2) Isolating B* drag contribution (`sgp4_zero_bstar`)
        for age_h in (24.0, 72.0):
            if age_h in ages_hours:
                for abl_mode in ("kepler_j2_no_mdot", "sgp4_zero_bstar"):
                    ablations.append(
                        compare_propagators_for_satellite(
                            sat,
                            test_propagator=abl_mode,
                            ref_propagator=ref_mode,
                            tle_age_hours=age_h,
                            window_hours=window_hours,
                            obs_lat=obs_lat,
                            obs_lon=obs_lon,
                            alt_m=alt_m,
                            min_elevation_deg=min_elevation_deg,
                        )
                    )

    return {
        "schema": "fg-sky-sgp4-validation-v1",
        "algorithm_citation": SGP4_ALGORITHM_CITATION,
        "reference_propagator": PROPAGATOR_LABELS[ref_mode],
        "external_sgp4": ext_info,
        "observer": {
            "name": (
                DEFAULT_OBSERVER_NAME
                if abs(obs_lat - DEFAULT_OBSERVER_LAT) < 1e-3
                and abs(obs_lon - DEFAULT_OBSERVER_LON) < 1e-3
                else "Custom Observer"
            ),
            "obs_lat": round(obs_lat, 5),
            "obs_lon": round(obs_lon, 5),
            "alt_m": round(alt_m, 2),
        },
        "ages_hours": [float(a) for a in ages_hours],
        "window_hours": float(window_hours),
        "min_elevation_deg": float(min_elevation_deg),
        "physics_verification": physics,
        "epoch_instant_errors": epoch_instant_errors,
        "comparisons": comparisons,
        "ablations": ablations,
    }


# Published near-Earth verification vectors from Vallado, Crawford, Hujsak & Kelso (2006),
# "Revisiting Spacetrack Report #3", AIAA 2006-6753 (SGP4-VER.TLE / tcppver.out, WGS-72 TEME).
VALLADO_NEAR_EARTH_TEST_VECTORS: tuple[dict[str, Any], ...] = (
    {
        "name": "Vanguard 1 (Vallado AIAA 2006-6753 #00005, high-e full drag)",
        "norad_id": 5,
        "regime": "eccentric_near_earth_full_drag",
        "line1": "1 00005U 58002B   00179.78495062  .00000023  00000-0  28098-4 0  4753",
        "line2": "2 00005  34.2682 348.7242 1859667 331.7664  19.3264 10.82419157413667",
        "checkpoints": (
            {
                "tsince_min": 0.0,
                "r_km": (7022.46529266, -1400.08296755, 0.03995155),
                "v_km_s": (1.893841015, 6.405893759, 4.534807250),
            },
            {
                "tsince_min": 360.0,
                "r_km": (-7154.03120202, -3783.17682504, -3536.19412294),
                "v_km_s": (4.741887409, -4.151817765, -2.093935425),
            },
            {
                "tsince_min": 720.0,
                "r_km": (-7134.59340119, 6531.68641334, 3260.27186483),
                "v_km_s": (-4.113793027, -2.911922039, -2.557327851),
            },
            {
                "tsince_min": 1080.0,
                "r_km": (5568.53901181, 4492.06992591, 3863.87641983),
                "v_km_s": (-4.209106476, 5.159719888, 2.744852980),
            },
            {
                "tsince_min": 1440.0,
                "r_km": (-938.55923943, -6268.18748831, -4294.02924751),
                "v_km_s": (7.536105209, -0.427127707, 0.989878080),
            },
        ),
    },
    {
        "name": "CBERS-2 / Sun-Sync Circular (Vallado AIAA 2006-6753 #28057)",
        "norad_id": 28057,
        "regime": "sun_synchronous_near_circular_leo",
        "line1": "1 28057U 03049A   06177.78615833  .00000060  00000-0  35940-4 0  1836",
        "line2": "2 28057  98.4283 247.6961 0000884  88.1964 271.9322 14.35478080140550",
        "checkpoints": (
            {
                "tsince_min": 0.0,
                "r_km": (-2715.28237486, -6619.26436889, -0.01341443),
                "v_km_s": (-1.008587273, 0.422782003, 7.385272942),
            },
            {
                "tsince_min": 120.0,
                "r_km": (-1816.87920942, -1835.78762132, 6661.07926465),
                "v_km_s": (2.325140071, 6.655669329, 2.463394512),
            },
        ),
    },
    {
        "name": "Low-Perigee Simplified Drag (Vallado AIAA 2006-6753 #28872, isimp=True)",
        "norad_id": 28872,
        "regime": "low_perigee_simplified_drag_isimp",
        "line1": "1 28872U 05037B   05333.02012661  .25992681  00000-0  24476-3 0  1534",
        "line2": "2 28872  96.4736 157.9986 0303955 244.0492 110.6523 16.46015938 10708",
        "checkpoints": (
            {
                "tsince_min": 0.0,
                "r_km": (-6131.82730456, 2446.52815528, -253.64211033),
                "v_km_s": (-0.144920228, 0.995100963, 7.658645067),
            },
        ),
    },
)


def verify_vallado_sgp4_vectors(
    *,
    pos_tol_km: float = 1e-5,
    vel_tol_km_s: float = 1e-7,
    include_external_oracle: bool = True,
) -> dict[str, Any]:
    """Verify clean-room SGP4 against Vallado et al. AIAA 2006-6753 reference vectors.

    Quantifies TEME position and velocity RMS / max error across eccentric full-drag
    (``00005``), sun-synchronous near-circular LEO (``28057``), and low-perigee
    simplified-drag ``isimp=True`` (``28872``) near-Earth test cases, plus an
    optional cross-check against the external Python ``sgp4`` package if installed.
    """
    all_pos_errs_km: list[float] = []
    all_vel_errs_km_s: list[float] = []
    per_satellite: list[dict[str, Any]] = []

    ext_info = get_external_sgp4_info()
    run_ext = bool(include_external_oracle and ext_info["installed"])
    ext_pos_errs_km: list[float] = []
    ext_vel_errs_km_s: list[float] = []

    for case in VALLADO_NEAR_EARTH_TEST_VECTORS:
        tle = parse_tle(case["line1"], case["line2"], name=case["name"], verify_checksum=True)
        model = init_sgp4_model(tle, gravity="wgs72")
        sat_pos_errs_km: list[float] = []
        sat_vel_errs_km_s: list[float] = []
        cp_rows: list[dict[str, Any]] = []

        for cp in case["checkpoints"]:
            tsince_min = float(cp["tsince_min"])
            t_eval = tle.epoch_utc + dt.timedelta(minutes=tsince_min)
            r_got, v_got = propagate_sgp4_eci(tle, t_eval, gravity="wgs72")
            r_ref = tuple(float(c) for c in cp["r_km"])
            v_ref = tuple(float(c) for c in cp["v_km_s"])

            dr_km = math.sqrt(sum((a - b) ** 2 for a, b in zip(r_got, r_ref)))
            dv_km_s = math.sqrt(sum((a - b) ** 2 for a, b in zip(v_got, v_ref)))
            sat_pos_errs_km.append(dr_km)
            sat_vel_errs_km_s.append(dv_km_s)
            all_pos_errs_km.append(dr_km)
            all_vel_errs_km_s.append(dv_km_s)

            row: dict[str, Any] = {
                "tsince_min": tsince_min,
                "pos_err_km": round(dr_km, 10),
                "pos_err_mm": round(dr_km * 1e6, 4),
                "vel_err_km_s": round(dv_km_s, 12),
                "vel_err_mm_s": round(dv_km_s * 1e6, 4),
                "ok": (dr_km <= pos_tol_km) and (dv_km_s <= vel_tol_km_s),
            }
            if run_ext:
                r_ex, v_ex = propagate_external_sgp4_eci(tle, t_eval)
                dr_ex_km = math.sqrt(sum((a - b) ** 2 for a, b in zip(r_got, r_ex)))
                dv_ex_km_s = math.sqrt(sum((a - b) ** 2 for a, b in zip(v_got, v_ex)))
                ext_pos_errs_km.append(dr_ex_km)
                ext_vel_errs_km_s.append(dv_ex_km_s)
                row["external_sgp4_pos_diff_mm"] = round(dr_ex_km * 1e6, 4)
                row["external_sgp4_vel_diff_mm_s"] = round(dv_ex_km_s * 1e6, 4)
            cp_rows.append(row)

        sat_pos_rms = _rms(sat_pos_errs_km)
        sat_pos_max = max(sat_pos_errs_km)
        sat_vel_rms = _rms(sat_vel_errs_km_s)
        sat_vel_max = max(sat_vel_errs_km_s)
        per_satellite.append({
            "norad_id": case["norad_id"],
            "name": case["name"],
            "regime": case["regime"],
            "isimp": bool(model.isimp),
            "checkpoint_count": len(cp_rows),
            "pos_rms_km": round(sat_pos_rms, 10),
            "pos_max_km": round(sat_pos_max, 10),
            "pos_rms_mm": round(sat_pos_rms * 1e6, 4),
            "pos_max_mm": round(sat_pos_max * 1e6, 4),
            "vel_rms_km_s": round(sat_vel_rms, 12),
            "vel_max_km_s": round(sat_vel_max, 12),
            "vel_rms_mm_s": round(sat_vel_rms * 1e6, 4),
            "vel_max_mm_s": round(sat_vel_max * 1e6, 4),
            "ok": all(r["ok"] for r in cp_rows),
            "checkpoints": cp_rows,
        })

    pos_rms_all = _rms(all_pos_errs_km)
    pos_max_all = max(all_pos_errs_km)
    vel_rms_all = _rms(all_vel_errs_km_s)
    vel_max_all = max(all_vel_errs_km_s)

    if run_ext:
        ext_summary: dict[str, Any] = {
            **ext_info,
            "status": "verified",
            "pos_rms_mm": round(_rms(ext_pos_errs_km) * 1e6, 4),
            "pos_max_mm": round(max(ext_pos_errs_km) * 1e6, 4),
            "vel_rms_mm_s": round(_rms(ext_vel_errs_km_s) * 1e6, 4),
            "vel_max_mm_s": round(max(ext_vel_errs_km_s) * 1e6, 4),
            "ok": max(ext_pos_errs_km) <= pos_tol_km and max(ext_vel_errs_km_s) <= vel_tol_km_s,
        }
    else:
        ext_summary = {
            **ext_info,
            "status": "skipped_not_installed",
            "ok": True,
        }

    return {
        "schema": "fg-vallado-sgp4-verification-v1",
        "reference": (
            "Vallado, Crawford, Hujsak & Kelso (2006), Revisiting Spacetrack Report #3, "
            "AIAA 2006-6753 (SGP4-VER.TLE / tcppver.out, WGS-72 TEME)"
        ),
        "gravity": "wgs72",
        "tolerances": {
            "pos_tol_km": pos_tol_km,
            "pos_tol_mm": round(pos_tol_km * 1e6, 3),
            "vel_tol_km_s": vel_tol_km_s,
            "vel_tol_mm_s": round(vel_tol_km_s * 1e6, 3),
        },
        "satellites_tested": [c["norad_id"] for c in VALLADO_NEAR_EARTH_TEST_VECTORS],
        "vector_count": len(all_pos_errs_km),
        "overall": {
            "pos_rms_km": round(pos_rms_all, 10),
            "pos_max_km": round(pos_max_all, 10),
            "pos_rms_mm": round(pos_rms_all * 1e6, 4),
            "pos_max_mm": round(pos_max_all * 1e6, 4),
            "vel_rms_km_s": round(vel_rms_all, 12),
            "vel_max_km_s": round(vel_max_all, 12),
            "vel_rms_mm_s": round(vel_rms_all * 1e6, 4),
            "vel_max_mm_s": round(vel_max_all * 1e6, 4),
        },
        "per_satellite": per_satellite,
        "external_sgp4_crosscheck": ext_summary,
        "passed": (
            all(s["ok"] for s in per_satellite)
            and bool(ext_summary["ok"])
        ),
    }


def run_selftest() -> dict[str, Any]:
    """Run deterministic offline orbital mechanics, Doppler, and SGP4 self-checks."""
    cat = get_builtin_catalog()
    ref_utc = dt.datetime(2026, 12, 29, 0, 0, 0, tzinfo=dt.timezone.utc)
    pred = predict_passes(
        cat,
        obs_lat=DEFAULT_OBSERVER_LAT,
        obs_lon=DEFAULT_OBSERVER_LON,
        alt_m=DEFAULT_OBSERVER_ALT_M,
        start_utc=ref_utc,
        hours=24.0,
        min_elevation_deg=5.0,
    )
    passes = pred["passes"]
    sign_ok = all(
        (p["track"][0]["doppler_hz"] > 0.0) and (p["track"][-1]["doppler_hz"] < 0.0)
        for p in passes
        if p["aos_offset_s"] > 1.0 and p["los_offset_s"] < 24.0 * 3600.0 - 1.0
    )
    sgp4_phys = verify_sgp4_physics()
    vallado_ver = verify_vallado_sgp4_vectors()
    val_sat = get_sgp4_validation_catalog()[0]
    cmp_0h = compare_propagators_for_satellite(
        val_sat,
        test_propagator="kepler_j2",
        ref_propagator="sgp4",
        tle_age_hours=0.0,
        window_hours=12.0,
    )
    sgp4_cmp_ok = cmp_0h["matched_pass_count"] >= 1 and (cmp_0h["tca_err_s"]["max_abs"] or 0.0) < 60.0

    # Verify TLE staleness classification boundaries (fresh / aging / stale) and fail-closed attribution.
    st_fresh = compute_tle_staleness(val_sat, val_sat.epoch_utc + dt.timedelta(hours=12.0), propagator="sgp4")
    st_aging = compute_tle_staleness(val_sat, val_sat.epoch_utc + dt.timedelta(hours=48.0), propagator="sgp4")
    st_stale = compute_tle_staleness(val_sat, val_sat.epoch_utc + dt.timedelta(hours=96.0), propagator="sgp4")
    staleness_ok = (
        st_fresh["status"] == "fresh"
        and st_aging["status"] == "aging"
        and st_stale["status"] == "stale"
    )

    attr_ok = False
    if passes:
        p0 = passes[0]
        tr = p0["track"]
        mid_i = max(1, len(tr) // 4)
        obs_pt = tr[mid_i]
        dt_s = max(1.0, float(tr[mid_i + 1]["t_offset_s"]) - float(tr[mid_i - 1]["t_offset_s"]))
        true_rate = (float(tr[mid_i + 1]["doppler_hz"]) - float(tr[mid_i - 1]["doppler_hz"])) / dt_s
        pos_attr = attribute_signal_to_pass(
            p0["freq_mhz"],
            obs_pt["doppler_hz"],
            obs_pt["t_utc"],
            [p0],
            rx_xtal_uncertainty_hz=1500.0,
            observed_doppler_rate_hz_s=true_rate,
        )
        terr_attr = attribute_signal_to_pass(
            p0["freq_mhz"],
            obs_pt["doppler_hz"],
            obs_pt["t_utc"],
            [p0],
            rx_xtal_uncertainty_hz=1500.0,
            observed_doppler_rate_hz_s=0.0,
        )
        single_attr = attribute_signal_to_pass(
            p0["freq_mhz"],
            obs_pt["doppler_hz"],
            obs_pt["t_utc"],
            [p0],
            rx_xtal_uncertainty_hz=100.0,
        )
        attr_ok = (
            pos_attr["attributed"] is True
            and pos_attr["confirmed"] is True
            and pos_attr["matched_pass"]["pass_id"] == p0["pass_id"]
            and terr_attr["attributed"] is False
            and terr_attr["verdict"] == "rejected_terrestrial_zero_doppler_rate"
            and single_attr["attributed"] is False
            and single_attr["confirmed"] is False
            and single_attr["attribution_status"] == "candidate_only"
        )

    return {
        "schema": "fg-sky-ephemeris-selftest-v1",
        "catalog_size": len(cat),
        "pass_count_24h": len(passes),
        "doppler_sign_convention_ok": sign_ok,
        "sgp4_physics_passed": sgp4_phys["passed"],
        "sgp4_physics_checks": sgp4_phys["checks"],
        "vallado_sgp4_passed": vallado_ver["passed"],
        "vallado_sgp4_overall": vallado_ver["overall"],
        "sgp4_0h_smoke_tca_rms_s": cmp_0h["tca_err_s"]["rms"],
        "sgp4_0h_smoke_el_rms_deg": cmp_0h["el_err_deg"]["rms"],
        "tle_staleness_guard_ok": staleness_ok,
        "signal_attribution_guard_ok": attr_ok,
        "passed": (
            len(cat) >= 6
            and len(passes) >= 6
            and sign_ok
            and sgp4_phys["passed"]
            and vallado_ver["passed"]
            and sgp4_cmp_ok
            and staleness_ok
            and attr_ok
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true", help="Run offline ephemeris & SGP4 self-test")
    parser.add_argument(
        "--validate-sgp4",
        action="store_true",
        help="Run Kepler+J2 vs clean-room SGP4 error benchmark (0h / 24h / 72h over Marseille)",
    )
    parser.add_argument(
        "--verify-vallado",
        action="store_true",
        help="Run Vallado et al. AIAA 2006-6753 near-Earth SGP4 verification vectors",
    )
    parser.add_argument("--propagator", choices=sorted(PROPAGATOR_LABELS), default="kepler_j2")
    parser.add_argument("--lat", type=float, default=DEFAULT_OBSERVER_LAT)
    parser.add_argument("--lon", type=float, default=DEFAULT_OBSERVER_LON)
    parser.add_argument("--alt-m", type=float, default=DEFAULT_OBSERVER_ALT_M)
    parser.add_argument("--hours", type=float, default=12.0)
    parser.add_argument("--min-el", type=float, default=5.0)
    parser.add_argument("--freq-mhz", type=float, default=None)
    args = parser.parse_args(argv)

    if args.selftest:
        res = run_selftest()
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 1

    if args.verify_vallado:
        res = verify_vallado_sgp4_vectors()
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 1

    if args.validate_sgp4:
        res = run_sgp4_validation_benchmark(
            obs_lat=args.lat,
            obs_lon=args.lon,
            alt_m=args.alt_m,
            min_elevation_deg=args.min_el,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["physics_verification"]["passed"] else 1

    res = predict_passes(
        obs_lat=args.lat,
        obs_lon=args.lon,
        alt_m=args.alt_m,
        hours=args.hours,
        min_elevation_deg=args.min_el,
        freq_mhz_override=args.freq_mhz,
        propagator=args.propagator,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
