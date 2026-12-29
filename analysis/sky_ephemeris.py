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

    l1_body = (
        f"1 {norad_id:05d}U {intl_designator:<8.8s} "
        f"{yy:02d}{epoch_day:012.8f} {ndot_field}  00000-0 {bstar_field} 0  999"
    )
    if len(l1_body) != 68:
        raise ValueError(f"internal TLE line1 width mismatch: {len(l1_body)}")
    l1 = f"{l1_body}{tle_checksum(l1_body)}"

    ecc_digits = int(round(eccentricity * 1e7))
    l2_body = (
        f"2 {norad_id:05d} "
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

    sat1 = int(l1[2:7].strip())
    sat2 = int(l2[2:7].strip())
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


_SGP4_MODEL_CACHE: dict[tuple[str, str, str, bool], SGP4Model] = {}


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
    """Initialize near-Earth SGP4 coefficients from a parsed NORAD TLE."""
    grav = _resolve_sgp4_gravity(gravity)
    cache_key = (tle.line1, tle.line2, grav.name, bool(zero_bstar))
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
        "catalog": [s.to_summary_dict() for s in sats],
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
    val_sat = get_sgp4_validation_catalog()[0]
    cmp_0h = compare_propagators_for_satellite(
        val_sat,
        test_propagator="kepler_j2",
        ref_propagator="sgp4",
        tle_age_hours=0.0,
        window_hours=12.0,
    )
    sgp4_cmp_ok = cmp_0h["matched_pass_count"] >= 1 and (cmp_0h["tca_err_s"]["max_abs"] or 0.0) < 60.0
    return {
        "schema": "fg-sky-ephemeris-selftest-v1",
        "catalog_size": len(cat),
        "pass_count_24h": len(passes),
        "doppler_sign_convention_ok": sign_ok,
        "sgp4_physics_passed": sgp4_phys["passed"],
        "sgp4_physics_checks": sgp4_phys["checks"],
        "sgp4_0h_smoke_tca_rms_s": cmp_0h["tca_err_s"]["rms"],
        "sgp4_0h_smoke_el_rms_deg": cmp_0h["el_err_deg"]["rms"],
        "passed": (
            len(cat) >= 6
            and len(passes) >= 6
            and sign_ok
            and sgp4_phys["passed"]
            and sgp4_cmp_ok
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
