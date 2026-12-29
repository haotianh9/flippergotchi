#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Original clean-room LEO Keplerian/TLE orbit propagator and Doppler predictor.

Provides offline, stdlib-only satellite orbital pass prediction, topocentric
azimuth/elevation look angles, slant range, line-of-sight range rate, and
Doppler shift curves:

    delta_f(t) = -(v_los(t) / c) * f_0

Implemented from textbook two-body Keplerian mechanics with secular J2 nodal
and apsidal precession and WGS-84 ECEF/ENU coordinate transforms. Contains zero
third-party GPL code and requires zero network access.

Usage:
    python -B analysis/sky_ephemeris.py --selftest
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

    l1_body = (
        f"1 {norad_id:05d}U {intl_designator:<8.8s} "
        f"{yy:02d}{epoch_day:012.8f} {ndot_field}  00000-0  00000-0 0  999"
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
        m_dot_j2 = 0.5 * j2_fac * math.sqrt(max(1e-12, 1.0 - e * e)) * (3.0 * cos_i * cos_i - 1.0)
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
) -> dict[str, Any]:
    """Compute topocentric Az/El, slant range, range-rate, and Doppler at ``ts_utc``."""
    t = ensure_utc(ts_utc)
    r_eci, v_eci = propagate_eci(tle, t)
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
) -> float:
    ts = t0_utc + dt.timedelta(seconds=t_epoch_s)
    return float(look_angles(tle, ts, obs_lat, obs_lon, alt_m)["el_deg"])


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
) -> float:
    """Refine AOS/LOS horizon crossing time to < 0.25 s via bisection."""
    lo, hi = t_lo, t_hi
    for _ in range(16):
        mid = 0.5 * (lo + hi)
        el_mid = _elevation_deg(tle, mid, t0_utc, obs_lat, obs_lon, alt_m)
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
) -> float:
    """Refine time of closest approach (maximum elevation) via golden-section search."""
    inv_phi = (math.sqrt(5.0) - 1.0) / 2.0
    a, b = t_aos, t_los
    c = b - inv_phi * (b - a)
    d = a + inv_phi * (b - a)
    fc = _elevation_deg(tle, c, t0_utc, obs_lat, obs_lon, alt_m)
    fd = _elevation_deg(tle, d, t0_utc, obs_lat, obs_lon, alt_m)
    for _ in range(20):
        if fc < fd:
            a = c
            c = d
            fc = fd
            d = a + inv_phi * (b - a)
            fd = _elevation_deg(tle, d, t0_utc, obs_lat, obs_lon, alt_m)
        else:
            b = d
            d = c
            fd = fc
            c = b - inv_phi * (b - a)
            fc = _elevation_deg(tle, c, t0_utc, obs_lat, obs_lon, alt_m)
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
        now_ang = look_angles(sat, t0, obs_lat, obs_lon, alt_m, freq_mhz=f0)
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
            t_tca = _find_tca(sat, t_aos, t_los, t0, obs_lat, obs_lon, alt_m)
            tca_ang = look_angles(
                sat, t0 + dt.timedelta(seconds=t_tca), obs_lat, obs_lon, alt_m, freq_mhz=f0
            )
            if tca_ang["el_deg"] < min_elevation_deg:
                return
            aos_ang = look_angles(
                sat, t0 + dt.timedelta(seconds=t_aos), obs_lat, obs_lon, alt_m, freq_mhz=f0
            )
            los_ang = look_angles(
                sat, t0 + dt.timedelta(seconds=t_los), obs_lat, obs_lon, alt_m, freq_mhz=f0
            )

            track: list[dict[str, Any]] = []
            span = t_los - t_aos
            for k in range(n_pts):
                tk = t_aos + (span * k) / (n_pts - 1)
                pt = look_angles(
                    sat, t0 + dt.timedelta(seconds=tk), obs_lat, obs_lon, alt_m, freq_mhz=f0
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
            cur_el = _elevation_deg(sat, cur_t, t0, obs_lat, obs_lon, alt_m)
            if not in_pass and cur_el >= 0.0:
                pass_aos = _bisect_crossing(
                    sat, prev_t, cur_t, 0.0, t0, obs_lat, obs_lon, alt_m, rising=True
                )
                in_pass = True
            elif in_pass and cur_el < 0.0:
                pass_los = _bisect_crossing(
                    sat, prev_t, cur_t, 0.0, t0, obs_lat, obs_lon, alt_m, rising=False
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
        "propagator": "keplerian_j2_wgs84_cleanroom",
        "offline_demo_note": (
            "Keplerian + secular J2 orbital propagator with built-in offline sample "
            "LEO catalog. Supply fresh TLEs for operational live pass tracking."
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


def run_selftest() -> dict[str, Any]:
    """Run deterministic offline orbital mechanics & Doppler self-checks."""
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
    return {
        "schema": "fg-sky-ephemeris-selftest-v1",
        "catalog_size": len(cat),
        "pass_count_24h": len(passes),
        "doppler_sign_convention_ok": sign_ok,
        "passed": (len(cat) >= 6 and len(passes) >= 6 and sign_ok),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selftest", action="store_true", help="Run offline ephemeris self-test")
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

    res = predict_passes(
        obs_lat=args.lat,
        obs_lon=args.lon,
        alt_m=args.alt_m,
        hours=args.hours,
        min_elevation_deg=args.min_el,
        freq_mhz_override=args.freq_mhz,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
