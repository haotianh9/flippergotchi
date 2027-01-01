#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Real orbital & transmitter catalog loader, cache, capability filter & Vallado SGP4 check (SO-05).

Clean-room pure-MITNC module supporting:
1. CelesTrak CCSDS OMM JSON (including >5-digit NORAD catalog IDs) and classic
   2-line / 3-line TLE element sets, with local disk caching (`source_url`,
   `fetched_at_utc`, `epoch_utc`, `cache_ttl_s`), rate limiting, and offline
   demo fallback.
2. SatNOGS DB JSON transmitter catalog as an independent data source joined by
   NORAD catalog ID, preserving explicit transmitter verification status (never
   assuming US 1992.5 MHz Direct-to-Cell is live in Marseille/EU without
   regional verification).
3. Hardware capability filtering against measured FlipperGotchi receiver bands:
   - ESP32-S3 SDR (`s3_sdr`, default `COM12`): 1842.0-2700.0 MHz
   - Flipper Zero CC1101 (`flipper_cc1101`, default `COM5`): 400.0-406.0 MHz
     and 435.0-438.0 MHz (strictly passive RX-only).
4. Vallado et al. (AIAA 2006-6753) standard near-Earth SGP4 verification
   vectors plus optional external `sgp4` library cross-check.

Privacy & Clean-Room Rules:
- Zero GPL code copied or imported.
- Live catalog fetches (opt-in via ``allow_network=True``) are strictly
  read-only HTTP GET requests to public catalog URLs and NEVER transmit
  observer coordinates or raw observations.

Usage:
    python -B analysis/satellite_catalog.py --selftest
    python -B analysis/satellite_catalog.py --verify-vallado
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import sky_ephemeris as sky  # noqa: E402
from sky_ephemeris import (  # noqa: E402, F401
    VALLADO_NEAR_EARTH_TEST_VECTORS,
    verify_vallado_sgp4_vectors,
)

# Public read-only catalog endpoints (opt-in only; never queried during offline tests).
DEFAULT_CELESTRAK_OMM_URL: str = (
    "https://celestrak.org/NORAD/elements/gp.php?GROUP=amateur&FORMAT=json"
)
DEFAULT_CELESTRAK_TLE_URL: str = (
    "https://celestrak.org/NORAD/elements/gp.php?GROUP=amateur&FORMAT=tle"
)
DEFAULT_SATNOGS_TRANSMITTERS_URL: str = (
    "https://db.satnogs.org/api/transmitters/?format=json"
)

DEFAULT_ORBITAL_CACHE_TTL_S: int = 21_600  # 6 h (respects CelesTrak >=2 h polling guidance)
DEFAULT_TRANSMITTER_CACHE_TTL_S: int = 86_400  # 24 h
MIN_LIVE_REQUEST_INTERVAL_S: float = 2.0
DEFAULT_OBSERVER_REGION: str = "EU_Marseille"

# Forbidden query keys so live catalog fetches can never leak observer state.
_FORBIDDEN_URL_PARAM_KEYS: frozenset[str] = frozenset({
    "lat",
    "lon",
    "lng",
    "alt",
    "latitude",
    "longitude",
    "obs_lat",
    "obs_lon",
    "observer",
    "gps",
    "location",
    "iq",
    "burst",
    "observation",
    "upload",
})

# US PCS G-block Direct-to-Cell frequency span (1990-1995 MHz, centered 1992.5 MHz).
US_PCS_G_D2C_LOW_MHZ: float = 1990.0
US_PCS_G_D2C_HIGH_MHZ: float = 1995.0

_LAST_FETCH_MONO_BY_HOST: dict[str, float] = {}


# =====================================================================
# Hardware Receiver Capabilities
# =====================================================================


@dataclass(frozen=True)
class ReceiverBandCapability:
    """Measured RX-only frequency capability for a FlipperGotchi receiver."""

    capability_id: str
    receiver_id: str
    label: str
    port_default: str
    freq_min_mhz: float
    freq_max_mhz: float
    rx_only: bool = True
    supports_iq: bool = True
    sample_rate_msps: float | None = 16.0
    notes: str = ""

    def contains_freq_mhz(self, freq_mhz: float) -> bool:
        return self.freq_min_mhz <= freq_mhz <= self.freq_max_mhz

    def overlaps_range_mhz(self, low_mhz: float, high_mhz: float) -> bool:
        lo = min(low_mhz, high_mhz)
        hi = max(low_mhz, high_mhz)
        return hi >= self.freq_min_mhz and lo <= self.freq_max_mhz

    def to_dict(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "receiver_id": self.receiver_id,
            "label": self.label,
            "port_default": self.port_default,
            "freq_min_mhz": self.freq_min_mhz,
            "freq_max_mhz": self.freq_max_mhz,
            "rx_only": self.rx_only,
            "supports_iq": self.supports_iq,
            "sample_rate_msps": self.sample_rate_msps,
            "notes": self.notes,
        }


HARDWARE_CAPABILITY_BANDS: tuple[ReceiverBandCapability, ...] = (
    ReceiverBandCapability(
        capability_id="s3_sdr_1842_2700",
        receiver_id="s3_sdr",
        label="ESP32-S3 Raw IQ8 SDR (1842-2700 MHz)",
        port_default="COM12",
        freq_min_mhz=1842.0,
        freq_max_mhz=2700.0,
        rx_only=True,
        supports_iq=True,
        sample_rate_msps=16.0,
        notes="Measured S3 RF front-end tuning span; supports discontinuous IQ8 bursts up to 16,380 samples.",
    ),
    ReceiverBandCapability(
        capability_id="flipper_cc1101_400_406",
        receiver_id="flipper_cc1101",
        label="Flipper Zero CC1101 Sub-GHz (400-406 MHz)",
        port_default="COM5",
        freq_min_mhz=400.0,
        freq_max_mhz=406.0,
        rx_only=True,
        supports_iq=False,
        sample_rate_msps=None,
        notes="Passive Sub-GHz RX-only band (radiosonde / 400 MHz telemetry); RSSI/narrowband only.",
    ),
    ReceiverBandCapability(
        capability_id="flipper_cc1101_435_438",
        receiver_id="flipper_cc1101",
        label="Flipper Zero CC1101 Sub-GHz (435-438 MHz)",
        port_default="COM5",
        freq_min_mhz=435.0,
        freq_max_mhz=438.0,
        rx_only=True,
        supports_iq=False,
        sample_rate_msps=None,
        notes="Passive Sub-GHz RX-only amateur satellite 70cm band; RSSI/narrowband only.",
    ),
)


# =====================================================================
# SatNOGS Transmitter Catalog Data Model
# =====================================================================


@dataclass(frozen=True)
class TransmitterRecord:
    """Normalized SatNOGS DB transmitter record linked by NORAD catalog ID."""

    uuid: str
    norad_cat_id: int
    description: str
    downlink_low: float | None
    downlink_high: float | None
    mode: str
    baud: float | None
    alive: bool
    status: str
    verification_status: str
    uplink_low: float | None = None
    uplink_high: float | None = None
    verified_regions: tuple[str, ...] = ()
    service: str = "Unknown"
    citation: str = ""
    tx_type: str = "Transmitter"
    unconfirmed: bool = False
    iaru_coordination: str = "N/A"
    updated_utc: str = ""
    frequency_violation: bool = False

    @property
    def downlink_center_hz(self) -> float | None:
        if self.downlink_low is not None and self.downlink_high is not None:
            return 0.5 * (self.downlink_low + self.downlink_high)
        if self.downlink_low is not None:
            return self.downlink_low
        if self.downlink_high is not None:
            return self.downlink_high
        return None

    @property
    def downlink_center_mhz(self) -> float | None:
        c = self.downlink_center_hz
        return (c / 1_000_000.0) if c is not None else None

    @property
    def downlink_bw_hz(self) -> float:
        if self.downlink_low is not None and self.downlink_high is not None:
            return abs(self.downlink_high - self.downlink_low)
        return 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "uuid": self.uuid,
            "norad_cat_id": self.norad_cat_id,
            "description": self.description,
            "downlink_low": self.downlink_low,
            "downlink_high": self.downlink_high,
            "downlink_center_mhz": (
                round(self.downlink_center_mhz, 6) if self.downlink_center_mhz is not None else None
            ),
            "uplink_low": self.uplink_low,
            "uplink_high": self.uplink_high,
            "mode": self.mode,
            "baud": self.baud,
            "alive": self.alive,
            "status": self.status,
            "verification_status": self.verification_status,
            "verified_regions": list(self.verified_regions),
            "service": self.service,
            "citation": self.citation,
            "tx_type": self.tx_type,
            "unconfirmed": self.unconfirmed,
            "iaru_coordination": self.iaru_coordination,
            "updated_utc": self.updated_utc,
            "frequency_violation": self.frequency_violation,
        }


@dataclass(frozen=True)
class SatelliteTarget:
    """Orbital element joined with zero or more SatNOGS transmitter records."""

    element: sky.TLEElement
    transmitters: tuple[TransmitterRecord, ...]

    @property
    def norad_id(self) -> int:
        return self.element.norad_id

    @property
    def name(self) -> str:
        return self.element.name

    def to_dict(self) -> dict[str, Any]:
        return {
            "norad_id": self.element.norad_id,
            "name": self.element.name,
            "element": self.element.to_summary_dict(),
            "transmitter_count": len(self.transmitters),
            "transmitters": [tx.to_dict() for tx in self.transmitters],
        }


def _optional_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    f = float(val)
    return f if math.isfinite(f) else None


def _normalize_verification_status(
    *,
    raw_status: Any,
    alive: bool,
    status: str,
    downlink_mhz: float | None,
    verified_regions: Sequence[str],
) -> str:
    """Normalize transmitter verification status conservatively (fail-closed on unverified)."""
    st_low = str(status or "unknown").strip().lower()
    if not alive or st_low in ("inactive", "invalid", "decayed", "retired", "dead"):
        return "inactive"

    explicit = str(raw_status or "").strip().lower()
    if explicit:
        return explicit

    if downlink_mhz is not None and US_PCS_G_D2C_LOW_MHZ <= downlink_mhz <= US_PCS_G_D2C_HIGH_MHZ:
        if not verified_regions:
            return "unverified_regional_d2c"

    if alive and st_low == "active":
        return "catalog_active_unverified"
    return "unverified"


def parse_satnogs_transmitter_record(record: dict[str, Any]) -> TransmitterRecord:
    """Parse a single SatNOGS DB JSON transmitter object into ``TransmitterRecord``."""
    if not isinstance(record, dict):
        raise ValueError("SatNOGS transmitter record must be a JSON object")
    raw_norad = record.get("norad_cat_id")
    if raw_norad is None:
        raise ValueError("SatNOGS transmitter record missing norad_cat_id")
    norad_id = int(raw_norad)
    if norad_id <= 0:
        raise ValueError(f"invalid norad_cat_id: {norad_id}")

    dl_low = _optional_float(record.get("downlink_low"))
    dl_high = _optional_float(record.get("downlink_high"))
    ul_low = _optional_float(record.get("uplink_low"))
    ul_high = _optional_float(record.get("uplink_high"))
    baud = _optional_float(record.get("baud"))

    alive = bool(record.get("alive", False))
    status = str(record.get("status") or ("active" if alive else "inactive")).strip().lower()
    mode = str(record.get("mode") or "UNKNOWN").strip()
    desc = str(record.get("description") or f"TX-{norad_id}").strip()
    uuid = str(record.get("uuid") or f"tx-{norad_id}-{int(dl_low or 0)}").strip()
    service = str(record.get("service") or "Unknown").strip()
    citation = str(record.get("citation") or "").strip()

    raw_regions = record.get("verified_regions")
    if isinstance(raw_regions, str):
        regions = tuple(r.strip() for r in raw_regions.split(",") if r.strip())
    elif isinstance(raw_regions, Sequence):
        regions = tuple(str(r).strip() for r in raw_regions if str(r).strip())
    else:
        regions = ()

    dl_center_mhz: float | None = None
    if dl_low is not None and dl_high is not None:
        dl_center_mhz = 0.5 * (dl_low + dl_high) / 1e6
    elif dl_low is not None:
        dl_center_mhz = dl_low / 1e6
    elif dl_high is not None:
        dl_center_mhz = dl_high / 1e6

    ver_status = _normalize_verification_status(
        raw_status=record.get("verification_status"),
        alive=alive,
        status=status,
        downlink_mhz=dl_center_mhz,
        verified_regions=regions,
    )
    return TransmitterRecord(
        uuid=uuid,
        norad_cat_id=norad_id,
        description=desc,
        downlink_low=dl_low,
        downlink_high=dl_high,
        mode=mode,
        baud=baud,
        alive=alive,
        status=status,
        verification_status=ver_status,
        uplink_low=ul_low,
        uplink_high=ul_high,
        verified_regions=regions,
        service=service,
        citation=citation,
        tx_type=str(record.get("type") or "Transmitter").strip(),
        unconfirmed=bool(record.get("unconfirmed", False)),
        iaru_coordination=str(record.get("iaru_coordination") or "N/A").strip(),
        updated_utc=str(record.get("updated") or "").strip(),
        frequency_violation=bool(record.get("frequency_violation", False)),
    )


def parse_satnogs_transmitters(
    payload: str | bytes | Sequence[dict[str, Any]] | dict[str, Any],
) -> list[TransmitterRecord]:
    """Parse a SatNOGS DB JSON array (or object wrapping ``results``/``transmitters``)."""
    if isinstance(payload, (bytes, bytearray)):
        data = json.loads(payload.decode("utf-8"))
    elif isinstance(payload, str):
        data = json.loads(payload)
    else:
        data = payload

    if isinstance(data, dict):
        if isinstance(data.get("transmitters"), list):
            items = data["transmitters"]
        elif isinstance(data.get("results"), list):
            items = data["results"]
        else:
            items = [data]
    elif isinstance(data, Sequence):
        items = list(data)
    else:
        raise ValueError("SatNOGS payload must be a JSON array or object")

    out: list[TransmitterRecord] = []
    for rec in items:
        if not isinstance(rec, dict) or rec.get("norad_cat_id") is None:
            continue
        out.append(parse_satnogs_transmitter_record(rec))
    return out


def assess_transmitter_verification(
    tx: TransmitterRecord,
    *,
    observer_region: str = DEFAULT_OBSERVER_REGION,
) -> dict[str, Any]:
    """Evaluate explicit live-emission verification for ``tx`` at ``observer_region``.

    Never assumes US 1992.5 MHz (1990-1995 MHz PCS G-block) Direct-to-Cell is
    live in Marseille/EU without explicit regional transmitter verification.
    """
    region_norm = str(observer_region or DEFAULT_OBSERVER_REGION).strip().upper()
    ver_low = tx.verification_status.strip().lower()
    st_low = tx.status.strip().lower()
    dl_mhz = tx.downlink_center_mhz
    regions_upper = {r.upper() for r in tx.verified_regions}
    warnings: list[str] = []

    if not tx.alive or st_low != "active" or ver_low in ("inactive", "invalid", "decayed"):
        return {
            "verification_status": "inactive",
            "verified_live_for_observer": False,
            "observer_region": observer_region,
            "warnings": ["Transmitter marked inactive or not alive in catalog."],
            "reason": "transmitter_inactive",
        }

    is_us_pcs_g = dl_mhz is not None and (US_PCS_G_D2C_LOW_MHZ <= dl_mhz <= US_PCS_G_D2C_HIGH_MHZ)
    region_matched = (
        "GLOBAL" in regions_upper
        or region_norm in regions_upper
        or any(tok in regions_upper for tok in region_norm.split("_") if len(tok) >= 2)
    )

    if is_us_pcs_g:
        # Never assume 1992.5 MHz PCS G-block D2C is active in EU/Marseille!
        if ver_low == "verified" and region_matched and "US_ONLY" not in regions_upper:
            return {
                "verification_status": "verified",
                "verified_live_for_observer": True,
                "observer_region": observer_region,
                "warnings": [],
                "reason": "explicitly_verified_for_region",
            }
        warnings.append(
            f"US PCS-G Direct-to-Cell ({dl_mhz:.3f} MHz) is NOT assumed live in {observer_region} "
            "without explicit regional transmitter verification."
        )
        return {
            "verification_status": "unverified_in_region",
            "verified_live_for_observer": False,
            "observer_region": observer_region,
            "warnings": warnings,
            "reason": "us_d2c_unverified_in_observer_region",
        }

    if ver_low == "verified":
        if regions_upper and not region_matched:
            warnings.append(
                f"Transmitter verified only for {sorted(regions_upper)}, not {observer_region}."
            )
            return {
                "verification_status": "unverified_in_region",
                "verified_live_for_observer": False,
                "observer_region": observer_region,
                "warnings": warnings,
                "reason": "verified_for_other_region_only",
            }
        return {
            "verification_status": "verified",
            "verified_live_for_observer": True,
            "observer_region": observer_region,
            "warnings": [],
            "reason": "explicitly_verified",
        }

    warnings.append(
        f"Transmitter status is {tx.verification_status!r}; treat any absence of RF energy as "
        "consistent with unverified/inactive downlink unless independently confirmed."
    )
    return {
        "verification_status": tx.verification_status,
        "verified_live_for_observer": False,
        "observer_region": observer_region,
        "warnings": warnings,
        "reason": "explicit_verification_required",
    }


# =====================================================================
# Privacy-Safe URL Validation & Local Disk Cache
# =====================================================================


def validate_public_catalog_url(url: str) -> str:
    """Validate that a live catalog fetch URL is read-only public and leaks no observer data."""
    parsed = urllib.parse.urlsplit(str(url).strip())
    if parsed.scheme not in ("https", "http"):
        raise ValueError(f"unsupported catalog URL scheme: {parsed.scheme!r}")
    if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError(f"non-HTTPS catalog URL rejected for remote host: {parsed.hostname!r}")
    if not parsed.netloc:
        raise ValueError(f"catalog URL missing host: {url!r}")
    if parsed.username or parsed.password:
        raise ValueError("credentials in catalog URL are forbidden")

    q_params = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    for k in q_params:
        k_low = k.strip().lower()
        if k_low in _FORBIDDEN_URL_PARAM_KEYS:
            raise ValueError(
                f"privacy guard: catalog URL must not carry observer/observation parameter {k!r}"
            )
    return url


def _cache_file_paths(cache_dir: Path, source_url: str, ext: str) -> tuple[Path, Path]:
    digest = hashlib.sha256(source_url.encode("utf-8")).hexdigest()[:16]
    data_path = cache_dir / f"catalog_{digest}.{ext}"
    meta_path = cache_dir / f"catalog_{digest}.meta.json"
    return data_path, meta_path


def _read_cache_meta(meta_path: Path) -> dict[str, Any] | None:
    if not meta_path.is_file():
        return None
    try:
        doc = json.loads(meta_path.read_text(encoding="utf-8"))
        return doc if isinstance(doc, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _compute_catalog_epoch_summary(elements: Sequence[sky.TLEElement]) -> dict[str, str | None]:
    if not elements:
        return {"epoch_utc": None, "epoch_min_utc": None, "epoch_max_utc": None}
    epochs = sorted(el.epoch_utc for el in elements)
    med = epochs[len(epochs) // 2]
    return {
        "epoch_utc": med.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "epoch_min_utc": epochs[0].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "epoch_max_utc": epochs[-1].strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _http_get_public_text(
    url: str,
    *,
    timeout_s: float = 15.0,
    min_interval_s: float = MIN_LIVE_REQUEST_INTERVAL_S,
    user_agent: str = "FlipperGotchi-SpaceObservatory/1.0 (read-only-catalog-cache)",
) -> str:
    """Rate-limited, read-only HTTP GET for public orbital/transmitter catalogs."""
    safe_url = validate_public_catalog_url(url)
    host = urllib.parse.urlsplit(safe_url).hostname or ""
    now_m = time.monotonic()
    last_m = _LAST_FETCH_MONO_BY_HOST.get(host)
    if last_m is not None and min_interval_s > 0.0:
        wait_s = min_interval_s - (now_m - last_m)
        if wait_s > 0.0:
            time.sleep(min(wait_s, 10.0))

    req = urllib.request.Request(
        safe_url,
        method="GET",
        headers={"User-Agent": user_agent, "Accept": "application/json, text/plain;q=0.9"},
    )
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        raw = resp.read()
    _LAST_FETCH_MONO_BY_HOST[host] = time.monotonic()
    return raw.decode("utf-8", errors="replace")


def write_catalog_cache(
    cache_dir: str | Path,
    *,
    source_url: str,
    raw_text: str,
    ext: str,
    source_format: str,
    cache_ttl_s: int,
    epoch_utc: str | None = None,
    fetched_at_utc: dt.datetime | None = None,
    record_count: int = 0,
) -> dict[str, Any]:
    """Persist catalog text and provenance metadata to local disk cache."""
    cdir = Path(cache_dir)
    cdir.mkdir(parents=True, exist_ok=True)
    data_path, meta_path = _cache_file_paths(cdir, source_url, ext)
    fetched = sky.ensure_utc(fetched_at_utc)
    fetched_iso = fetched.strftime("%Y-%m-%dT%H:%M:%SZ")
    meta = {
        "schema": "fg-sat-catalog-cache-v1",
        "source_url": source_url,
        "source_format": source_format,
        "fetched_at_utc": fetched_iso,
        "epoch_utc": epoch_utc,
        "cache_ttl_s": int(cache_ttl_s),
        "record_count": int(record_count),
        "sha256": hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
        "data_file": data_path.name,
    }
    data_path.write_text(raw_text, encoding="utf-8")
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return meta


# =====================================================================
# Offline Demo Orbital (OMM JSON) & Transmitter (SatNOGS JSON) Catalogs
# =====================================================================


def get_offline_demo_omm_records(
    *,
    ref_utc: dt.datetime | None = None,
) -> list[dict[str, Any]]:
    """Return built-in offline OMM JSON records covering CC1101, S3 SDR, >5-digit NORAD & out-of-band."""
    ref = sky.ensure_utc(ref_utc) if ref_utc is not None else dt.datetime(
        2026, 12, 26, 12, 0, 0, tzinfo=dt.timezone.utc
    )
    epoch_iso = ref.strftime("%Y-%m-%dT%H:%M:%S.000000")
    return [
        {
            "OBJECT_NAME": "SO-50 (SAUDISAT 1C)",
            "OBJECT_ID": "2002-058C",
            "EPOCH": epoch_iso,
            "MEAN_MOTION": 14.78920000,
            "ECCENTRICITY": 0.0052000,
            "INCLINATION": 64.5600,
            "RA_OF_ASC_NODE": 232.1000,
            "ARG_OF_PERICENTER": 45.2000,
            "MEAN_ANOMALY": 315.4000,
            "EPHEMERIS_TYPE": 0,
            "CLASSIFICATION_TYPE": "U",
            "NORAD_CAT_ID": 27607,
            "ELEMENT_SET_NO": 999,
            "REV_AT_EPOCH": 88420,
            "BSTAR": 0.00012,
            "MEAN_MOTION_DOT": 0.00000340,
            "MEAN_MOTION_DDOT": 0.0,
        },
        {
            "OBJECT_NAME": "ISS (ZARYA)",
            "OBJECT_ID": "1998-067A",
            "EPOCH": epoch_iso,
            "MEAN_MOTION": 15.49560000,
            "ECCENTRICITY": 0.0006200,
            "INCLINATION": 51.6416,
            "RA_OF_ASC_NODE": 118.4000,
            "ARG_OF_PERICENTER": 210.5000,
            "MEAN_ANOMALY": 149.6000,
            "EPHEMERIS_TYPE": 0,
            "CLASSIFICATION_TYPE": "U",
            "NORAD_CAT_ID": 25544,
            "ELEMENT_SET_NO": 999,
            "REV_AT_EPOCH": 54310,
            "BSTAR": 0.00018,
            "MEAN_MOTION_DOT": 0.00004500,
            "MEAN_MOTION_DDOT": 0.0,
        },
        {
            "OBJECT_NAME": "UHF-BEACON-401 (Demo 400 MHz)",
            "OBJECT_ID": "2024-112B",
            "EPOCH": epoch_iso,
            "MEAN_MOTION": 15.14200000,
            "ECCENTRICITY": 0.0011000,
            "INCLINATION": 97.4500,
            "RA_OF_ASC_NODE": 75.2000,
            "ARG_OF_PERICENTER": 100.0000,
            "MEAN_ANOMALY": 260.0000,
            "EPHEMERIS_TYPE": 0,
            "CLASSIFICATION_TYPE": "U",
            "NORAD_CAT_ID": 60112,
            "ELEMENT_SET_NO": 999,
            "REV_AT_EPOCH": 11200,
            "BSTAR": 0.00009,
            "MEAN_MOTION_DOT": 0.00000400,
            "MEAN_MOTION_DDOT": 0.0,
        },
        {
            "OBJECT_NAME": "SBAND-CUBESAT-2265 (Alpha-5 >5-digit Demo)",
            "OBJECT_ID": "2026-201A",
            "EPOCH": epoch_iso,
            "MEAN_MOTION": 15.18500000,
            "ECCENTRICITY": 0.0008000,
            "INCLINATION": 97.5200,
            "RA_OF_ASC_NODE": 142.3000,
            "ARG_OF_PERICENTER": 88.0000,
            "MEAN_ANOMALY": 272.0000,
            "EPHEMERIS_TYPE": 0,
            "CLASSIFICATION_TYPE": "U",
            "NORAD_CAT_ID": 270001,
            "ELEMENT_SET_NO": 999,
            "REV_AT_EPOCH": 4200,
            "BSTAR": 0.00015,
            "MEAN_MOTION_DOT": 0.00001200,
            "MEAN_MOTION_DDOT": 0.0,
        },
        {
            "OBJECT_NAME": "AMATEUR-SBAND-2401 (Demo 2.4 GHz)",
            "OBJECT_ID": "2025-088C",
            "EPOCH": epoch_iso,
            "MEAN_MOTION": 14.92000000,
            "ECCENTRICITY": 0.0012500,
            "INCLINATION": 68.2000,
            "RA_OF_ASC_NODE": 205.5000,
            "ARG_OF_PERICENTER": 130.0000,
            "MEAN_ANOMALY": 230.0000,
            "EPHEMERIS_TYPE": 0,
            "CLASSIFICATION_TYPE": "U",
            "NORAD_CAT_ID": 63880,
            "ELEMENT_SET_NO": 999,
            "REV_AT_EPOCH": 7100,
            "BSTAR": 0.00011,
            "MEAN_MOTION_DOT": 0.00000800,
            "MEAN_MOTION_DDOT": 0.0,
        },
        {
            "OBJECT_NAME": "LEO-D2C-US-DEMO (1992.5 MHz Unverified EU)",
            "OBJECT_ID": "2026-054A",
            "EPOCH": epoch_iso,
            "MEAN_MOTION": 15.08800000,
            "ECCENTRICITY": 0.0001800,
            "INCLINATION": 53.2000,
            "RA_OF_ASC_NODE": 84.5000,
            "ARG_OF_PERICENTER": 90.0000,
            "MEAN_ANOMALY": 270.0000,
            "EPHEMERIS_TYPE": 0,
            "CLASSIFICATION_TYPE": "U",
            "NORAD_CAT_ID": 99540,
            "ELEMENT_SET_NO": 999,
            "REV_AT_EPOCH": 12000,
            "BSTAR": 0.00025,
            "MEAN_MOTION_DOT": 0.00002500,
            "MEAN_MOTION_DDOT": 0.0,
        },
        {
            "OBJECT_NAME": "NOAA-19 (VHF Out-of-Band Control)",
            "OBJECT_ID": "2009-005A",
            "EPOCH": epoch_iso,
            "MEAN_MOTION": 14.12480000,
            "ECCENTRICITY": 0.0014200,
            "INCLINATION": 98.7200,
            "RA_OF_ASC_NODE": 48.2500,
            "ARG_OF_PERICENTER": 122.4000,
            "MEAN_ANOMALY": 237.8000,
            "EPHEMERIS_TYPE": 0,
            "CLASSIFICATION_TYPE": "U",
            "NORAD_CAT_ID": 33591,
            "ELEMENT_SET_NO": 999,
            "REV_AT_EPOCH": 92140,
            "BSTAR": 0.000055,
            "MEAN_MOTION_DOT": 0.00000120,
            "MEAN_MOTION_DDOT": 0.0,
        },
    ]


def get_offline_demo_satnogs_records() -> list[dict[str, Any]]:
    """Return built-in offline SatNOGS-format transmitter catalog records."""
    return [
        {
            "uuid": "demo-tx-so50-436795",
            "norad_cat_id": 27607,
            "description": "SO-50 70cm FM Voice Downlink",
            "alive": True,
            "status": "active",
            "downlink_low": 436_795_000,
            "downlink_high": 436_795_000,
            "uplink_low": 145_850_000,
            "uplink_high": 145_850_000,
            "mode": "FM",
            "baud": None,
            "service": "Amateur",
            "verification_status": "verified",
            "verified_regions": ["GLOBAL"],
            "citation": "Offline demo amateur UHF reference",
        },
        {
            "uuid": "demo-tx-iss-437800",
            "norad_cat_id": 25544,
            "description": "ISS Cross-Band Repeater 70cm Downlink",
            "alive": True,
            "status": "active",
            "downlink_low": 437_800_000,
            "downlink_high": 437_800_000,
            "uplink_low": 145_990_000,
            "uplink_high": 145_990_000,
            "mode": "FM",
            "baud": None,
            "service": "Amateur",
            "verification_status": "verified",
            "verified_regions": ["GLOBAL"],
            "citation": "Offline demo ARISS reference",
        },
        {
            "uuid": "demo-tx-iss-145800",
            "norad_cat_id": 25544,
            "description": "ISS 2m VHF FM Downlink (out of Flipper/S3 bands)",
            "alive": True,
            "status": "active",
            "downlink_low": 145_800_000,
            "downlink_high": 145_800_000,
            "mode": "FM",
            "baud": None,
            "service": "Amateur",
            "verification_status": "verified",
            "verified_regions": ["GLOBAL"],
            "citation": "Out-of-band hardware filter control",
        },
        {
            "uuid": "demo-tx-uhf-401500",
            "norad_cat_id": 60112,
            "description": "401.5 MHz LEO Telemetry Beacon",
            "alive": True,
            "status": "active",
            "downlink_low": 401_500_000,
            "downlink_high": 401_520_000,
            "mode": "GMSK",
            "baud": 9600.0,
            "service": "Space Operation",
            "verification_status": "verified",
            "verified_regions": ["GLOBAL"],
            "citation": "Offline demo 400-406 MHz band target",
        },
        {
            "uuid": "demo-tx-sband-2265",
            "norad_cat_id": 270001,
            "description": "S-Band CubeSat 2265 MHz High-Rate Downlink",
            "alive": True,
            "status": "active",
            "downlink_low": 2_264_500_000,
            "downlink_high": 2_265_500_000,
            "mode": "BPSK",
            "baud": 100000.0,
            "service": "Earth Exploration",
            "verification_status": "verified",
            "verified_regions": ["GLOBAL"],
            "citation": "Offline demo S-band S3 SDR target (>5-digit NORAD ID)",
        },
        {
            "uuid": "demo-tx-sband-2401",
            "norad_cat_id": 63880,
            "description": "Amateur S-Band 2401.5 MHz Telemetry Downlink",
            "alive": True,
            "status": "active",
            "downlink_low": 2_401_450_000,
            "downlink_high": 2_401_550_000,
            "mode": "BPSK",
            "baud": 19200.0,
            "service": "Amateur",
            "verification_status": "verified",
            "verified_regions": ["GLOBAL"],
            "citation": "Offline demo 2.4 GHz amateur satellite target",
        },
        {
            "uuid": "demo-tx-d2c-19925",
            "norad_cat_id": 99540,
            "description": "US PCS-G Direct-to-Cell 1992.5 MHz (NOT verified live in Marseille/EU)",
            "alive": True,
            "status": "active",
            "downlink_low": 1_990_000_000,
            "downlink_high": 1_995_000_000,
            "mode": "OFDM",
            "baud": None,
            "service": "Mobile Satellite",
            "verification_status": "unverified_in_region",
            "verified_regions": ["US_ONLY"],
            "citation": "US PCS G-block; never assumed live in Marseille without explicit EU verification",
        },
        {
            "uuid": "demo-tx-noaa19-137100",
            "norad_cat_id": 33591,
            "description": "NOAA-19 VHF APT 137.1 MHz (out of S3/CC1101 hardware bands)",
            "alive": True,
            "status": "active",
            "downlink_low": 137_100_000,
            "downlink_high": 137_140_000,
            "mode": "APT",
            "baud": None,
            "service": "Meteorological",
            "verification_status": "verified",
            "verified_regions": ["GLOBAL"],
            "citation": "Out-of-band hardware filter control",
        },
    ]


def get_offline_demo_orbital_catalog(
    *,
    ref_utc: dt.datetime | None = None,
) -> list[sky.TLEElement]:
    return sky.parse_omm_json(get_offline_demo_omm_records(ref_utc=ref_utc), band_label="Offline Demo OMM")


def get_offline_demo_transmitters() -> list[TransmitterRecord]:
    return parse_satnogs_transmitters(get_offline_demo_satnogs_records())


# =====================================================================
# Cached Orbital & Transmitter Loaders (OMM JSON, TLE, SatNOGS DB JSON)
# =====================================================================


def load_orbital_catalog(
    *,
    omm_file: str | Path | None = None,
    tle_file: str | Path | None = None,
    source_url: str | None = None,
    source_format: str = "omm_json",
    cache_dir: str | Path | None = None,
    cache_ttl_s: int = DEFAULT_ORBITAL_CACHE_TTL_S,
    allow_network: bool = False,
    force_refresh: bool = False,
    ref_utc: dt.datetime | None = None,
    fetcher: Any = None,
) -> dict[str, Any]:
    """Load orbital elements from local file, cached CelesTrak OMM/TLE, or offline demo fallback."""
    now_utc = sky.ensure_utc(ref_utc)
    fmt = str(source_format or "omm_json").strip().lower()
    if fmt not in ("omm_json", "tle"):
        raise ValueError(f"unsupported orbital source_format {source_format!r}; expected 'omm_json' or 'tle'")

    if omm_file is not None:
        p = Path(omm_file)
        raw = p.read_text(encoding="utf-8")
        elements = sky.parse_omm_json(raw, band_label="Local OMM JSON")
        ep = _compute_catalog_epoch_summary(elements)
        return {
            "elements": elements,
            "metadata": {
                "source_kind": "local_file",
                "source_url": str(p),
                "source_format": "omm_json",
                "fetched_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "epoch_utc": ep["epoch_utc"],
                "epoch_min_utc": ep["epoch_min_utc"],
                "epoch_max_utc": ep["epoch_max_utc"],
                "cache_ttl_s": int(cache_ttl_s),
                "cache_hit": False,
                "record_count": len(elements),
            },
        }

    if tle_file is not None:
        p = Path(tle_file)
        raw = p.read_text(encoding="utf-8")
        elements = sky.parse_tle_text(raw, band_label="Local TLE")
        ep = _compute_catalog_epoch_summary(elements)
        return {
            "elements": elements,
            "metadata": {
                "source_kind": "local_file",
                "source_url": str(p),
                "source_format": "tle",
                "fetched_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "epoch_utc": ep["epoch_utc"],
                "epoch_min_utc": ep["epoch_min_utc"],
                "epoch_max_utc": ep["epoch_max_utc"],
                "cache_ttl_s": int(cache_ttl_s),
                "cache_hit": False,
                "record_count": len(elements),
            },
        }

    eff_url = source_url or (DEFAULT_CELESTRAK_OMM_URL if fmt == "omm_json" else DEFAULT_CELESTRAK_TLE_URL)
    ext = "json" if fmt == "omm_json" else "tle"
    cdir = Path(cache_dir) if cache_dir is not None else None

    # 1. Check local disk cache first (always respect cache TTL).
    stale_fallback: tuple[list[sky.TLEElement], dict[str, Any]] | None = None
    if cdir is not None:
        data_p, meta_p = _cache_file_paths(cdir, eff_url, ext)
        meta = _read_cache_meta(meta_p)
        if data_p.is_file() and meta is not None:
            raw_cached = data_p.read_text(encoding="utf-8")
            elems_cached = (
                sky.parse_omm_json(raw_cached, band_label="Cached OMM JSON")
                if fmt == "omm_json"
                else sky.parse_tle_text(raw_cached, band_label="Cached TLE")
            )
            fetched_dt = sky._parse_utc_timestamp(meta.get("fetched_at_utc"))
            age_s = abs((now_utc - fetched_dt).total_seconds())
            ep = _compute_catalog_epoch_summary(elems_cached)
            meta_out = {
                "source_kind": "disk_cache",
                "source_url": str(meta.get("source_url") or eff_url),
                "source_format": fmt,
                "fetched_at_utc": fetched_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "epoch_utc": meta.get("epoch_utc") or ep["epoch_utc"],
                "epoch_min_utc": ep["epoch_min_utc"],
                "epoch_max_utc": ep["epoch_max_utc"],
                "cache_ttl_s": int(meta.get("cache_ttl_s", cache_ttl_s)),
                "cache_age_s": round(age_s, 1),
                "cache_hit": True,
                "cache_expired": age_s > float(cache_ttl_s),
                "record_count": len(elems_cached),
            }
            if not force_refresh and age_s <= float(cache_ttl_s):
                return {"elements": elems_cached, "metadata": meta_out}
            stale_fallback = (elems_cached, meta_out)

    # 2. Opt-in live fetch (read-only public GET; never leaks observer coordinates).
    if allow_network:
        validate_public_catalog_url(eff_url)
        fetch_fn = fetcher if fetcher is not None else _http_get_public_text
        try:
            raw_live = fetch_fn(eff_url)
            elements = (
                sky.parse_omm_json(raw_live, band_label="Live CelesTrak OMM")
                if fmt == "omm_json"
                else sky.parse_tle_text(raw_live, band_label="Live CelesTrak TLE")
            )
            ep = _compute_catalog_epoch_summary(elements)
            if cdir is not None:
                write_catalog_cache(
                    cdir,
                    source_url=eff_url,
                    raw_text=raw_live,
                    ext=ext,
                    source_format=fmt,
                    cache_ttl_s=cache_ttl_s,
                    epoch_utc=ep["epoch_utc"],
                    fetched_at_utc=now_utc,
                    record_count=len(elements),
                )
            return {
                "elements": elements,
                "metadata": {
                    "source_kind": "live_fetch",
                    "source_url": eff_url,
                    "source_format": fmt,
                    "fetched_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "epoch_utc": ep["epoch_utc"],
                    "epoch_min_utc": ep["epoch_min_utc"],
                    "epoch_max_utc": ep["epoch_max_utc"],
                    "cache_ttl_s": int(cache_ttl_s),
                    "cache_hit": False,
                    "record_count": len(elements),
                },
            }
        except Exception as exc:
            if stale_fallback is not None:
                elems_s, meta_s = stale_fallback
                meta_s["fallback_reason"] = f"live_fetch_failed:{type(exc).__name__}"
                return {"elements": elems_s, "metadata": meta_s}
            demo_elems = get_offline_demo_orbital_catalog(ref_utc=ref_utc)
            ep = _compute_catalog_epoch_summary(demo_elems)
            return {
                "elements": demo_elems,
                "metadata": {
                    "source_kind": "offline_demo_fallback",
                    "source_url": "offline://demo_omm_catalog",
                    "source_format": "omm_json",
                    "fetched_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "epoch_utc": ep["epoch_utc"],
                    "epoch_min_utc": ep["epoch_min_utc"],
                    "epoch_max_utc": ep["epoch_max_utc"],
                    "cache_ttl_s": int(cache_ttl_s),
                    "cache_hit": False,
                    "fallback_reason": f"live_fetch_failed:{type(exc).__name__}",
                    "record_count": len(demo_elems),
                },
            }

    # 3. Offline path: return stale cache if present, otherwise built-in offline demo catalog.
    if stale_fallback is not None:
        elems_s, meta_s = stale_fallback
        meta_s["fallback_reason"] = "network_disabled_using_cached"
        return {"elements": elems_s, "metadata": meta_s}

    demo_elems = get_offline_demo_orbital_catalog(ref_utc=ref_utc)
    ep = _compute_catalog_epoch_summary(demo_elems)
    return {
        "elements": demo_elems,
        "metadata": {
            "source_kind": "offline_demo_fallback",
            "source_url": "offline://demo_omm_catalog",
            "source_format": "omm_json",
            "fetched_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "epoch_utc": ep["epoch_utc"],
            "epoch_min_utc": ep["epoch_min_utc"],
            "epoch_max_utc": ep["epoch_max_utc"],
            "cache_ttl_s": int(cache_ttl_s),
            "cache_hit": False,
            "record_count": len(demo_elems),
        },
    }


def load_transmitter_catalog(
    *,
    satnogs_file: str | Path | None = None,
    source_url: str | None = None,
    cache_dir: str | Path | None = None,
    cache_ttl_s: int = DEFAULT_TRANSMITTER_CACHE_TTL_S,
    allow_network: bool = False,
    force_refresh: bool = False,
    ref_utc: dt.datetime | None = None,
    fetcher: Any = None,
) -> dict[str, Any]:
    """Load SatNOGS DB JSON transmitter catalog from file, cache, live GET, or offline demo."""
    now_utc = sky.ensure_utc(ref_utc)
    if satnogs_file is not None:
        p = Path(satnogs_file)
        txs = parse_satnogs_transmitters(p.read_text(encoding="utf-8"))
        return {
            "transmitters": txs,
            "metadata": {
                "source_kind": "local_file",
                "source_url": str(p),
                "source_format": "satnogs_json",
                "fetched_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "epoch_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "cache_ttl_s": int(cache_ttl_s),
                "cache_hit": False,
                "record_count": len(txs),
            },
        }

    eff_url = source_url or DEFAULT_SATNOGS_TRANSMITTERS_URL
    cdir = Path(cache_dir) if cache_dir is not None else None
    stale_fallback: tuple[list[TransmitterRecord], dict[str, Any]] | None = None

    if cdir is not None:
        data_p, meta_p = _cache_file_paths(cdir, eff_url, "json")
        meta = _read_cache_meta(meta_p)
        if data_p.is_file() and meta is not None:
            txs_cached = parse_satnogs_transmitters(data_p.read_text(encoding="utf-8"))
            fetched_dt = sky._parse_utc_timestamp(meta.get("fetched_at_utc"))
            age_s = abs((now_utc - fetched_dt).total_seconds())
            meta_out = {
                "source_kind": "disk_cache",
                "source_url": str(meta.get("source_url") or eff_url),
                "source_format": "satnogs_json",
                "fetched_at_utc": fetched_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "epoch_utc": meta.get("epoch_utc") or fetched_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "cache_ttl_s": int(meta.get("cache_ttl_s", cache_ttl_s)),
                "cache_age_s": round(age_s, 1),
                "cache_hit": True,
                "cache_expired": age_s > float(cache_ttl_s),
                "record_count": len(txs_cached),
            }
            if not force_refresh and age_s <= float(cache_ttl_s):
                return {"transmitters": txs_cached, "metadata": meta_out}
            stale_fallback = (txs_cached, meta_out)

    if allow_network:
        validate_public_catalog_url(eff_url)
        fetch_fn = fetcher if fetcher is not None else _http_get_public_text
        try:
            raw_live = fetch_fn(eff_url)
            txs = parse_satnogs_transmitters(raw_live)
            if cdir is not None:
                write_catalog_cache(
                    cdir,
                    source_url=eff_url,
                    raw_text=raw_live,
                    ext="json",
                    source_format="satnogs_json",
                    cache_ttl_s=cache_ttl_s,
                    epoch_utc=now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    fetched_at_utc=now_utc,
                    record_count=len(txs),
                )
            return {
                "transmitters": txs,
                "metadata": {
                    "source_kind": "live_fetch",
                    "source_url": eff_url,
                    "source_format": "satnogs_json",
                    "fetched_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "epoch_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "cache_ttl_s": int(cache_ttl_s),
                    "cache_hit": False,
                    "record_count": len(txs),
                },
            }
        except Exception as exc:
            if stale_fallback is not None:
                txs_s, meta_s = stale_fallback
                meta_s["fallback_reason"] = f"live_fetch_failed:{type(exc).__name__}"
                return {"transmitters": txs_s, "metadata": meta_s}

    if stale_fallback is not None:
        txs_s, meta_s = stale_fallback
        meta_s["fallback_reason"] = "network_disabled_using_cached"
        return {"transmitters": txs_s, "metadata": meta_s}

    demo_txs = get_offline_demo_transmitters()
    return {
        "transmitters": demo_txs,
        "metadata": {
            "source_kind": "offline_demo_fallback",
            "source_url": "offline://demo_satnogs_transmitters",
            "source_format": "satnogs_json",
            "fetched_at_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "epoch_utc": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "cache_ttl_s": int(cache_ttl_s),
            "cache_hit": False,
            "record_count": len(demo_txs),
        },
    }


# =====================================================================
# NORAD Join & Hardware Capability Filtering
# =====================================================================


def join_orbital_and_transmitter_catalogs(
    elements: Sequence[sky.TLEElement],
    transmitters: Sequence[TransmitterRecord],
) -> dict[str, Any]:
    """Join orbital elements and SatNOGS transmitters cleanly by NORAD catalog ID."""
    tx_by_norad: dict[int, list[TransmitterRecord]] = {}
    for tx in transmitters:
        tx_by_norad.setdefault(int(tx.norad_cat_id), []).append(tx)

    targets: list[SatelliteTarget] = []
    matched_norads: set[int] = set()
    unmatched_orbital: list[int] = []

    for el in elements:
        nid = int(el.norad_id)
        tx_list = tx_by_norad.get(nid, [])
        if tx_list:
            matched_norads.add(nid)
        else:
            unmatched_orbital.append(nid)
        targets.append(SatelliteTarget(element=el, transmitters=tuple(tx_list)))

    unmatched_tx = sorted(nid for nid in tx_by_norad if nid not in matched_norads)
    return {
        "schema": "fg-sat-catalog-join-v1",
        "targets": targets,
        "orbital_count": len(elements),
        "transmitter_count": len(transmitters),
        "matched_satellite_count": len(matched_norads),
        "unmatched_orbital_norad_ids": sorted(set(unmatched_orbital)),
        "unmatched_transmitter_norad_ids": unmatched_tx,
    }


def filter_observable_targets(
    targets: Sequence[SatelliteTarget],
    *,
    capabilities: Sequence[ReceiverBandCapability] = HARDWARE_CAPABILITY_BANDS,
    receivers: Sequence[str] | None = None,
    require_alive: bool = True,
    require_verified: bool = False,
    observer_region: str = DEFAULT_OBSERVER_REGION,
) -> dict[str, Any]:
    """Filter joined satellite targets against measured S3 SDR and Flipper CC1101 capabilities."""
    allowed_rx = {str(r).strip().lower() for r in receivers} if receivers is not None else None
    active_caps = [
        c for c in capabilities
        if allowed_rx is None or c.receiver_id.lower() in allowed_rx
    ]

    observable: list[dict[str, Any]] = []
    filtered_out: list[dict[str, Any]] = []
    by_receiver: dict[str, list[dict[str, Any]]] = {}

    for tgt in targets:
        if not tgt.transmitters:
            filtered_out.append({
                "norad_id": tgt.norad_id,
                "satellite": tgt.name,
                "transmitter_uuid": None,
                "downlink_mhz": None,
                "reason": "no_transmitters_in_catalog",
            })
            continue

        for tx in tgt.transmitters:
            dl_center_mhz = tx.downlink_center_mhz
            if dl_center_mhz is None or dl_center_mhz <= 0.0:
                filtered_out.append({
                    "norad_id": tgt.norad_id,
                    "satellite": tgt.name,
                    "transmitter_uuid": tx.uuid,
                    "downlink_mhz": None,
                    "reason": "no_downlink_frequency",
                })
                continue

            ver = assess_transmitter_verification(tx, observer_region=observer_region)
            if require_alive and (not tx.alive or tx.status.lower() != "active"):
                filtered_out.append({
                    "norad_id": tgt.norad_id,
                    "satellite": tgt.name,
                    "transmitter_uuid": tx.uuid,
                    "downlink_mhz": round(dl_center_mhz, 6),
                    "verification": ver,
                    "reason": "transmitter_inactive",
                })
                continue

            if require_verified and not ver["verified_live_for_observer"]:
                filtered_out.append({
                    "norad_id": tgt.norad_id,
                    "satellite": tgt.name,
                    "transmitter_uuid": tx.uuid,
                    "downlink_mhz": round(dl_center_mhz, 6),
                    "verification": ver,
                    "reason": "transmitter_unverified_for_observer",
                })
                continue

            dl_lo_mhz = (tx.downlink_low / 1e6) if tx.downlink_low is not None else dl_center_mhz
            dl_hi_mhz = (tx.downlink_high / 1e6) if tx.downlink_high is not None else dl_center_mhz
            matched_caps = [
                cap for cap in active_caps
                if cap.overlaps_range_mhz(dl_lo_mhz, dl_hi_mhz)
            ]
            if not matched_caps:
                filtered_out.append({
                    "norad_id": tgt.norad_id,
                    "satellite": tgt.name,
                    "transmitter_uuid": tx.uuid,
                    "downlink_mhz": round(dl_center_mhz, 6),
                    "verification": ver,
                    "reason": "out_of_hardware_band",
                })
                continue

            # Bind element nominal frequency to this matched transmitter downlink for pass prediction.
            tuned_element = sky.TLEElement(
                name=tgt.element.name,
                norad_id=tgt.element.norad_id,
                classification=tgt.element.classification,
                intl_designator=tgt.element.intl_designator,
                epoch_year=tgt.element.epoch_year,
                epoch_day=tgt.element.epoch_day,
                epoch_utc=tgt.element.epoch_utc,
                ndot_over_2=tgt.element.ndot_over_2,
                nddot_over_6=tgt.element.nddot_over_6,
                bstar=tgt.element.bstar,
                inclination_deg=tgt.element.inclination_deg,
                raan_deg=tgt.element.raan_deg,
                eccentricity=tgt.element.eccentricity,
                arg_perigee_deg=tgt.element.arg_perigee_deg,
                mean_anomaly_deg=tgt.element.mean_anomaly_deg,
                mean_motion_rev_day=tgt.element.mean_motion_rev_day,
                rev_number=tgt.element.rev_number,
                line1=tgt.element.line1,
                line2=tgt.element.line2,
                nominal_freq_mhz=dl_center_mhz,
                band_label=f"{matched_caps[0].label} / {tx.mode}",
                source_format=tgt.element.source_format,
                object_id=tgt.element.object_id,
            )
            entry = {
                "norad_id": tgt.norad_id,
                "satellite": tgt.name,
                "element": tuned_element,
                "transmitter": tx,
                "downlink_mhz": round(dl_center_mhz, 6),
                "matched_capabilities": [c.to_dict() for c in matched_caps],
                "receiver_id": matched_caps[0].receiver_id,
                "port_default": matched_caps[0].port_default,
                "supports_iq": matched_caps[0].supports_iq,
                "verification": ver,
            }
            observable.append(entry)
            by_receiver.setdefault(matched_caps[0].receiver_id, []).append(entry)

    return {
        "schema": "fg-sat-observable-targets-v1",
        "observer_region": observer_region,
        "capabilities": [c.to_dict() for c in active_caps],
        "observable_count": len(observable),
        "filtered_out_count": len(filtered_out),
        "verified_observable_count": sum(
            1 for item in observable if item["verification"]["verified_live_for_observer"]
        ),
        "unverified_observable_count": sum(
            1 for item in observable if not item["verification"]["verified_live_for_observer"]
        ),
        "observable": observable,
        "filtered_out": filtered_out,
        "by_receiver": {k: len(v) for k, v in by_receiver.items()},
    }


# =====================================================================
# D04: Modulation Compatibility, Reliability Scoring & Target Screening
# =====================================================================

_S3_IQ_MODES: frozenset[str] = frozenset({
    "CW", "BPSK", "QPSK", "OQPSK", "PSK", "GMSK", "FSK", "2FSK", "GFSK",
    "MSK", "OFDM", "LTE", "NR", "DVB-S", "DVB-S2", "FM", "AFSK", "AX.25",
})
_CC1101_PACKET_MODES: frozenset[str] = frozenset({
    "FSK", "GFSK", "2FSK", "4FSK", "MSK", "OOK", "ASK", "2GFSK", "FSK AX.25",
})
_CC1101_CARRIER_ONLY_MODES: frozenset[str] = frozenset({
    "CW", "BPSK", "QPSK", "PSK", "GMSK", "AFSK", "FM", "SSB", "USB", "LSB", "AM",
})


def classify_receiver_modulation_compatibility(
    tx: TransmitterRecord,
    capability_id: str,
) -> dict[str, Any]:
    """Classify whether ``tx`` modulation and bandwidth match a receiver capability."""
    mode_up = str(tx.mode or "UNKNOWN").strip().upper()
    bw_hz = tx.downlink_bw_hz
    cap_low = str(capability_id).strip().lower()

    if cap_low.startswith("s3_sdr"):
        if bw_hz > 12_000_000.0:
            return {
                "compatible": False,
                "tier": "incompatible_bandwidth",
                "mode": mode_up,
                "bandwidth_hz": round(bw_hz, 1),
                "reason": f"bandwidth {bw_hz / 1e6:.2f} MHz exceeds S3 12 MHz usable IQ span",
            }
        if any(tok in mode_up for tok in _S3_IQ_MODES) or mode_up == "UNKNOWN":
            return {
                "compatible": True,
                "tier": "iq_compatible",
                "mode": mode_up,
                "bandwidth_hz": round(bw_hz, 1),
                "reason": "raw IQ8 burst captures arbitrary <=12 MHz S-band waveform",
            }
        return {
            "compatible": True,
            "tier": "iq_spectral_only",
            "mode": mode_up,
            "bandwidth_hz": round(bw_hz, 1),
            "reason": f"mode {mode_up} unsupported by built-in decoders; spectral tracking possible",
        }

    # Flipper Zero CC1101 Sub-GHz (400-406 / 435-438 MHz, passive RX-only).
    if "LORA" in mode_up:
        return {
            "compatible": False,
            "tier": "incompatible_modulation",
            "mode": mode_up,
            "bandwidth_hz": round(bw_hz, 1),
            "reason": "CC1101 hardware lacks LoRa chirp demodulation",
        }
    if bw_hz > 812_000.0:
        return {
            "compatible": False,
            "tier": "incompatible_bandwidth",
            "mode": mode_up,
            "bandwidth_hz": round(bw_hz, 1),
            "reason": f"bandwidth {bw_hz / 1e3:.1f} kHz exceeds CC1101 812 kHz max RX filter",
        }
    if mode_up in _CC1101_PACKET_MODES or any(m in mode_up for m in ("2FSK", "GFSK", "OOK", "ASK")):
        return {
            "compatible": True,
            "tier": "cc1101_packet_compatible",
            "mode": mode_up,
            "bandwidth_hz": round(bw_hz, 1),
            "reason": "CC1101 native modulation family (subject to sync/baud preset)",
        }
    if mode_up in _CC1101_CARRIER_ONLY_MODES or any(m in mode_up for m in ("CW", "PSK", "GMSK", "FM", "SSB", "AFSK")):
        return {
            "compatible": True,
            "tier": "cc1101_carrier_rssi_only",
            "mode": mode_up,
            "bandwidth_hz": round(bw_hz, 1),
            "reason": "CC1101 can measure carrier RSSI only (requires Debug Mode rx_carrier); no packet decode",
        }
    return {
        "compatible": False,
        "tier": "incompatible_modulation",
        "mode": mode_up,
        "bandwidth_hz": round(bw_hz, 1),
        "reason": f"mode {mode_up} not mapped to passive CC1101 RX",
    }


def score_and_filter_satellite_targets(
    targets: Sequence[SatelliteTarget],
    *,
    observer_region: str = DEFAULT_OBSERVER_REGION,
    now_utc: dt.datetime | None = None,
    receivers: Sequence[str] | None = None,
    capabilities: Sequence[ReceiverBandCapability] = HARDWARE_CAPABILITY_BANDS,
    max_stale_days: float = 730.0,
) -> dict[str, Any]:
    """Screen and rank satellite targets by reliability, modulation, region & band (D04)."""
    ref_dt = sky.ensure_utc(now_utc)
    base_filt = filter_observable_targets(
        targets,
        capabilities=capabilities,
        receivers=receivers,
        require_alive=True,
        require_verified=False,
        observer_region=observer_region,
    )

    tiers: dict[str, list[dict[str, Any]]] = {
        "tier1_verified_or_cited_recent": [],
        "tier2_active_recent_with_mode_baud": [],
        "tier3_active_unconfirmed_or_stale": [],
        "excluded_inactive_or_unverified_region": [],
    }

    for item in base_filt["observable"]:
        tx: TransmitterRecord = item["transmitter"]
        ver: dict[str, Any] = item["verification"]
        cap0 = item["matched_capabilities"][0]
        mod_compat = classify_receiver_modulation_compatibility(tx, cap0["capability_id"])

        age_days: float | None = None
        if tx.updated_utc:
            try:
                upd_dt = sky._parse_utc_timestamp(tx.updated_utc)
                age_days = round(max(0.0, (ref_dt - upd_dt).total_seconds() / 86400.0), 1)
            except ValueError:
                age_days = None

        has_real_citation = bool(tx.citation) and "xkcd.com/285" not in tx.citation.lower()
        is_recent = (age_days is None) or (age_days <= float(max_stale_days))
        score = 0
        reasons: list[str] = []

        if ver["verification_status"] == "unverified_in_region":
            tier = "excluded_inactive_or_unverified_region"
            reasons.append("regional_verification_required")
        elif not mod_compat["compatible"]:
            tier = "excluded_inactive_or_unverified_region"
            reasons.append(mod_compat["tier"])
        else:
            if ver["verified_live_for_observer"]:
                score += 40
                reasons.append("verified_live")
            if not tx.unconfirmed:
                score += 20
                reasons.append("confirmed_record")
            else:
                reasons.append("unconfirmed_flag")
            if has_real_citation:
                score += 15
                reasons.append("has_citation")
            if tx.iaru_coordination and tx.iaru_coordination.upper() not in ("N/A", "NONE", ""):
                score += 10
                reasons.append("iaru_coordinated")
            if tx.baud is not None and tx.baud > 0.0:
                score += 10
                reasons.append("baud_specified")
            if is_recent and age_days is not None:
                score += 10
                reasons.append("recent_update")
            elif age_days is not None:
                reasons.append("stale_record")
            if tx.frequency_violation:
                score -= 15
                reasons.append("frequency_violation_flag")
            if mod_compat["tier"] in ("iq_compatible", "cc1101_packet_compatible"):
                score += 10

            if (ver["verified_live_for_observer"] or (has_real_citation and not tx.unconfirmed and is_recent)) and not tx.unconfirmed:
                tier = "tier1_verified_or_cited_recent"
            elif (not tx.unconfirmed) and is_recent and (tx.mode.upper() != "UNKNOWN"):
                tier = "tier2_active_recent_with_mode_baud"
            else:
                tier = "tier3_active_unconfirmed_or_stale"

        ranked_entry = {
            "norad_id": item["norad_id"],
            "satellite": item["satellite"],
            "receiver_id": item["receiver_id"],
            "capability_id": cap0["capability_id"],
            "port_default": item["port_default"],
            "downlink_mhz": item["downlink_mhz"],
            "mode": tx.mode,
            "baud": tx.baud,
            "tx_type": tx.tx_type,
            "service": tx.service,
            "unconfirmed": tx.unconfirmed,
            "updated_utc": tx.updated_utc,
            "record_age_days": age_days,
            "has_real_citation": has_real_citation,
            "iaru_coordination": tx.iaru_coordination,
            "verification_status": ver["verification_status"],
            "verified_live_for_observer": bool(ver["verified_live_for_observer"]),
            "modulation_compatibility": mod_compat,
            "reliability_score": score,
            "tier": tier,
            "reasons": reasons,
            "element": item["element"],
            "transmitter": tx,
            "verification": ver,
        }
        tiers[tier].append(ranked_entry)

    for k in tiers:
        tiers[k].sort(key=lambda r: (-r["reliability_score"], r["receiver_id"], r["norad_id"], r["downlink_mhz"]))

    # Include inactive/out-of-band summary counts transparently.
    d2c_regional_note = (
        f"US PCS-G Direct-to-Cell (1990-1995 MHz, e.g., 1992.5 MHz) requires explicit regional "
        f"verification in {observer_region} before being treated as a live expected downlink."
    )
    return {
        "schema": "fg-sat-target-screening-v1",
        "observer_region": observer_region,
        "evaluated_at_utc": ref_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "max_stale_days": float(max_stale_days),
        "counts": {
            "observable_total": base_filt["observable_count"],
            "filtered_out_total": base_filt["filtered_out_count"],
            "tier1_verified_or_cited_recent": len(tiers["tier1_verified_or_cited_recent"]),
            "tier2_active_recent_with_mode_baud": len(tiers["tier2_active_recent_with_mode_baud"]),
            "tier3_active_unconfirmed_or_stale": len(tiers["tier3_active_unconfirmed_or_stale"]),
            "excluded_inactive_or_unverified_region": len(tiers["excluded_inactive_or_unverified_region"]),
            "by_receiver": base_filt["by_receiver"],
        },
        "d2c_regional_note": d2c_regional_note,
        "tiers": tiers,
    }


def run_selftest() -> dict[str, Any]:
    """Run deterministic offline SO-05 catalog, capability filter, and Vallado SGP4 checks."""
    orb = load_orbital_catalog(allow_network=False)
    txs = load_transmitter_catalog(allow_network=False)
    joined = join_orbital_and_transmitter_catalogs(orb["elements"], txs["transmitters"])
    filt_all = filter_observable_targets(joined["targets"], require_verified=False)
    filt_ver = filter_observable_targets(joined["targets"], require_verified=True)
    vallado = verify_vallado_sgp4_vectors()

    has_gt5_norad = any(el.norad_id > 99_999 for el in orb["elements"])
    d2c_flagged = any(
        (item["norad_id"] == 99540) and (not item["verification"]["verified_live_for_observer"])
        for item in filt_all["observable"]
    )
    noaa_filtered = any(
        (item["norad_id"] == 33591) and (item["reason"] == "out_of_hardware_band")
        for item in filt_all["filtered_out"]
    )
    passed = (
        has_gt5_norad
        and d2c_flagged
        and noaa_filtered
        and filt_all["observable_count"] >= 5
        and filt_ver["observable_count"] < filt_all["observable_count"]
        and vallado["passed"]
    )
    return {
        "schema": "fg-sat-catalog-selftest-v1",
        "orbital_count": len(orb["elements"]),
        "transmitter_count": len(txs["transmitters"]),
        "has_gt5_digit_norad": has_gt5_norad,
        "observable_all_count": filt_all["observable_count"],
        "observable_verified_count": filt_ver["observable_count"],
        "by_receiver": filt_all["by_receiver"],
        "us_d2c_flagged_unverified_in_marseille": d2c_flagged,
        "vhf_out_of_band_filtered": noaa_filtered,
        "vallado_sgp4": vallado["overall"],
        "vallado_passed": vallado["passed"],
        "passed": passed,
    }


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true", help="Run offline catalog + Vallado SGP4 selftest")
    ap.add_argument("--verify-vallado", action="store_true", help="Run Vallado AIAA 2006-6753 SGP4 verification")
    args = ap.parse_args(argv)

    if args.verify_vallado:
        res = verify_vallado_sgp4_vectors()
        print(json.dumps(res, indent=2))
        return 0 if res["passed"] else 1

    res = run_selftest()
    print(json.dumps(res, indent=2))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
