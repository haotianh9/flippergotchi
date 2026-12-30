#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""FlipperGotchi Local Radio Observatory UI & JSON REST API server.

Local-only (127.0.0.1 by default), 100% offline stdlib ``http.server`` web
application powering an HTML5 Canvas/SVG observatory dashboard across six tabs:

1. Spectrum    — Calibrated relative PSD, noise floor, CA-CFAR markers, spurs.
2. Waterfall   — Gap-aware time-frequency spectrogram honoring ``ts_us``/``gap_us``.
3. IQ Explorer — Time-domain I/Q trace, amplitude/phase histograms, constellation,
                 DC offset, clipping %, and I/Q gain/phase imbalance.
4. Cellular    — Per-burst LTE/NR broadcast decode table (PCI, SFN, BW, CFO,
                 XTAL ppm, SNR, PSS/SSS/MIB, honest ``no_indoor_decode``) +
                 on-demand decode trigger.
5. Sky         — Clean-room satellite pass & Doppler predictor backed by
                 ``analysis/sky_ephemeris.py``.
6. Sessions    — Built-in synthetic demos, ``.iq8`` + ``.json`` capture replay,
                 Walk Survey export bundles, and ``examples/rc1_sample_session/``.

All DSP primitives directly reuse ``analysis/sdr_signal_analysis.py`` (no
duplicate DSP implementation). Zero third-party web frameworks or external CDNs.

Usage:
    python -B tools/radio_observatory_ui.py --self-check
    python -B tools/radio_observatory_ui.py --port 8765 --sessions-dir private/iq
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import math
import re
import statistics
import sys
import threading
import time
import urllib.parse
import urllib.request
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
ANALYSIS_DIR = REPO_ROOT / "analysis"
TOOLS_DIR = REPO_ROOT / "tools"
STATIC_DIR = TOOLS_DIR / "observatory_ui_static"
EXAMPLE_SESSION_DIR = REPO_ROOT / "examples" / "rc1_sample_session"

for _p in (str(ANALYSIS_DIR), str(TOOLS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import analyze_flippergotchi as fg_analysis  # noqa: E402
import analyze_walk_survey as walk_analysis  # noqa: E402
import cellular_decoder_stress as cell_stress  # noqa: E402
import sdr_signal_analysis as sdr  # noqa: E402
import sky_ephemeris as sky  # noqa: E402
import verify_walk_manifest as walk_manifest_verify  # noqa: E402

SCHEMA_VERSION = "fg-observatory-ui-v1"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

DEFAULT_DECODE_MAX_WORKERS = 1
DEFAULT_DECODE_MAX_PENDING = 8
DEFAULT_JOB_HISTORY_LIMIT = 64

SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
ALLOWED_WINDOWS = frozenset({"hann", "hamming", "blackman", "rect"})
ALLOWED_FFT_SIZES = frozenset({64, 128, 256, 512, 1024, 2048})
ALLOWED_DECIMATORS = frozenset({"fir", "boxcar"})
ALLOWED_STANDARDS = frozenset({"both", "lte", "nr"})
ALLOWED_TARGET_MOTIONS = frozenset({"static_terrestrial", "moving_or_leo"})
ALLOWED_SKY_PROPAGATORS = frozenset({"kepler_j2", "sgp4", "sgp4_wgs84"})
ACTIVE_LIVE_STATES = frozenset({
    "running",
    "active",
    "starting",
    "initializing",
    "probing",
    "sweeping",
    "selecting",
    "capturing",
    "escalating",
    "decoding",
    "writing",
    "waiting",
    "sleeping",
    "in_progress",
})

CONTENT_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


class PathTraversalError(ValueError):
    """Raised when a path or session identifier attempts directory traversal."""


class SessionNotFoundError(KeyError):
    """Raised when a valid session identifier is not present in the catalog."""


class JobNotFoundError(KeyError):
    """Raised when a background decode job identifier is not found."""


class DecodeQueueFullError(RuntimeError):
    """Raised when the bounded UI cellular decode queue rejects excess requests (HTTP 429)."""

    def __init__(self, message: str, *, metrics: dict[str, Any]) -> None:
        super().__init__(message)
        self.metrics = dict(metrics)


class BoundedDecodeJobQueue:
    """Single-worker bounded background queue serializing UI cellular decodes.

    Guarantees ``max_workers=1`` so UI requests never spawn concurrent CPU decode
    storms that starve live USB IQ capture. Rejects requests beyond
    ``max_pending`` with ``DecodeQueueFullError`` (HTTP 429) while exposing
    observable queue depth, high-water, completion, and rejection metrics.
    """

    def __init__(
        self,
        *,
        max_pending: int = DEFAULT_DECODE_MAX_PENDING,
        history_limit: int = DEFAULT_JOB_HISTORY_LIMIT,
    ) -> None:
        if max_pending < 1:
            raise ValueError(f"max_pending must be >= 1, got {max_pending}")
        self.max_workers = DEFAULT_DECODE_MAX_WORKERS
        self.max_pending = int(max_pending)
        self.history_limit = max(int(history_limit), self.max_pending + 8)
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._pending: collections.deque[str] = collections.deque()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._running_job_id: str | None = None
        self._active_now: int = 0
        self._max_concurrent_observed: int = 0
        self._high_water_pending: int = 0
        self._jobs_submitted: int = 0
        self._jobs_completed: int = 0
        self._jobs_failed: int = 0
        self._jobs_rejected_429: int = 0
        self._next_seq: int = 0
        self._stopped: bool = False
        self._worker = threading.Thread(
            target=self._worker_loop,
            name="fg-ui-decode-worker",
            daemon=True,
        )
        self._worker.start()

    def _metrics_locked(self) -> dict[str, Any]:
        return {
            "max_workers": self.max_workers,
            "max_pending": self.max_pending,
            "pending_count": len(self._pending),
            "active_count": self._active_now,
            "high_water_pending": self._high_water_pending,
            "jobs_submitted": self._jobs_submitted,
            "jobs_completed": self._jobs_completed,
            "jobs_failed": self._jobs_failed,
            "jobs_rejected_429": self._jobs_rejected_429,
            "max_concurrent_observed": self._max_concurrent_observed,
            "current_job_id": self._running_job_id,
        }

    def get_metrics(self) -> dict[str, Any]:
        with self._lock:
            return self._metrics_locked()

    def _public_job_locked(self, job: dict[str, Any], *, include_result: bool) -> dict[str, Any]:
        out: dict[str, Any] = {
            "job_id": job["job_id"],
            "session_id": job["session_id"],
            "mode": job["mode"],
            "status": job["status"],
            "params": dict(job["params"]),
            "created_at_utc": job["created_at_utc"],
            "started_at_utc": job["started_at_utc"],
            "finished_at_utc": job["finished_at_utc"],
            "elapsed_ms": job["elapsed_ms"],
            "error": job["error"],
            "error_type": job["error_type"],
        }
        res = job.get("result")
        if isinstance(res, dict):
            summary = res.get("summary") if isinstance(res.get("summary"), dict) else {}
            out["result_summary"] = {
                "verdict": res.get("verdict"),
                "burst_count": summary.get("burst_count"),
                "decoded_bursts": summary.get("decoded_bursts"),
                "unique_pcis": summary.get("unique_pcis"),
                "reused_from_disk": bool(res.get("reused_from_disk", False)),
                "elapsed_ms": res.get("elapsed_ms"),
            }
        else:
            out["result_summary"] = None
        if include_result:
            out["result"] = res
        return out

    def _prune_history_locked(self) -> None:
        if len(self._jobs) <= self.history_limit:
            return
        removable = [
            jid
            for jid, job in self._jobs.items()
            if job["status"] in ("completed", "failed")
        ]
        excess = len(self._jobs) - self.history_limit
        for jid in removable[:excess]:
            self._jobs.pop(jid, None)

    def submit(
        self,
        *,
        session_id: str,
        params: dict[str, Any],
        fn: Callable[[], dict[str, Any]],
        mode: str = "async",
    ) -> tuple[dict[str, Any], threading.Event]:
        """Enqueue a decode job or raise ``DecodeQueueFullError`` if bounded queue is full."""
        now_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        with self._lock:
            if self._stopped:
                raise RuntimeError("decode job queue is stopped")
            if len(self._pending) >= self.max_pending:
                self._jobs_rejected_429 += 1
                metrics = self._metrics_locked()
                raise DecodeQueueFullError(
                    f"cellular decode queue full ({metrics['pending_count']}/{self.max_pending} pending, "
                    f"active={metrics['active_count']}); retry after current decode completes",
                    metrics=metrics,
                )
            self._next_seq += 1
            job_id = f"decode-{self._next_seq:05d}"
            done_event = threading.Event()
            job: dict[str, Any] = {
                "job_id": job_id,
                "session_id": session_id,
                "mode": mode,
                "status": "queued",
                "params": dict(params),
                "created_at_utc": now_utc,
                "started_at_utc": None,
                "finished_at_utc": None,
                "elapsed_ms": None,
                "result": None,
                "error": None,
                "error_type": None,
                "_exc": None,
                "_fn": fn,
                "_done": done_event,
            }
            self._jobs[job_id] = job
            self._pending.append(job_id)
            self._jobs_submitted += 1
            if len(self._pending) > self._high_water_pending:
                self._high_water_pending = len(self._pending)
            self._prune_history_locked()
            snapshot = self._public_job_locked(job, include_result=False)
            self._cond.notify()
            return snapshot, done_event

    def run_sync(
        self,
        *,
        session_id: str,
        params: dict[str, Any],
        fn: Callable[[], dict[str, Any]],
    ) -> dict[str, Any]:
        """Run a decode synchronously through the same single bounded worker queue."""
        snap, done_event = self.submit(session_id=session_id, params=params, fn=fn, mode="sync")
        done_event.wait()
        with self._lock:
            job = self._jobs.get(snap["job_id"])
            if job is None:
                raise RuntimeError(f"completed decode job {snap['job_id']} evicted unexpectedly")
            if job["_exc"] is not None:
                raise job["_exc"]
            return job["result"]

    def get_job(self, raw_job_id: str) -> dict[str, Any]:
        jid = validate_session_id(raw_job_id)
        with self._lock:
            job = self._jobs.get(jid)
            if job is None:
                raise JobNotFoundError(f"decode job not found: {jid}")
            return {
                "schema": "fg-observatory-job-v1",
                "job_id": jid,
                "status": job["status"],
                "job": self._public_job_locked(job, include_result=True),
                "queue": self._metrics_locked(),
            }

    def list_jobs(self, *, limit: int = 32) -> dict[str, Any]:
        cap = max(1, min(128, int(limit)))
        with self._lock:
            all_jobs = list(self._jobs.values())
            all_jobs.reverse()
            items = [self._public_job_locked(j, include_result=False) for j in all_jobs[:cap]]
            return {
                "schema": "fg-observatory-jobs-v1",
                "job_count": len(self._jobs),
                "jobs": items,
                "queue": self._metrics_locked(),
            }

    def _worker_loop(self) -> None:
        while True:
            with self._lock:
                while not self._pending and not self._stopped:
                    self._cond.wait(timeout=0.5)
                if self._stopped and not self._pending:
                    return
                if not self._pending:
                    continue
                job_id = self._pending.popleft()
                job = self._jobs.get(job_id)
                if job is None:
                    continue
                self._running_job_id = job_id
                self._active_now += 1
                if self._active_now > self._max_concurrent_observed:
                    self._max_concurrent_observed = self._active_now
                job["status"] = "running"
                job["started_at_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                fn = job["_fn"]
                done_event: threading.Event = job["_done"]

            t0 = time.monotonic()
            res: dict[str, Any] | None = None
            err: BaseException | None = None
            try:
                res = fn()
            except BaseException as exc:
                err = exc
            elapsed_ms = round((time.monotonic() - t0) * 1000.0, 2)
            fin_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

            with self._lock:
                self._active_now = max(0, self._active_now - 1)
                self._running_job_id = None
                job["finished_at_utc"] = fin_utc
                job["elapsed_ms"] = elapsed_ms
                job["_fn"] = None
                if err is None:
                    job["status"] = "completed"
                    job["result"] = res
                    self._jobs_completed += 1
                else:
                    job["status"] = "failed"
                    job["error"] = str(err)
                    job["error_type"] = type(err).__name__
                    job["_exc"] = err
                    self._jobs_failed += 1
                done_event.set()

    def close(self) -> None:
        with self._lock:
            self._stopped = True
            self._cond.notify_all()
        if self._worker.is_alive():
            self._worker.join(timeout=2.0)


def validate_bind_host(host: str, *, allow_remote: bool = False) -> str:
    """Enforce localhost-only binding by default unless ``allow_remote=True``."""
    clean = host.strip()
    if not clean:
        return DEFAULT_HOST
    if not allow_remote and clean.lower() not in LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing non-local bind host {clean!r} by default "
            "(allowed loopback hosts: 127.0.0.1, localhost, ::1; "
            "pass --allow-remote only on a trusted isolated network)"
        )
    return clean


def _contains_traversal_tokens(raw_text: str) -> bool:
    """Detect raw, percent-encoded, or double-encoded path traversal sequences."""
    candidates = [raw_text]
    once = urllib.parse.unquote(raw_text)
    candidates.append(once)
    candidates.append(urllib.parse.unquote(once))
    for text in candidates:
        lowered = text.lower()
        if "\x00" in text or "%00" in lowered:
            return True
        if ".." in text or "%2e%2e" in lowered or "%2e." in lowered or ".%2e" in lowered:
            return True
        if "\\" in text or "%5c" in lowered:
            return True
    return False


def resolve_confined_path(root: Path, rel_path: str) -> Path:
    """Resolve ``rel_path`` strictly inside ``root`` or raise ``PathTraversalError``."""
    if not rel_path or _contains_traversal_tokens(rel_path):
        raise PathTraversalError(f"path traversal rejected: {rel_path!r}")
    decoded = urllib.parse.unquote(rel_path)
    if _contains_traversal_tokens(decoded):
        raise PathTraversalError(f"encoded path traversal rejected: {rel_path!r}")
    # Reject absolute paths or Windows drive prefixes (e.g. C:\...).
    p_rel = Path(decoded)
    if p_rel.is_absolute() or p_rel.drive or decoded.startswith(("/", "\\")):
        raise PathTraversalError(f"absolute path rejected: {rel_path!r}")
    if any(part in ("..", "") for part in p_rel.parts):
        raise PathTraversalError(f"invalid path segment rejected: {rel_path!r}")

    root_resolved = root.resolve()
    candidate = (root_resolved / p_rel).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise PathTraversalError(f"resolved path escapes root: {rel_path!r}")
    return candidate


def validate_session_id(raw_id: str) -> str:
    """Validate an API session ID against traversal and illegal characters."""
    if not raw_id or _contains_traversal_tokens(raw_id) or "/" in raw_id or "%2f" in raw_id.lower():
        raise PathTraversalError(f"unsafe session id rejected: {raw_id!r}")
    decoded = urllib.parse.unquote(raw_id)
    if (
        _contains_traversal_tokens(decoded)
        or "/" in decoded
        or "\\" in decoded
        or not SAFE_SESSION_ID_RE.match(decoded)
    ):
        raise PathTraversalError(f"invalid session id rejected: {raw_id!r}")
    return decoded


def _slugify(text: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", text.strip()).strip("-._")
    return slug[:80] if slug else "session"


def _sha256_lf(path: Path) -> str:
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(raw).hexdigest()


# =====================================================================
# Built-in Synthetic Demo Session Generators (reusing sdr_signal_analysis)
# =====================================================================


def _build_demo_lte_multiburst() -> dict[str, Any]:
    """Build 4-burst discontinuous EU Band 1 LTE + clock-spur + no-decode demo."""
    fs = sdr.DEFAULT_S3_RATE_HZ
    fc = 2_140_000_000.0
    n_samp = sdr.DEFAULT_S3_BURST_SAMPLES  # 16,380 samples (~1.024 ms each)
    cap_us = int(round((n_samp / fs) * 1_000_000.0))

    specs = [
        {"kind": "lte", "pci": 149, "sfn": 348, "cfo": 42_000.0, "snr": 12.0, "seed": 410,
         "gap_us": 0, "spur_hz": 3_000_000.0, "spur_snr_db": 18.0, "dc": complex(16.0, -10.0), "clip": False},
        {"kind": "lte", "pci": 149, "sfn": 352, "cfo": 42_120.0, "snr": 11.0, "seed": 411,
         "gap_us": 14_500, "spur_hz": 3_000_000.0, "spur_snr_db": 18.0, "dc": complex(15.0, -9.0), "clip": False},
        {"kind": "awgn_spur", "pci": None, "sfn": None, "cfo": 0.0, "snr": None, "seed": 412,
         "gap_us": 15_200, "spur_hz": -4_000_000.0, "spur_snr_db": 20.0, "dc": complex(34.0, -19.0), "clip": False},
        {"kind": "lte", "pci": 149, "sfn": 356, "cfo": 41_920.0, "snr": 12.0, "seed": 413,
         "gap_us": 14_800, "spur_hz": 3_000_000.0, "spur_snr_db": 17.0, "dc": complex(18.0, -11.0), "clip": True},
    ]

    bursts: list[dict[str, Any]] = []
    ts_us = 1_000_000
    for idx, sp in enumerate(specs):
        if idx > 0:
            ts_us += cap_us + sp["gap_us"]
        syn = sdr.synthesize_lte_burst_16msps(
            sp["pci"],
            total_samples=n_samp,
            snr_db=sp["snr"],
            cfo_hz=sp["cfo"],
            subframe=0,
            include_pbch=True,
            dl_bw_mhz=10.0,
            sfn=sp["sfn"] if sp["sfn"] is not None else 348,
            seed=sp["seed"],
            quantize_iq8=False,
            spur_hz=sp["spur_hz"],
            spur_snr_db=sp["spur_snr_db"],
        )
        raw_samps = syn["samples"]
        peak = max((max(abs(z.real), abs(z.imag)) for z in raw_samps), default=1.0)
        gain_scale = (118.0 if sp["clip"] else 78.0) / max(peak, 1e-12)
        dc = sp["dc"]
        # Apply mild realistic I/Q gain skew (~0.4 dB) on burst 3 for IQ Explorer display.
        i_gain = 1.045 if sp["clip"] else 1.01
        scaled = [complex(z.real * gain_scale * i_gain + dc.real, z.imag * gain_scale + dc.imag) for z in raw_samps]
        wire = sdr.iq8_pack(scaled, negate_q=True, scale=1.0)
        unpacked = sdr.iq8_unpack(wire, negate_q=True)
        clipped_cnt = sum(1 for z in unpacked if abs(z.real) >= 126.5 or abs(z.imag) >= 126.5)
        bursts.append({
            "seq": idx,
            "ts_us": ts_us,
            "capture_us": cap_us,
            "gap_us": sp["gap_us"],
            "samples": unpacked,
            "sample_count": len(unpacked),
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "crc32": sdr.iq8_crc32_hex(wire),
            "crc32_ok": True,
            "pll_in_window": True,
            "gain_mode": "auto",
            "gain_code": 44,
            "clipped": clipped_cnt,
            "iq_fmt": "iq8_qneg",
            "note": (
                "Synthetic LTE PCI 149 + +3 MHz spur"
                if sp["pci"] is not None
                else "Synthetic indoor AWGN + -4 MHz clock harmonic spur (no cell)"
            ),
        })

    return {
        "id": "demo-lte-band1-multiburst",
        "title": "Demo: EU Band 1 LTE Multi-Burst + Clock Spur (4 Bursts, Gap-Aware)",
        "kind": "demo_iq",
        "source": "builtin:synthetic_demo",
        "description": (
            "Four discontinuous 16,380-sample (1.024 ms) IQ8 bursts at 2140 MHz / 16 MS/s "
            "separated by 14.5-15.2 ms inter-burst gaps. Bursts 0, 1, 3 contain synthetic "
            "LTE PCI 149 (+42 kHz CFO, 10 MHz BW) with a +3 MHz spur; burst 2 is AWGN + "
            "DC offset + -4 MHz spur to demonstrate honest no_indoor_decode."
        ),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "has_iq": True,
        "has_walk_telemetry": False,
        "bursts": bursts,
        "metadata": {
            "schema": "fg-demo-session-v1",
            "provenance": "synthetic-offline-demo",
            "sdr_calibrated": False,
            "band": "EU Band 1 (2140 MHz)",
        },
        "tags": ["demo", "lte", "multi-burst", "gaps", "spur"],
    }


def _build_demo_nr_single() -> dict[str, Any]:
    """Build single-burst 5G NR Band 7 SSB demo."""
    fs = sdr.DEFAULT_S3_RATE_HZ
    fc = 2_655_000_000.0
    n_samp = sdr.DEFAULT_S3_BURST_SAMPLES
    cap_us = int(round((n_samp / fs) * 1_000_000.0))
    syn = sdr.synthesize_nr_burst_16msps(
        507,
        total_samples=n_samp,
        snr_db=12.0,
        cfo_hz=-38_000.0,
        include_pbch=True,
        sfn=612,
        scs_common_khz=15,
        seed=520,
        quantize_iq8=True,
    )
    wire = syn["iq8_bytes"]
    assert wire is not None
    unpacked = syn["samples"]
    clipped_cnt = sum(1 for z in unpacked if abs(z.real) >= 126.5 or abs(z.imag) >= 126.5)
    burst = {
        "seq": 0,
        "ts_us": 2_000_000,
        "capture_us": cap_us,
        "gap_us": 0,
        "samples": unpacked,
        "sample_count": len(unpacked),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "crc32": sdr.iq8_crc32_hex(wire),
        "crc32_ok": True,
        "pll_in_window": True,
        "gain_mode": "auto",
        "gain_code": 42,
        "clipped": clipped_cnt,
        "iq_fmt": "iq8_qneg",
        "note": "Synthetic 5G NR SSB PCI 507, SFN 612, -38 kHz CFO",
    }
    return {
        "id": "demo-nr-band7-single",
        "title": "Demo: EU Band 7 5G NR SSB Single-Burst (2655 MHz)",
        "kind": "demo_iq",
        "source": "builtin:synthetic_demo",
        "description": (
            "Single continuous 16,380-sample (1.024 ms) IQ8 capture at 2655 MHz / 16 MS/s "
            "containing synthetic 5G NR SSB PCI 507, SFN 612, and -38 kHz (-14.3 ppm) CFO."
        ),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "has_iq": True,
        "has_walk_telemetry": False,
        "bursts": [burst],
        "metadata": {
            "schema": "fg-demo-session-v1",
            "provenance": "synthetic-offline-demo",
            "sdr_calibrated": False,
            "band": "EU Band 7 (2655 MHz)",
        },
        "tags": ["demo", "5g-nr", "single-burst", "continuous"],
    }


def _build_demo_spur_nodecode() -> dict[str, Any]:
    """Build 2-burst indoor DC-offset + clock-spur negative-control demo."""
    fs = sdr.DEFAULT_S3_RATE_HZ
    fc = 2_140_000_000.0
    n_samp = 4096
    cap_us = int(round((n_samp / fs) * 1_000_000.0))
    bursts: list[dict[str, Any]] = []
    ts_us = 3_000_000
    for idx, (gap_us, spur_hz, dc) in enumerate((
        (0, -2_500_000.0, complex(44.0, -22.0)),
        (22_000, 4_000_000.0, complex(42.0, -21.0)),
    )):
        if idx > 0:
            ts_us += cap_us + gap_us
        syn = sdr.synthesize_lte_burst_16msps(
            None,
            total_samples=n_samp,
            seed=610 + idx,
            quantize_iq8=False,
            spur_hz=spur_hz,
            spur_snr_db=22.0,
        )
        # Add second harmonic spur as well to enrich spur indicator table.
        second_hz = 2_000_000.0 if idx == 0 else -3_500_000.0
        raw_samps = syn["samples"]
        peak = max((max(abs(z.real), abs(z.imag)) for z in raw_samps), default=1.0)
        sc = 50.0 / max(peak, 1e-12)
        combined = [
            complex(
                z.real * sc + dc.real + 10.0 * math.cos(2.0 * math.pi * (second_hz / fs) * k),
                z.imag * sc + dc.imag + 10.0 * math.sin(2.0 * math.pi * (second_hz / fs) * k),
            )
            for k, z in enumerate(raw_samps)
        ]
        wire = sdr.iq8_pack(combined, negate_q=True, scale=1.0)
        unpacked = sdr.iq8_unpack(wire, negate_q=True)
        bursts.append({
            "seq": idx,
            "ts_us": ts_us,
            "capture_us": cap_us,
            "gap_us": gap_us,
            "samples": unpacked,
            "sample_count": len(unpacked),
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "crc32": sdr.iq8_crc32_hex(wire),
            "crc32_ok": True,
            "pll_in_window": True,
            "gain_mode": "auto",
            "gain_code": 52,
            "clipped": 0,
            "iq_fmt": "iq8_qneg",
            "note": "Indoor DC-offset + clock-harmonic spur negative control",
        })
    return {
        "id": "demo-spur-indoor-nodecode",
        "title": "Demo: Indoor Band 1 DC Offset & Clock Spurs (Honest no_indoor_decode)",
        "kind": "demo_iq",
        "source": "builtin:synthetic_demo",
        "description": (
            "Two discontinuous 4,096-sample IQ8 bursts with realistic direct-conversion "
            "DC offset (~48 LSB) and internal clock harmonic spurs, demonstrating honest "
            "no_indoor_decode cellular reporting and CFAR/spur separation."
        ),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "has_iq": True,
        "has_walk_telemetry": False,
        "bursts": bursts,
        "metadata": {
            "schema": "fg-demo-session-v1",
            "provenance": "synthetic-offline-demo",
            "sdr_calibrated": False,
            "band": "EU Band 1 Indoor Control (2140 MHz)",
        },
        "tags": ["demo", "spur", "dc-offset", "no-indoor-decode", "gaps"],
    }


def _build_demo_lte_2tx_sfbc_spur() -> dict[str, Any]:
    """Build 3-burst 2-TX SFBC Alamouti + EVA multipath + DC + in-band spur demo."""
    fs = sdr.DEFAULT_S3_RATE_HZ
    fc = 2_140_000_000.0
    n_samp = sdr.DEFAULT_S3_BURST_SAMPLES
    cap_us = int(round((n_samp / fs) * 1_000_000.0))

    bursts: list[dict[str, Any]] = []
    ts_us = 4_000_000
    for idx, (sfn_val, cfo_val, gap_us, seed_val) in enumerate((
        (412, 36_000.0, 0, 810),
        (416, 36_085.0, 16_000, 811),
        (420, 35_940.0, 15_500, 812),
    )):
        if idx > 0:
            ts_us += cap_us + gap_us
        syn = cell_stress.synthesize_lte_multiport_burst_16msps(
            217,
            num_tx_ports=2,
            channel_profile="eva",
            snr_db=12.0,
            cfo_hz=cfo_val,
            dl_bw_mhz=10.0,
            sfn=sfn_val,
            dc_offset_lsb=complex(38.0, -24.0),
            spurs=((280_000.0, 20.0), (3_000_000.0, 20.0)),
            quantize_iq8=True,
            seed=seed_val,
        )
        wire = syn["iq8_bytes"]
        assert wire is not None
        unpacked = syn["samples"]
        clipped_cnt = sum(1 for z in unpacked if abs(z.real) >= 126.5 or abs(z.imag) >= 126.5)
        bursts.append({
            "seq": idx,
            "ts_us": ts_us,
            "capture_us": cap_us,
            "gap_us": gap_us,
            "samples": unpacked,
            "sample_count": len(unpacked),
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "crc32": sdr.iq8_crc32_hex(wire),
            "crc32_ok": True,
            "pll_in_window": True,
            "gain_mode": "auto",
            "gain_code": 43,
            "clipped": clipped_cnt,
            "iq_fmt": "iq8_qneg",
            "note": f"Synthetic 2-TX SFBC LTE PCI 217 SFN {sfn_val} + EVA + 45 LSB DC + +20 dB spurs",
        })

    return {
        "id": "demo-lte-2tx-sfbc-spur",
        "title": "Demo: EU Band 1 2-TX SFBC LTE + EVA + Spurs (WP3 Hardened)",
        "kind": "demo_iq",
        "source": "builtin:synthetic_demo",
        "description": (
            "Three discontinuous 16,380-sample IQ8 bursts at 2140 MHz / 16 MS/s with "
            "2-TX SFBC Alamouti LTE PCI 217 (0xFFFF port mask), EVA multipath, ~45 LSB "
            "static DC offset, and +20 dB in-band/clock spurs decoded by WP3 hardened DSP."
        ),
        "sample_rate_hz": fs,
        "center_freq_hz": fc,
        "has_iq": True,
        "has_walk_telemetry": False,
        "bursts": bursts,
        "metadata": {
            "schema": "fg-demo-session-v1",
            "provenance": "synthetic-offline-demo",
            "sdr_calibrated": False,
            "band": "EU Band 1 (2140 MHz)",
        },
        "tags": ["demo", "lte", "2tx-sfbc", "eva", "spur", "multi-burst", "gaps", "wp3"],
    }


def build_cfo_decomposition(
    apparent_cfo_hz: float | None,
    carrier_freq_mhz: float,
    *,
    carrier_center_offset_hz: float = 0.0,
    doppler_hz: float = 0.0,
    target_motion: str = "static_terrestrial",
) -> dict[str, Any]:
    """Decompose measured CFO into RX XTAL, nominal carrier center offset, and Doppler."""
    motion = target_motion.strip().lower()
    if motion not in ALLOWED_TARGET_MOTIONS:
        raise ValueError(
            f"unsupported target_motion {target_motion!r}; expected one of {sorted(ALLOWED_TARGET_MOTIONS)}"
        )
    fc_mhz = float(carrier_freq_mhz) if carrier_freq_mhz is not None else 0.0
    center_off = float(carrier_center_offset_hz)
    dopp = float(doppler_hz)

    if apparent_cfo_hz is None:
        return {
            "apparent_cfo_hz": None,
            "apparent_ppm": None,
            "carrier_freq_mhz": round(fc_mhz, 6),
            "target_motion": motion,
            "carrier_center_offset_hz": round(center_off, 2),
            "doppler_hz": round(dopp, 2),
            "estimated_rx_xtal_hz": None,
            "estimated_rx_xtal_ppm": None,
            "xtal_attribution_valid": False,
            "confounders": ["no_carrier_lock"],
            "rx_xtal_vs_center_vs_doppler": (
                "No cellular carrier locked; physical CFO decomposition "
                "(RX_XTAL + center_offset + Doppler) unavailable."
            ),
        }

    app_hz = float(apparent_cfo_hz)
    app_ppm = round(app_hz / fc_mhz, 4) if fc_mhz > 0.0 else None
    resid_hz = app_hz - center_off - dopp
    resid_ppm = round(resid_hz / fc_mhz, 4) if fc_mhz > 0.0 else None

    confounders: list[str] = []
    if fc_mhz <= 0.0:
        confounders.append("unknown_carrier_freq")
    if motion == "moving_or_leo" or abs(dopp) > 1.0:
        confounders.append("doppler_shift")
    if abs(center_off) > 1.0:
        confounders.append("carrier_center_offset")

    valid = len(confounders) == 0
    if valid:
        note = (
            f"apparent_cfo={app_hz:+.1f} Hz ({app_ppm:+.3f} ppm @ {fc_mhz:.3f} MHz) = "
            "RX_XTAL + center_offset(0 Hz assumed) + Doppler(0 Hz, static_terrestrial); "
            "valid as candidate RX XTAL estimate only if tuned LO center matches exact "
            "EARFCN/GSCN carrier center."
        )
    elif fc_mhz <= 0.0:
        note = (
            f"CONFOUNDED ({', '.join(confounders)}): apparent_cfo={app_hz:+.1f} Hz cannot be "
            "converted to ppm without known carrier frequency; mixes RX_XTAL, center offset, and Doppler."
        )
    else:
        note = (
            f"CONFOUNDED ({', '.join(confounders)}): apparent_cfo={app_hz:+.1f} Hz "
            f"({app_ppm:+.3f} ppm @ {fc_mhz:.3f} MHz) mixes RX_XTAL + "
            f"center_offset({center_off:+.1f} Hz) + Doppler({dopp:+.1f} Hz, {motion}); "
            f"residual_rx_xtal={resid_hz:+.1f} Hz ({resid_ppm:+.3f} ppm) — "
            "do NOT label raw apparent_ppm as pure receiver crystal offset."
        )

    return {
        "apparent_cfo_hz": round(app_hz, 2),
        "apparent_ppm": app_ppm,
        "carrier_freq_mhz": round(fc_mhz, 6),
        "target_motion": motion,
        "carrier_center_offset_hz": round(center_off, 2),
        "doppler_hz": round(dopp, 2),
        "estimated_rx_xtal_hz": round(resid_hz, 2),
        "estimated_rx_xtal_ppm": resid_ppm,
        "xtal_attribution_valid": valid,
        "confounders": confounders,
        "rx_xtal_vs_center_vs_doppler": note,
    }


# =====================================================================
# Disk Loaders: .iq8 + .json Captures, Walk Surveys, RC1 Example Session
# =====================================================================


def _load_iq8_session_from_disk(
    session_id: str,
    meta_or_iq_path: Path,
    allowed_root: Path,
) -> dict[str, Any]:
    """Load single-burst or multi-burst ``.iq8`` + ``.json`` capture defensively."""
    path = meta_or_iq_path.resolve()
    if not path.is_relative_to(allowed_root.resolve()):
        raise PathTraversalError("capture path escapes allowed root")

    meta: dict[str, Any] = {}
    if path.suffix.lower() == ".json":
        meta_path: Path | None = path
        meta = json.loads(path.read_text(encoding="utf-8"))
        iq_rel = str(meta.get("iq_file") or path.with_suffix(".iq8").name)
        iq_path = resolve_confined_path(path.parent, iq_rel)
    else:
        iq_path = path
        cand_meta = path.with_suffix(".json")
        meta_path = cand_meta if cand_meta.is_file() else None
        if meta_path is not None:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))

    raw_payload = iq_path.read_bytes()
    overall_crc = sdr.iq8_crc32_hex(raw_payload)
    iq_fmt = str(meta.get("iq_fmt", "iq8_qneg")).lower()
    negate_q = iq_fmt in ("iq8_qneg", "cap16", "iq8_mirrored")

    default_fs = float(
        meta.get("sample_rate_hz")
        or (float(meta["rate_msps"]) * 1e6 if "rate_msps" in meta else sdr.DEFAULT_S3_RATE_HZ)
    )
    default_fc = float(
        meta.get("center_freq_hz")
        or (float(meta["freq_mhz"]) * 1e6 if "freq_mhz" in meta else 0.0)
    )

    bursts: list[dict[str, Any]] = []
    meta_bursts = meta.get("bursts")
    if isinstance(meta_bursts, list) and meta_bursts:
        # Multi-burst sidecar: slice every burst strictly by its own byte offset & sample count.
        running_off = 0
        for idx, bmeta in enumerate(meta_bursts):
            if not isinstance(bmeta, dict):
                continue
            b_samples = int(bmeta.get("samples") or meta.get("samples_per_burst") or 0)
            b_bytes = int(bmeta.get("bytes") or (b_samples * 2))
            b_off = int(bmeta["byte_offset"]) if "byte_offset" in bmeta else running_off
            running_off = b_off + b_bytes
            chunk = raw_payload[b_off : b_off + b_bytes]
            if len(chunk) % 2 != 0:
                chunk = chunk[:-1]
            unpacked = sdr.iq8_unpack(chunk, negate_q=negate_q) if chunk else []
            actual_crc = sdr.iq8_crc32_hex(chunk)
            exp_crc = str(bmeta.get("crc32") or "").lower()
            crc_ok = (not exp_crc) or (actual_crc == exp_crc)
            b_fs = float(
                bmeta.get("sample_rate_hz")
                or (float(bmeta["rate_msps"]) * 1e6 if "rate_msps" in bmeta else default_fs)
            )
            b_fc = float(
                bmeta.get("center_freq_hz")
                or (float(bmeta["freq_mhz"]) * 1e6 if "freq_mhz" in bmeta else default_fc)
            )
            cap_us = int(
                bmeta.get("capture_us")
                or round((len(unpacked) / max(b_fs, 1.0)) * 1_000_000.0)
            )
            bursts.append({
                "seq": int(bmeta.get("seq", idx)),
                "ts_us": int(bmeta.get("ts_us", idx * cap_us)),
                "capture_us": cap_us,
                "gap_us": int(bmeta.get("gap_us", 0)),
                "samples": unpacked,
                "sample_count": len(unpacked),
                "sample_rate_hz": b_fs,
                "center_freq_hz": b_fc,
                "crc32": actual_crc,
                "crc32_ok": crc_ok,
                "pll_in_window": bool(bmeta.get("pll_in_window", True)),
                "gain_mode": str(bmeta.get("gain_mode", meta.get("gain_mode", "unknown"))),
                "gain_code": bmeta.get("gain_code", meta.get("gain_code")),
                "clipped": int(bmeta.get("clipped", 0)),
                "iq_fmt": iq_fmt,
            })
    else:
        cap = sdr.load_iq8_capture(meta_path or iq_path, verify_crc=False)
        samps = cap["samples"]
        b_fs = float(cap["sample_rate_hz"])
        b_fc = float(cap["center_freq_hz"])
        cap_us = int(meta.get("capture_us") or round((len(samps) / max(b_fs, 1.0)) * 1_000_000.0))
        bursts.append({
            "seq": int(meta.get("seq", 0)),
            "ts_us": int(meta.get("ts_us", 0)),
            "capture_us": cap_us,
            "gap_us": int(meta.get("gap_us", 0)),
            "samples": samps,
            "sample_count": len(samps),
            "sample_rate_hz": b_fs,
            "center_freq_hz": b_fc,
            "crc32": cap["crc32"],
            "crc32_ok": bool(cap["crc32_ok"]),
            "pll_in_window": bool(meta.get("pll_in_window", True)),
            "gain_mode": str(meta.get("gain_mode", "unknown")),
            "gain_code": meta.get("gain_code"),
            "clipped": int(meta.get("clipped", 0)),
            "iq_fmt": cap["iq_fmt"],
        })

    exp_overall = str(meta.get("overall_crc32") or meta.get("crc32") or "").lower()
    overall_ok = ((not exp_overall) or (overall_crc == exp_overall)) and all(
        b["crc32_ok"] for b in bursts
    )
    rel_display = iq_path.relative_to(allowed_root.resolve()).as_posix()
    has_gaps = any(b["gap_us"] > 0 for b in bursts[1:]) if len(bursts) > 1 else False

    predecoded_cellular: dict[str, Any] | None = None
    if isinstance(meta.get("cellular_summary"), dict):
        predecoded_cellular = {
            "sources": [meta_path.relative_to(allowed_root.resolve()).as_posix()] if meta_path else [rel_display],
            "bursts": list(meta["cellular_summary"].get("bursts") or []),
            "predecoded_summary": meta["cellular_summary"],
            "partial": False,
            "pending_segments": 0,
            "completed_segments": 1,
        }
    else:
        sib_cell = iq_path.parent / f"{iq_path.stem}_cellular_summary.json"
        sib_doc = _safe_read_json(sib_cell) if sib_cell.is_file() else None
        if isinstance(sib_doc, dict) and isinstance(sib_doc.get("bursts"), list):
            predecoded_cellular = {
                "sources": [sib_cell.resolve().relative_to(allowed_root.resolve()).as_posix()],
                "bursts": list(sib_doc.get("bursts") or []),
                "predecoded_summary": sib_doc,
                "partial": False,
                "pending_segments": 0,
                "completed_segments": 1,
            }

    out_sess: dict[str, Any] = {
        "id": session_id,
        "title": f"IQ8 Capture: {iq_path.stem} ({len(bursts)} burst{'s' if len(bursts) != 1 else ''})",
        "kind": "iq_capture",
        "source": rel_display,
        "description": (
            f"Disk IQ8 capture ({iq_path.name}, {len(raw_payload)} B, "
            f"{'CRC32 verified' if overall_ok else 'CRC32 MISMATCH'})."
        ),
        "sample_rate_hz": bursts[0]["sample_rate_hz"] if bursts else default_fs,
        "center_freq_hz": bursts[0]["center_freq_hz"] if bursts else default_fc,
        "has_iq": True,
        "has_walk_telemetry": False,
        "bursts": bursts,
        "overall_crc32": overall_crc,
        "overall_crc32_ok": overall_ok,
        "metadata": meta,
        "tags": ["iq8", "multi-burst" if len(bursts) > 1 else "single-burst"] + (["gaps"] if has_gaps else []),
    }
    if predecoded_cellular is not None:
        out_sess["predecoded_cellular"] = predecoded_cellular
    return out_sess


def _load_walk_or_telemetry_bundle(
    session_id: str,
    bundle_dir: Path,
    allowed_root: Path,
    *,
    is_rc1_example: bool = False,
) -> dict[str, Any]:
    """Load a Walk Survey export bundle or FlipperGotchi telemetry session."""
    bdir = bundle_dir.resolve()
    if not bdir.is_relative_to(allowed_root.resolve()):
        raise PathTraversalError("bundle path escapes allowed root")

    # 1. Inspect manifests (`walk_manifest.json`, `run_info.json`, `manifest.json`).
    manifest_data: dict[str, Any] = {}
    manifest_file: str | None = None
    manifest_status = "unavailable"
    manifest_errors: list[str] = []

    if (bdir / "walk_manifest.json").is_file():
        manifest_file = "walk_manifest.json"
        manifest_data = json.loads((bdir / "walk_manifest.json").read_text(encoding="utf-8"))
        checksums = manifest_data.get("artifact_sha256") or manifest_data.get("checksums") or {}
        if isinstance(checksums, dict) and checksums:
            bad: list[str] = []
            for rel, expected in checksums.items():
                try:
                    fp = resolve_confined_path(bdir, str(rel))
                    if not fp.is_file():
                        bad.append(f"missing: {rel}")
                    else:
                        actual = hashlib.sha256(fp.read_bytes()).hexdigest()
                        actual_lf = _sha256_lf(fp)
                        if expected not in (actual, actual_lf):
                            bad.append(f"checksum mismatch: {rel}")
                except PathTraversalError:
                    bad.append(f"unsafe path: {rel}")
            manifest_errors = bad
            manifest_status = "verified" if not bad else "failed"
        else:
            manifest_status = "present_no_checksums"
    elif (bdir / "run_info.json").is_file():
        manifest_file = "run_info.json"
        manifest_data = json.loads((bdir / "run_info.json").read_text(encoding="utf-8"))
        ok, errs = walk_manifest_verify.verify(bdir)
        if ok:
            manifest_status = "verified"
        elif errs == ["manifest has no artifact_sha256 entries"]:
            manifest_status = "unavailable"
            manifest_errors = errs
        else:
            manifest_status = "failed"
            manifest_errors = errs
    elif (bdir / "manifest.json").is_file():
        manifest_file = "manifest.json"
        manifest_data = json.loads((bdir / "manifest.json").read_text(encoding="utf-8"))
        lf_sums = manifest_data.get("checksums_sha256_lf") or {}
        if isinstance(lf_sums, dict) and lf_sums:
            bad = []
            for rel, expected in lf_sums.items():
                try:
                    fp = resolve_confined_path(bdir, str(rel))
                    if not fp.is_file():
                        bad.append(f"missing: {rel}")
                    elif _sha256_lf(fp) != str(expected):
                        bad.append(f"checksum mismatch: {rel}")
                except PathTraversalError:
                    bad.append(f"unsafe path: {rel}")
            manifest_errors = bad
            manifest_status = "verified" if not bad else "failed"

    # 2. Load precomputed summary JSON if present (`summary.json`, `expected_summary.json`, etc.).
    summary_data: dict[str, Any] = {}
    summary_file: str | None = None
    for cand_name in ("summary.json", "walk_bundle_report.json", "walk_report.json", "expected_summary.json"):
        cp = bdir / cand_name
        if cp.is_file():
            summary_file = cand_name
            try:
                summary_data = json.loads(cp.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                summary_data = {}
            break

    # 3. Extract Walk Survey analysis (if flippergotchi/ exists) or FlipperGotchi telemetry analysis.
    walk_report: dict[str, Any] | None = None
    fg_report: dict[str, Any] | None = None
    if (bdir / "flippergotchi").is_dir():
        try:
            walk_report = walk_analysis.analyse(bdir)
        except Exception:
            walk_report = None
    elif (bdir / "telemetry").is_dir() or (bdir / "modules").is_dir():
        try:
            fg_report = fg_analysis.analyze_inputs([bdir])
        except Exception:
            fg_report = None

    # 4. Assemble unified MARK timeline, rx_queue_peak reliability, discovery curve, and channels.
    marks: list[dict[str, Any]] = []
    reliability: dict[str, Any] = {}
    discovery_points: list[dict[str, Any]] = []
    unique_bssids = 0
    channel_rows: list[dict[str, Any]] = []
    csi_channels: list[dict[str, Any]] = []
    rf_segments: list[dict[str, Any]] = []

    if walk_report is not None:
        marks = list(walk_report.get("marks") or [])
        reliability = dict(walk_report.get("reliability") or {})
        disc = walk_report.get("discovery") or {}
        discovery_points = list(disc.get("points") or [])
        unique_bssids = int(disc.get("unique_bssids_total") or 0)
        rf_segments = list((walk_report.get("rf_context") or {}).get("segments") or [])
    if summary_data:
        # Support direct Walk summary.json schemas with marks / reliability / rx_queue_peak.
        if not marks and isinstance(summary_data.get("marks"), list):
            marks = list(summary_data["marks"])
        if not reliability:
            if isinstance(summary_data.get("reliability"), dict):
                reliability = dict(summary_data["reliability"])
            else:
                rel_keys = (
                    "rx_queue_peak_max",
                    "rx_queue_peak",
                    "queue_cap_bytes",
                    "uart_dropped_max_cumulative",
                    "uart_dropped",
                    "parser_errors_max",
                    "heap_free_bytes_min",
                    "radio_cleanup_logged",
                )
                extracted_rel = {k: summary_data[k] for k in rel_keys if k in summary_data}
                if "rx_queue_peak" in extracted_rel and "rx_queue_peak_max" not in extracted_rel:
                    extracted_rel["rx_queue_peak_max"] = extracted_rel["rx_queue_peak"]
                if "uart_dropped" in extracted_rel and "uart_dropped_max_cumulative" not in extracted_rel:
                    extracted_rel["uart_dropped_max_cumulative"] = extracted_rel["uart_dropped"]
                reliability = extracted_rel
        if not discovery_points and isinstance(summary_data.get("discovery"), dict):
            discovery_points = list(summary_data["discovery"].get("points") or [])
            unique_bssids = max(unique_bssids, int(summary_data["discovery"].get("unique_bssids_total") or 0))
        if unique_bssids == 0:
            totals = summary_data.get("totals") if isinstance(summary_data.get("totals"), dict) else {}
            unique_bssids = int(
                summary_data.get("unique_bssids")
                or totals.get("unique_aps")
                or 0
            )
        if isinstance(summary_data.get("channels"), list):
            channel_rows = list(summary_data["channels"])
        if isinstance(summary_data.get("csi_channels"), list):
            csi_channels = list(summary_data["csi_channels"])

    if fg_report is not None:
        if not channel_rows and isinstance(fg_report.get("channels"), list):
            channel_rows = list(fg_report["channels"])
        if not csi_channels and isinstance(fg_report.get("csi_channels"), list):
            csi_channels = list(fg_report["csi_channels"])
        if unique_bssids == 0:
            unique_bssids = int((fg_report.get("totals") or {}).get("unique_aps") or 0)
        # Inspect module JSONL for marks / rx_queue_peak / cleanup when not already extracted.
        mod_dir = bdir / "modules"
        if mod_dir.is_dir():
            rx_peaks: list[int] = []
            uart_drops: list[int] = []
            parser_errs: list[int] = []
            cleanup_events = 0
            for mp in sorted(mod_dir.glob("*.jsonl")):
                for line in mp.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    if rec.get("walk_event") == "mark" or rec.get("type") == "mark":
                        marks.append({
                            "tick": rec.get("tick", 0),
                            "elapsed_ms": rec.get("elapsed_ms", rec.get("tick", 0)),
                            "segment": rec.get("segment", rec.get("walk_segment", 0)),
                            "detail": rec.get("detail", ""),
                            "source": rec.get("source", "module_jsonl"),
                        })
                    if "rx_queue_peak" in rec and rec["rx_queue_peak"] is not None:
                        rx_peaks.append(int(rec["rx_queue_peak"]))
                    if "uart_dropped" in rec and rec["uart_dropped"] is not None:
                        uart_drops.append(int(rec["uart_dropped"]))
                    if "parser_errors" in rec and rec["parser_errors"] is not None:
                        parser_errs.append(int(rec["parser_errors"]))
                    if rec.get("type") == "radio_state" and rec.get("event") in ("stop-command", "worker-idle"):
                        cleanup_events += 1
            reliability.setdefault("rx_queue_peak_max", max(rx_peaks) if rx_peaks else 0)
            reliability.setdefault("uart_dropped_max_cumulative", max(uart_drops) if uart_drops else 0)
            reliability.setdefault("parser_errors_max", max(parser_errs) if parser_errs else 0)
            reliability.setdefault("radio_cleanup_logged", cleanup_events >= 2)
            reliability.setdefault("queue_cap_bytes", 4096)

    if manifest_data:
        if not marks and isinstance(manifest_data.get("marks"), list):
            marks = list(manifest_data["marks"])
        if "rx_queue_peak_max" not in reliability and "rx_queue_peak" in manifest_data:
            reliability["rx_queue_peak_max"] = manifest_data["rx_queue_peak"]
        if unique_bssids == 0 and "unique_bssids" in manifest_data:
            unique_bssids = int(manifest_data["unique_bssids"] or 0)

    # Ensure reliability always has canonical rx_queue_peak_max field for UI & tests.
    reliability.setdefault("rx_queue_peak_max", 0)
    reliability.setdefault("uart_dropped_max_cumulative", 0)
    reliability.setdefault("parser_errors_max", 0)
    reliability.setdefault("queue_cap_bytes", 4096)

    is_walk = bool(
        (bdir / "walk_manifest.json").is_file()
        or (bdir / "flippergotchi").is_dir()
        or manifest_data.get("mode") == "walk_survey"
        or summary_data.get("type") == "walk_survey_analysis"
        or marks
    )
    kind = "walk_survey" if (is_walk and not is_rc1_example) else "telemetry_session"
    title = (
        "Sanitized RC1 Sample Session (examples/rc1_sample_session)"
        if is_rc1_example
        else (f"Walk Survey: {bdir.name}" if kind == "walk_survey" else f"Telemetry Session: {bdir.name}")
    )
    try:
        rel_display = bdir.relative_to(allowed_root.resolve()).as_posix()
        if rel_display == ".":
            rel_display = bdir.name
    except ValueError:
        rel_display = bdir.name

    return {
        "id": session_id,
        "title": title,
        "kind": kind,
        "source": rel_display,
        "description": (
            manifest_data.get("description")
            or f"Offline {'Walk Survey' if kind == 'walk_survey' else 'FlipperGotchi telemetry'} bundle ({bdir.name})."
        ),
        "sample_rate_hz": None,
        "center_freq_hz": None,
        "has_iq": False,
        "has_walk_telemetry": True,
        "bursts": [],
        "metadata": {
            "manifest_file": manifest_file,
            "manifest_status": manifest_status,
            "manifest_errors": manifest_errors,
            "summary_file": summary_file,
            "manifest": manifest_data,
        },
        "walk_telemetry": {
            "manifest_file": manifest_file,
            "manifest_status": manifest_status,
            "manifest_errors": manifest_errors,
            "summary_file": summary_file,
            "unique_bssids": unique_bssids,
            "marks": marks,
            "mark_count": len(marks),
            "reliability": reliability,
            "discovery_curve": discovery_points,
            "rf_segments": rf_segments,
            "channels": channel_rows,
            "csi_channels": csi_channels,
            "totals": (fg_report or summary_data).get("totals", {}),
            "signal_model": (fg_report or summary_data).get("signal_model", {}),
        },
        "tags": (
            ["example", "rc1", "telemetry", "csi"]
            if is_rc1_example
            else (["walk-survey", "telemetry"] + (["marks"] if marks else []))
        ),
    }


def _safe_read_json(path: Path) -> dict[str, Any] | None:
    """Read a JSON object file defensively (tolerates concurrent atomic updates)."""
    try:
        raw = path.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _safe_read_json_any(path: Path) -> Any:
    """Read a JSON object or array defensively."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _parse_iso_utc(raw: Any) -> dt.datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    norm = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = dt.datetime.fromisoformat(norm)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _as_optional_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _as_optional_int(val: Any) -> int | None:
    if val is None or val == "" or isinstance(val, bool):
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _resolve_segment_file(bundle_dir: Path, seg_dir: Path | None, rel_ref: Any) -> Path | None:
    """Resolve a segment-relative or bundle-relative file strictly inside ``bundle_dir``."""
    if not rel_ref or not isinstance(rel_ref, str):
        return None
    ref = rel_ref.strip()
    if not ref:
        return None
    # Try bundle-relative first (e.g., "segments/seg_0001/segment_iq.json").
    try:
        cand = resolve_confined_path(bundle_dir, ref)
        if cand.is_file():
            return cand
    except PathTraversalError:
        return None
    # Then try segment-dir-relative (e.g., "segment_iq.json").
    if seg_dir is not None:
        try:
            cand2 = resolve_confined_path(seg_dir, ref)
            if cand2.is_file() and cand2.is_relative_to(bundle_dir.resolve()):
                return cand2
        except PathTraversalError:
            return None
    return None


_NON_IQ_JSON_NAMES = frozenset({
    "live_status.json",
    "observatory_summary.json",
    "segments_index.json",
    "segment_meta.json",
    "decode_result.json",
    "segment_decode.json",
    "cellular_summary.json",
    "segment_summary.json",
    "run_config.json",
    "device_state.json",
    "failures.json",
    "walk_manifest.json",
    "run_info.json",
    "manifest.json",
    "summary.json",
})


def _inspect_segmented_bundle(
    bundle_dir: Path,
    allowed_root: Path,
    *,
    summary_data: dict[str, Any] | None = None,
    live_raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Inspect a Sprint 4 segmented long-run observatory bundle (``segments_index.json`` + ``segments/seg_NNNN/``)."""
    bdir = bundle_dir.resolve()
    idx_path = bdir / "segments_index.json"
    segs_root = bdir / "segments"
    cfg_path = bdir / "run_config.json"

    idx_raw = _safe_read_json_any(idx_path) if idx_path.is_file() else None
    idx_doc: dict[str, Any] = idx_raw if isinstance(idx_raw, dict) else {}
    idx_list: list[dict[str, Any]] = []
    if isinstance(idx_raw, list):
        idx_list = [x for x in idx_raw if isinstance(x, dict)]
    elif isinstance(idx_doc.get("segments"), list):
        idx_list = [x for x in idx_doc["segments"] if isinstance(x, dict)]

    cfg_doc = _safe_read_json(cfg_path) or {}
    cfg_inner = cfg_doc.get("config") if isinstance(cfg_doc.get("config"), dict) else cfg_doc
    sum_doc = summary_data if isinstance(summary_data, dict) else {}
    live_doc = live_raw if isinstance(live_raw, dict) else {}
    decode_pipe = (
        live_doc.get("decode_pipeline")
        if isinstance(live_doc.get("decode_pipeline"), dict)
        else (
            live_doc.get("decode_queue")
            if isinstance(live_doc.get("decode_queue"), dict)
            else (
                sum_doc.get("decode_pipeline")
                if isinstance(sum_doc.get("decode_pipeline"), dict)
                else {}
            )
        )
    )
    budget_doc = (
        live_doc.get("budget")
        if isinstance(live_doc.get("budget"), dict)
        else (live_doc.get("storage") if isinstance(live_doc.get("storage"), dict) else {})
    )

    on_disk_seg_dirs: list[Path] = []
    if segs_root.is_dir():
        for child in sorted(segs_root.iterdir(), key=lambda p: p.name.lower()):
            if child.is_dir() and child.name.startswith("seg_"):
                c_res = child.resolve()
                if c_res.is_relative_to(bdir):
                    on_disk_seg_dirs.append(c_res)

    is_segmented = idx_path.is_file() or bool(on_disk_seg_dirs)

    # Merge indexed segments with any on-disk segments/seg_NNNN/ directories.
    segments: list[dict[str, Any]] = []
    seen_seg_dirs: set[Path] = set()
    latest_mtime_ns = _stat_fingerprint(idx_path)[0]

    def _collect_iq_sidecars(sdir: Path, explicit_ref: Any = None) -> list[Path]:
        found: list[Path] = []
        seen_p: set[Path] = set()
        if explicit_ref:
            p_exp = _resolve_segment_file(bdir, sdir, explicit_ref)
            if p_exp is not None:
                found.append(p_exp)
                seen_p.add(p_exp)
        for cand_name in ("segment_iq.json",):
            cp = sdir / cand_name
            if cp.is_file() and cp.resolve() not in seen_p:
                found.append(cp.resolve())
                seen_p.add(cp.resolve())
        for sub in (sdir / "captures", sdir, sdir / "sweep"):
            if not sub.is_dir():
                continue
            for jf in sorted(sub.glob("*.json"), key=lambda p: p.name.lower()):
                if jf.name in _NON_IQ_JSON_NAMES:
                    continue
                jf_res = jf.resolve()
                if jf_res in seen_p or not jf_res.is_relative_to(bdir):
                    continue
                meta_j = _safe_read_json(jf_res)
                if not meta_j:
                    continue
                iq_rel = meta_j.get("iq_file") or jf_res.with_suffix(".iq8").name
                try:
                    iq_p = resolve_confined_path(jf_res.parent, str(iq_rel))
                except PathTraversalError:
                    continue
                if iq_p.is_file():
                    found.append(jf_res)
                    seen_p.add(jf_res)
            if found and sub == (sdir / "captures"):
                break
        return found

    def _find_decode_file(sdir: Path | None, explicit_ref: Any = None) -> Path | None:
        if explicit_ref:
            p_exp = _resolve_segment_file(bdir, sdir, explicit_ref)
            if p_exp is not None:
                return p_exp
        if sdir is not None:
            for fn in (
                "decode_result.json",
                "cellular_summary.json",
                "segment_decode.json",
                "segment_summary.json",
                "observatory_summary.json",
            ):
                cand = sdir / fn
                if cand.is_file():
                    return cand.resolve()
        return None

    for seq_i, item in enumerate(idx_list):
        seg_id = str(item.get("segment_id") or f"seg_{seq_i + 1:04d}")
        seg_dir_ref = item.get("segment_dir") or item.get("dir") or item.get("path") or f"segments/{seg_id}"
        seg_dir_path: Path | None = None
        if isinstance(seg_dir_ref, str) and seg_dir_ref.strip():
            try:
                cand_d = resolve_confined_path(bdir, seg_dir_ref.strip())
                if cand_d.is_dir():
                    seg_dir_path = cand_d
                    seen_seg_dirs.add(cand_d)
            except PathTraversalError:
                seg_dir_path = None
        if seg_dir_path is None:
            cand_d2 = segs_root / seg_id
            if cand_d2.is_dir() and cand_d2.resolve().is_relative_to(bdir):
                seg_dir_path = cand_d2.resolve()
                seen_seg_dirs.add(seg_dir_path)

        iq_sidecars = _collect_iq_sidecars(seg_dir_path, item.get("iq_meta_file")) if seg_dir_path else []
        if not iq_sidecars and item.get("iq_meta_file"):
            p_single = _resolve_segment_file(bdir, seg_dir_path, item.get("iq_meta_file"))
            if p_single is not None:
                iq_sidecars = [p_single]
        dec_path = _find_decode_file(seg_dir_path, item.get("decode_file"))

        for fp in iq_sidecars:
            latest_mtime_ns = max(latest_mtime_ns, _stat_fingerprint(fp)[0])
        if dec_path is not None:
            latest_mtime_ns = max(latest_mtime_ns, _stat_fingerprint(dec_path)[0])

        inline_decode = None
        if isinstance(item.get("cellular_summary"), dict):
            inline_decode = item["cellular_summary"]
        elif isinstance(item.get("decode_result"), dict):
            inline_decode = item["decode_result"]
        elif isinstance(item.get("bursts"), list):
            inline_decode = {"segment_id": seg_id, "bursts": item["bursts"]}

        dec_status = str(item.get("decode_status") or ("completed" if (dec_path or inline_decode) else "pending")).lower()
        seg_bytes = _as_optional_int(item.get("bytes_on_disk"))
        if seg_bytes is None and seg_dir_path is not None:
            seg_bytes = sum(f.stat().st_size for f in seg_dir_path.rglob("*") if f.is_file())
        bursts_cnt = _as_optional_int(item.get("bursts_count"))
        if bursts_cnt is None:
            bursts_cnt = _as_optional_int(item.get("burst_count"))
        if bursts_cnt is None:
            bursts_cnt = 0
            for sc in iq_sidecars:
                m = _safe_read_json(sc) or {}
                bm = m.get("bursts")
                bursts_cnt += len(bm) if isinstance(bm, list) and bm else 1

        rel_dir = (
            seg_dir_path.relative_to(bdir).as_posix()
            if seg_dir_path is not None
            else str(seg_dir_ref)
        )
        segments.append({
            "segment_id": seg_id,
            "segment_index": _as_optional_int(item.get("segment_index")) or (seq_i + 1),
            "segment_dir": rel_dir,
            "cycle_index": _as_optional_int(item.get("cycle_index")) or 1,
            "freq_mhz": _as_optional_float(item.get("freq_mhz")),
            "rate_msps": _as_optional_int(item.get("rate_msps")),
            "bursts_count": int(bursts_cnt),
            "decode_status": dec_status,
            "bytes_on_disk": int(seg_bytes or 0),
            "lte_pci_detected": int(item.get("lte_pci_detected") or 0),
            "lte_mib_decoded": int(item.get("lte_mib_decoded") or 0),
            "nr_pci_detected": int(item.get("nr_pci_detected") or 0),
            "nr_mib_decoded": int(item.get("nr_mib_decoded") or 0),
            "created_at_utc": item.get("created_at_utc"),
            "decoded_at_utc": item.get("decoded_at_utc"),
            "has_predecoded": bool(dec_path is not None or inline_decode is not None),
            "_iq_sidecars": iq_sidecars,
            "_decode_path": dec_path,
            "_inline_decode": inline_decode,
        })

    # Include any unindexed on-disk segments/seg_NNNN/ directories (e.g., mid-crash recovery).
    for sdir in on_disk_seg_dirs:
        if sdir in seen_seg_dirs:
            continue
        seg_id = sdir.name
        smeta = _safe_read_json(sdir / "segment_meta.json") or {}
        iq_sidecars = _collect_iq_sidecars(sdir, smeta.get("iq_meta_file"))
        dec_path = _find_decode_file(sdir, smeta.get("decode_file"))
        for fp in iq_sidecars:
            latest_mtime_ns = max(latest_mtime_ns, _stat_fingerprint(fp)[0])
        if dec_path is not None:
            latest_mtime_ns = max(latest_mtime_ns, _stat_fingerprint(dec_path)[0])
        seg_bytes = sum(f.stat().st_size for f in sdir.rglob("*") if f.is_file())
        bursts_cnt = _as_optional_int(smeta.get("bursts_count"))
        if bursts_cnt is None:
            bursts_cnt = 0
            for sc in iq_sidecars:
                m = _safe_read_json(sc) or {}
                bm = m.get("bursts")
                bursts_cnt += len(bm) if isinstance(bm, list) and bm else 1
        dec_doc = _safe_read_json(dec_path) if dec_path is not None else None
        dec_status = str(smeta.get("decode_status") or ("completed" if dec_path is not None else "pending")).lower()
        segments.append({
            "segment_id": seg_id,
            "segment_index": _as_optional_int(smeta.get("segment_index")) or (len(segments) + 1),
            "segment_dir": sdir.relative_to(bdir).as_posix(),
            "cycle_index": _as_optional_int(smeta.get("cycle_index")) or 1,
            "freq_mhz": _as_optional_float(smeta.get("freq_mhz")),
            "rate_msps": _as_optional_int(smeta.get("rate_msps")),
            "bursts_count": int(bursts_cnt),
            "decode_status": dec_status,
            "bytes_on_disk": int(seg_bytes),
            "lte_pci_detected": int((dec_doc or smeta).get("lte_pci_detected") or 0),
            "lte_mib_decoded": int((dec_doc or smeta).get("lte_mib_decoded") or 0),
            "nr_pci_detected": int((dec_doc or smeta).get("nr_pci_detected") or 0),
            "nr_mib_decoded": int((dec_doc or smeta).get("nr_mib_decoded") or 0),
            "created_at_utc": smeta.get("created_at_utc"),
            "decoded_at_utc": (dec_doc or smeta).get("decoded_at_utc"),
            "has_predecoded": dec_path is not None,
            "_iq_sidecars": iq_sidecars,
            "_decode_path": dec_path,
            "_inline_decode": None,
        })

    seg_count_derived = len(segments)
    seg_decoded_derived = sum(1 for s in segments if s["decode_status"] in ("completed", "decoded", "done", "ok"))
    seg_deferred_derived = sum(1 for s in segments if s["decode_status"] in ("deferred", "skipped", "capture_only"))
    seg_pending_derived = max(0, seg_count_derived - seg_decoded_derived - seg_deferred_derived)

    segments_count = _as_optional_int(
        _first_not_none(
            live_doc, "segments_count", "segment_count",
            default=_first_not_none(
                idx_doc, "segments_count", "segment_count",
                default=_first_not_none(sum_doc, "segments_count", "segment_count", default=None),
            ),
        )
    )
    if segments_count is None:
        segments_count = seg_count_derived
    else:
        segments_count = max(segments_count, seg_count_derived)

    segments_decoded = _as_optional_int(
        _first_not_none(
            live_doc, "segments_decoded", "decode_segments_completed",
            default=_first_not_none(
                decode_pipe, "decode_segments_completed", "segments_completed",
                default=_first_not_none(idx_doc, "segments_decoded", default=None),
            ),
        )
    )
    if segments_decoded is None:
        segments_decoded = seg_decoded_derived

    segments_deferred = _as_optional_int(
        _first_not_none(
            live_doc, "segments_deferred", "decode_backpressure_deferred",
            default=_first_not_none(
                decode_pipe, "decode_backpressure_deferred",
                default=_first_not_none(idx_doc, "segments_deferred", default=None),
            ),
        )
    )
    if segments_deferred is None:
        segments_deferred = seg_deferred_derived

    segments_pending = _as_optional_int(
        _first_not_none(
            live_doc, "segments_pending",
            default=_first_not_none(idx_doc, "segments_pending", default=None),
        )
    )
    if segments_pending is None:
        segments_pending = seg_pending_derived

    total_bursts = _as_optional_int(_first_not_none(idx_doc, "total_bursts", default=None))
    if total_bursts is None:
        total_bursts = sum(int(s["bursts_count"]) for s in segments)

    disk_used_bytes = _as_optional_int(
        _first_not_none(
            live_doc, "disk_used_bytes", "disk_bytes",
            default=_first_not_none(
                budget_doc, "disk_used_bytes", "disk_bytes",
                default=_first_not_none(idx_doc, "disk_used_bytes", "disk_bytes", default=None),
            ),
        )
    )
    disk_used_mb = _as_optional_float(
        _first_not_none(
            live_doc, "disk_used_mb",
            default=_first_not_none(
                budget_doc, "disk_used_mb",
                default=_first_not_none(idx_doc, "disk_used_mb", default=None),
            ),
        )
    )
    if disk_used_bytes is None and disk_used_mb is not None:
        disk_used_bytes = int(round(disk_used_mb * 1024.0 * 1024.0))
    elif disk_used_bytes is None and is_segmented:
        disk_used_bytes = sum(int(s["bytes_on_disk"]) for s in segments)
        if disk_used_bytes == 0:
            try:
                disk_used_bytes = sum(f.stat().st_size for f in bdir.rglob("*") if f.is_file())
            except OSError:
                disk_used_bytes = 0
    if disk_used_mb is None and disk_used_bytes is not None:
        disk_used_mb = round(disk_used_bytes / (1024.0 * 1024.0), 4)

    max_disk_mb = _as_optional_float(
        _first_not_none(
            live_doc, "max_disk_mb", "disk_budget_mb",
            default=_first_not_none(
                budget_doc, "max_disk_mb", "disk_budget_mb",
                default=_first_not_none(
                    idx_doc, "max_disk_mb", "disk_budget_mb",
                    default=_first_not_none(cfg_inner, "max_disk_mb", "disk_budget_mb", default=None),
                ),
            ),
        )
    )
    disk_usage_pct = (
        round((float(disk_used_mb) / float(max_disk_mb)) * 100.0, 2)
        if (disk_used_mb is not None and max_disk_mb is not None and max_disk_mb > 0.0)
        else None
    )

    elapsed_s = _as_optional_float(
        _first_not_none(
            live_doc, "elapsed_s", "elapsed_runtime_s",
            default=_first_not_none(
                budget_doc, "elapsed_s",
                default=_first_not_none(
                    idx_doc, "elapsed_s", "elapsed_runtime_s",
                    default=_first_not_none(sum_doc, "elapsed_s", default=None),
                ),
            ),
        )
    )
    if elapsed_s is None:
        t_start = _parse_iso_utc(_first_not_none(live_doc, "started_at_utc", default=sum_doc.get("started_at_utc")))
        t_end = _parse_iso_utc(
            _first_not_none(
                live_doc, "finished_at_utc", "updated_at_utc",
                default=_first_not_none(sum_doc, "finished_at_utc", default=None),
            )
        )
        if t_start is not None and t_end is not None and t_end >= t_start:
            elapsed_s = round((t_end - t_start).total_seconds(), 2)

    duration_s = _as_optional_float(
        _first_not_none(
            live_doc, "duration_s", "duration_budget_s",
            default=_first_not_none(
                budget_doc, "duration_s",
                default=_first_not_none(
                    idx_doc, "duration_s", "duration_budget_s",
                    default=_first_not_none(cfg_inner, "duration_s", default=None),
                ),
            ),
        )
    )

    decode_mode = _first_not_none(
        live_doc, "decode_mode",
        default=_first_not_none(
            decode_pipe, "decode_mode",
            default=_first_not_none(
                idx_doc, "decode_mode",
                default=_first_not_none(cfg_inner, "decode_mode", default=None),
            ),
        ),
    )
    decode_queue_max = _as_optional_int(
        _first_not_none(
            live_doc, "decode_queue_max",
            default=_first_not_none(
                decode_pipe, "decode_queue_max", "queue_max",
                default=_first_not_none(cfg_inner, "decode_queue_max", default=None),
            ),
        )
    )
    decode_queue_depth = _as_optional_int(
        _first_not_none(
            live_doc, "decode_queue_depth",
            default=_first_not_none(decode_pipe, "decode_queue_depth", "queue_depth", default=None),
        )
    )
    if decode_queue_depth is None:
        decode_queue_depth = segments_pending if is_segmented else 0

    decode_queue_high_water = _as_optional_int(
        _first_not_none(
            live_doc, "decode_queue_high_water",
            default=_first_not_none(decode_pipe, "decode_queue_high_water", "high_water", default=None),
        )
    )
    if decode_queue_high_water is None:
        decode_queue_high_water = decode_queue_depth

    decode_segments_queued = _as_optional_int(
        _first_not_none(
            live_doc, "decode_segments_queued",
            default=_first_not_none(decode_pipe, "decode_segments_queued", default=None),
        )
    )
    if decode_segments_queued is None:
        decode_segments_queued = segments_count

    decode_segments_completed = _as_optional_int(
        _first_not_none(
            live_doc, "decode_segments_completed",
            default=_first_not_none(decode_pipe, "decode_segments_completed", default=None),
        )
    )
    if decode_segments_completed is None:
        decode_segments_completed = segments_decoded

    decode_backpressure_waits = _as_optional_int(
        _first_not_none(
            live_doc, "decode_backpressure_waits",
            default=_first_not_none(decode_pipe, "decode_backpressure_waits", default=0),
        )
    ) or 0
    decode_backpressure_deferred = _as_optional_int(
        _first_not_none(
            live_doc, "decode_backpressure_deferred",
            default=_first_not_none(decode_pipe, "decode_backpressure_deferred", default=segments_deferred),
        )
    ) or 0

    phase_mode = _first_not_none(
        live_doc, "phase_mode",
        default=_first_not_none(
            idx_doc, "phase_mode",
            default=_first_not_none(
                sum_doc, "phase_mode",
                default=_first_not_none(cfg_inner, "phase_mode", default=None),
            ),
        ),
    )
    jitter_min_ms = _as_optional_float(
        _first_not_none(live_doc, "jitter_min_ms", default=_first_not_none(cfg_inner, "jitter_min_ms", default=None))
    )
    jitter_max_ms = _as_optional_float(
        _first_not_none(live_doc, "jitter_max_ms", default=_first_not_none(cfg_inner, "jitter_max_ms", default=None))
    )
    budget_stop_reason = _first_not_none(
        live_doc, "budget_stop_reason",
        default=_first_not_none(idx_doc, "budget_stop_reason", default=sum_doc.get("budget_stop_reason")),
    )
    exp_meta = _first_not_none(
        live_doc, "experiment_metadata",
        default=_first_not_none(idx_doc, "experiment_metadata", default=sum_doc.get("experiment_metadata")),
    )

    return {
        "is_segmented": is_segmented,
        "index_file": "segments_index.json" if idx_path.is_file() else None,
        "index_doc": idx_doc,
        "segment_count": int(segments_count),
        "segments_count": int(segments_count),
        "segments_decoded": int(segments_decoded),
        "segments_pending": int(segments_pending),
        "segments_deferred": int(segments_deferred),
        "total_bursts": int(total_bursts),
        "elapsed_s": round(elapsed_s, 2) if elapsed_s is not None else None,
        "duration_s": round(duration_s, 2) if duration_s is not None else None,
        "duration_budget_s": round(duration_s, 2) if duration_s is not None else None,
        "disk_used_bytes": disk_used_bytes,
        "disk_used_mb": round(disk_used_mb, 4) if disk_used_mb is not None else None,
        "max_disk_mb": round(max_disk_mb, 3) if max_disk_mb is not None else None,
        "disk_budget_mb": round(max_disk_mb, 3) if max_disk_mb is not None else None,
        "disk_usage_pct": disk_usage_pct,
        "budget_stop_reason": budget_stop_reason,
        "decode_mode": str(decode_mode) if decode_mode is not None else None,
        "decode_queue_max": decode_queue_max,
        "decode_queue_depth": int(decode_queue_depth),
        "decode_queue_high_water": int(decode_queue_high_water),
        "decode_segments_queued": int(decode_segments_queued),
        "decode_segments_completed": int(decode_segments_completed),
        "decode_backpressure_waits": int(decode_backpressure_waits),
        "decode_backpressure_deferred": int(decode_backpressure_deferred),
        "phase_mode": str(phase_mode) if phase_mode is not None else None,
        "jitter_min_ms": jitter_min_ms,
        "jitter_max_ms": jitter_max_ms,
        "experiment_metadata": exp_meta if isinstance(exp_meta, dict) else None,
        "segments": segments,
        "latest_mtime_ns": latest_mtime_ns,
    }


def _public_segmented_summary(seg_info: dict[str, Any]) -> dict[str, Any]:
    """Strip internal path objects from ``_inspect_segmented_bundle`` for JSON serialization."""
    pub_segs = [
        {k: v for k, v in s.items() if not k.startswith("_")}
        for s in seg_info.get("segments", [])
    ]
    return {
        "is_segmented": bool(seg_info["is_segmented"]),
        "index_file": seg_info["index_file"],
        "segment_count": seg_info["segment_count"],
        "segments_count": seg_info["segments_count"],
        "segments_decoded": seg_info["segments_decoded"],
        "segments_pending": seg_info["segments_pending"],
        "segments_deferred": seg_info["segments_deferred"],
        "total_bursts": seg_info["total_bursts"],
        "elapsed_s": seg_info["elapsed_s"],
        "duration_s": seg_info["duration_s"],
        "duration_budget_s": seg_info["duration_budget_s"],
        "disk_used_bytes": seg_info["disk_used_bytes"],
        "disk_used_mb": seg_info["disk_used_mb"],
        "max_disk_mb": seg_info["max_disk_mb"],
        "disk_budget_mb": seg_info["disk_budget_mb"],
        "disk_usage_pct": seg_info["disk_usage_pct"],
        "budget_stop_reason": seg_info["budget_stop_reason"],
        "decode_mode": seg_info["decode_mode"],
        "decode_queue_max": seg_info["decode_queue_max"],
        "decode_queue_depth": seg_info["decode_queue_depth"],
        "decode_queue_high_water": seg_info["decode_queue_high_water"],
        "decode_segments_queued": seg_info["decode_segments_queued"],
        "decode_segments_completed": seg_info["decode_segments_completed"],
        "decode_backpressure_waits": seg_info["decode_backpressure_waits"],
        "decode_backpressure_deferred": seg_info["decode_backpressure_deferred"],
        "phase_mode": seg_info["phase_mode"],
        "jitter_min_ms": seg_info["jitter_min_ms"],
        "jitter_max_ms": seg_info["jitter_max_ms"],
        "experiment_metadata": seg_info["experiment_metadata"],
        "segments": pub_segs,
    }


def _collect_predecoded_cellular_from_bundle(
    bdir: Path,
    allowed_root: Path,
    summary_data: dict[str, Any],
    seg_info: dict[str, Any],
) -> dict[str, Any] | None:
    """Collect pre-decoded per-burst cellular records from disk (segments / summary / cellular_summary)."""
    sources: list[str] = []
    pre_bursts: list[dict[str, Any]] = []
    pending_segments = 0
    completed_segments = 0

    def _rel(p: Path) -> str:
        try:
            return p.resolve().relative_to(allowed_root.resolve()).as_posix()
        except ValueError:
            return p.name

    # 1. Segmented bundle decode_result.json / cellular_summary.json / inline segment decodes.
    if seg_info.get("is_segmented"):
        for seg in seg_info.get("segments", []):
            seg_id = seg["segment_id"]
            dec_path: Path | None = seg.get("_decode_path")
            inline_dec = seg.get("_inline_decode")
            dec_doc = _safe_read_json(dec_path) if dec_path is not None else inline_dec
            if isinstance(dec_doc, dict):
                seg_bursts = dec_doc.get("bursts")
                if not isinstance(seg_bursts, list) and isinstance(dec_doc.get("captures"), dict):
                    seg_bursts = dec_doc["captures"].get("bursts")
                if isinstance(seg_bursts, list):
                    completed_segments += 1
                    sources.append(_rel(dec_path) if dec_path is not None else f"segments_index.json:{seg_id}")
                    for br in seg_bursts:
                        if isinstance(br, dict):
                            bc = dict(br)
                            bc.setdefault("segment_id", seg_id)
                            pre_bursts.append(bc)
                    continue
            if seg.get("decode_status") not in ("completed", "decoded", "done", "ok"):
                pending_segments += 1
        if pre_bursts:
            return {
                "sources": sources,
                "bursts": pre_bursts,
                "predecoded_summary": None,
                "partial": pending_segments > 0,
                "pending_segments": pending_segments,
                "completed_segments": completed_segments,
            }

    # 2. Bundle-level cellular_summary.json.
    cell_sum_path = bdir / "cellular_summary.json"
    if cell_sum_path.is_file():
        cs_doc = _safe_read_json(cell_sum_path)
        if isinstance(cs_doc, dict) and isinstance(cs_doc.get("bursts"), list) and cs_doc["bursts"]:
            return {
                "sources": [_rel(cell_sum_path)],
                "bursts": [dict(b) for b in cs_doc["bursts"] if isinstance(b, dict)],
                "predecoded_summary": cs_doc,
                "partial": False,
                "pending_segments": 0,
                "completed_segments": 1,
            }

    # 3. observatory_summary.json -> cellular_summary or captures.bursts.
    if isinstance(summary_data.get("cellular_summary"), dict):
        cs_inline = summary_data["cellular_summary"]
        if isinstance(cs_inline.get("bursts"), list) and cs_inline["bursts"]:
            return {
                "sources": [_rel(bdir / "observatory_summary.json")],
                "bursts": [dict(b) for b in cs_inline["bursts"] if isinstance(b, dict)],
                "predecoded_summary": cs_inline,
                "partial": False,
                "pending_segments": 0,
                "completed_segments": 1,
            }

    caps = summary_data.get("captures") if isinstance(summary_data.get("captures"), dict) else {}
    cap_bursts = caps.get("bursts")
    if isinstance(cap_bursts, list) and cap_bursts:
        valid_bursts = [
            dict(b)
            for b in cap_bursts
            if isinstance(b, dict) and (isinstance(b.get("lte"), dict) or isinstance(b.get("nr"), dict) or "verdict" in b)
        ]
        if valid_bursts:
            return {
                "sources": [_rel(bdir / "observatory_summary.json")],
                "bursts": valid_bursts,
                "predecoded_summary": None,
                "partial": False,
                "pending_segments": 0,
                "completed_segments": 1,
            }

    return None


def _normalize_predecoded_rat_entry(
    raw: dict[str, Any] | None,
    *,
    rat: str,
    fc_mhz: float,
    burst_notches: int,
    burst_spur_supp_db: float,
    target_motion: str,
    carrier_center_offset_hz: float,
    doppler_hz: float,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Normalize a pre-decoded LTE/NR burst entry into UI format + consensus observation dict."""
    if not isinstance(raw, dict):
        return None, None
    detected = bool(raw.get("detected", False))
    mib_decoded = bool(raw.get("mib_decoded", False))
    pss_detected = bool(raw.get("pss_detected", detected))
    sss_detected = bool(raw.get("sss_detected", detected))
    cfo_raw = raw.get("cfo_hz_aligned") if (rat == "nr" and raw.get("cfo_hz_aligned") is not None) else raw.get("cfo_hz")
    if cfo_raw is None:
        cfo_raw = raw.get("apparent_cfo_hz")
    cfo_val = float(cfo_raw) if (detected and cfo_raw is not None) else None
    decomp = build_cfo_decomposition(
        cfo_val,
        fc_mhz,
        carrier_center_offset_hz=carrier_center_offset_hz,
        doppler_hz=doppler_hz,
        target_motion=target_motion,
    )
    mib = raw.get("mib") if isinstance(raw.get("mib"), dict) else {}
    sfn = mib.get("sfn") if "sfn" in mib else raw.get("sfn")
    notches = int(_first_not_none(raw, "notches_applied", default=burst_notches) or 0)
    supp_db = round(float(_first_not_none(raw, "spur_suppression_db", default=burst_spur_supp_db) or 0.0), 2)

    if rat == "lte":
        dl_bw = mib.get("dl_bw_mhz") if "dl_bw_mhz" in mib else raw.get("dl_bw_mhz")
        ports = _first_not_none(raw, "num_tx_ports", "tx_ports", default=mib.get("num_tx_ports"))
        verdict = (
            "lte_mib_decoded"
            if mib_decoded
            else ("lte_cell_detected" if detected else "no_indoor_decode")
        )
        ui_entry = {
            "detected": detected,
            "pss_detected": pss_detected,
            "sss_detected": sss_detected,
            "mib_decoded": mib_decoded,
            "pci": raw.get("pci"),
            "nid1": raw.get("nid1"),
            "nid2": raw.get("nid2"),
            "subframe": raw.get("subframe"),
            "sfn": sfn,
            "dl_bw_mhz": dl_bw,
            "num_tx_ports": ports,
            "tx_ports": ports,
            "pbch_equalizer": raw.get("pbch_equalizer"),
            "notches_applied": notches,
            "spur_suppression_db": supp_db,
            "cfo_hz": float(cfo_raw or 0.0),
            "apparent_cfo_hz": decomp["apparent_cfo_hz"],
            "apparent_ppm": decomp["apparent_ppm"],
            "xtal_ppm": decomp["estimated_rx_xtal_ppm"],
            "cfo_decomposition": decomp,
            "rx_xtal_vs_center_vs_doppler": decomp["rx_xtal_vs_center_vs_doppler"],
            "pss_papr_db": float(raw.get("pss_papr_db") or 0.0),
            "pss_corr_mag": float(raw.get("pss_corr_mag") or 0.0),
            "sss_score": float(raw.get("sss_score") or 0.0),
            "verdict": verdict,
        }
        lte_mib_norm: dict[str, Any] | None = None
        if mib_decoded:
            lte_mib_norm = dict(mib) if mib else {}
            if sfn is not None:
                lte_mib_norm.setdefault("sfn", int(sfn))
            lte_mib_norm.setdefault("dl_bw_mhz", float(dl_bw) if dl_bw is not None else 10.0)
            lte_mib_norm.setdefault("num_tx_ports", ports)
            lte_mib_norm.setdefault("phich_duration", 0)
            lte_mib_norm.setdefault("phich_resource", 0)
        cons_obs = {
            "detected": detected,
            "mib_decoded": mib_decoded,
            "pci": raw.get("pci"),
            "cfo_hz": float(cfo_raw or 0.0),
            "num_tx_ports": ports,
            "mib": lte_mib_norm,
        }
        return ui_entry, cons_obs

    scs_khz = mib.get("scs_common_khz") if "scs_common_khz" in mib else raw.get("scs_common_khz")
    verdict = (
        "nr_mib_decoded"
        if mib_decoded
        else ("nr_cell_detected" if detected else "no_indoor_decode")
    )
    ui_entry = {
        "detected": detected,
        "pss_detected": pss_detected,
        "sss_detected": sss_detected,
        "mib_decoded": mib_decoded,
        "pci": raw.get("pci"),
        "nid1": raw.get("nid1"),
        "nid2": raw.get("nid2"),
        "sfn": sfn,
        "scs_common_khz": scs_khz,
        "tx_ports": None,
        "pbch_equalizer": raw.get("pbch_equalizer"),
        "notches_applied": notches,
        "spur_suppression_db": supp_db,
        "cfo_hz": float(cfo_raw or 0.0),
        "apparent_cfo_hz": decomp["apparent_cfo_hz"],
        "apparent_ppm": decomp["apparent_ppm"],
        "xtal_ppm": decomp["estimated_rx_xtal_ppm"],
        "cfo_decomposition": decomp,
        "rx_xtal_vs_center_vs_doppler": decomp["rx_xtal_vs_center_vs_doppler"],
        "pss_papr_db": float(raw.get("pss_papr_db") or 0.0),
        "pss_corr_mag": float(raw.get("pss_corr_mag") or 0.0),
        "sss_score": float(raw.get("sss_score") or 0.0),
        "verdict": verdict,
    }
    nr_mib_norm: dict[str, Any] | None = None
    if mib_decoded:
        nr_mib_norm = dict(mib) if mib else {}
        if sfn is not None:
            nr_mib_norm.setdefault("sfn", int(sfn))
        nr_mib_norm.setdefault("scs_common_khz", int(scs_khz) if scs_khz is not None else 15)
        nr_mib_norm.setdefault("ssb_subcarrier_offset", 0)
        nr_mib_norm.setdefault("dmrs_type_a_pos", 2)
        nr_mib_norm.setdefault("pdcch_cfg_sib1", 0)
    cons_obs = {
        "detected": detected,
        "mib_decoded": mib_decoded,
        "pci": raw.get("pci"),
        "cfo_hz": float(cfo_raw or 0.0),
        "cfo_hz_aligned": float(cfo_raw or 0.0),
        "mib": nr_mib_norm,
    }
    return ui_entry, cons_obs


def _build_cellular_from_predecoded(
    sess: dict[str, Any],
    predecoded: dict[str, Any],
    *,
    standard: str,
    max_cfo_hz: float,
    decimator: str,
    remove_dc: bool,
    notch_spurs: bool,
    target_motion: str,
    carrier_center_offset_hz: float,
    doppler_hz: float,
) -> dict[str, Any] | None:
    """Construct a full ``fg-observatory-cellular-v2`` response from pre-decoded disk records (0 DSP CPU)."""
    raw_bursts = predecoded.get("bursts")
    if not isinstance(raw_bursts, list) or not raw_bursts:
        return None

    t_start = time.monotonic()
    rows: list[dict[str, Any]] = []
    decoded_cfos_hz: list[float] = []
    decoded_xtal_ppms: list[float] = []
    unique_pcis: list[str] = []
    tx_ports_set: set[int] = set()
    total_notches = 0
    max_spur_supp_db = 0.0

    lte_raw_obs: list[dict[str, Any]] = []
    lte_obs_freqs_mhz: list[float] = []
    nr_raw_obs: list[dict[str, Any]] = []
    nr_obs_freqs_mhz: list[float] = []

    sess_fc_mhz = (float(sess["center_freq_hz"]) / 1e6) if sess.get("center_freq_hz") else 0.0

    for b_idx, br in enumerate(raw_bursts):
        if not isinstance(br, dict):
            continue
        fc_mhz = float(
            _first_not_none(
                br, "center_freq_mhz", "freq_mhz",
                default=(float(br["center_freq_hz"]) / 1e6 if br.get("center_freq_hz") else sess_fc_mhz),
            )
            or 0.0
        )
        spec_d = br.get("spectrum") if isinstance(br.get("spectrum"), dict) else {}
        iqe_d = br.get("iq_explorer") if isinstance(br.get("iq_explorer"), dict) else {}
        nsc_d = br.get("noise_spur_clipping") if isinstance(br.get("noise_spur_clipping"), dict) else {}
        spur_d = br.get("spur_mitigation") if isinstance(br.get("spur_mitigation"), dict) else {}

        burst_notches = int(_first_not_none(br, "notches_applied", default=spur_d.get("notches_applied", 0)) or 0)
        burst_spur_supp_db = float(
            _first_not_none(br, "spur_suppression_db", default=spur_d.get("spur_suppression_db", 0.0)) or 0.0
        )
        burst_dc_removed = float(
            _first_not_none(br, "dc_removed_mag", default=spur_d.get("dc_removed_mag", 0.0)) or 0.0
        )
        total_notches += burst_notches
        if burst_spur_supp_db > max_spur_supp_db:
            max_spur_supp_db = burst_spur_supp_db

        raw_lte = br.get("lte") if isinstance(br.get("lte"), dict) else None
        raw_nr = br.get("nr") if isinstance(br.get("nr"), dict) else None
        # Also handle compact flat cellular_summary rows (standard/pci/sfn/cfo_hz without nested lte/nr).
        if raw_lte is None and raw_nr is None and br.get("standard") in ("LTE", "NR"):
            flat_det = br.get("pci") is not None
            flat_mib = str(br.get("mib_status", "")).upper().startswith("CRC") or "mib" in str(br.get("verdict", ""))
            flat_obj = {
                "detected": flat_det,
                "pss_detected": flat_det or str(br.get("pss_status", "")).upper() in ("OK", "PASS"),
                "sss_detected": flat_det,
                "mib_decoded": flat_mib,
                "pci": br.get("pci"),
                "sfn": br.get("sfn"),
                "dl_bw_mhz": br.get("bw_mhz"),
                "scs_common_khz": br.get("scs_common_khz"),
                "tx_ports": br.get("tx_ports"),
                "pbch_equalizer": br.get("pbch_equalizer"),
                "cfo_hz": _first_not_none(br, "apparent_cfo_hz", "cfo_hz", default=0.0),
            }
            if br["standard"] == "LTE":
                raw_lte = flat_obj
            else:
                raw_nr = flat_obj

        lte_res: dict[str, Any] | None = None
        nr_res: dict[str, Any] | None = None
        if standard in ("both", "lte") and raw_lte is not None:
            lte_res, l_obs = _normalize_predecoded_rat_entry(
                raw_lte,
                rat="lte",
                fc_mhz=fc_mhz,
                burst_notches=burst_notches,
                burst_spur_supp_db=burst_spur_supp_db,
                target_motion=target_motion,
                carrier_center_offset_hz=carrier_center_offset_hz,
                doppler_hz=doppler_hz,
            )
            if l_obs is not None:
                lte_raw_obs.append(l_obs)
                if fc_mhz > 0.0:
                    lte_obs_freqs_mhz.append(fc_mhz)
        if standard in ("both", "nr") and raw_nr is not None:
            nr_res, n_obs = _normalize_predecoded_rat_entry(
                raw_nr,
                rat="nr",
                fc_mhz=fc_mhz,
                burst_notches=burst_notches,
                burst_spur_supp_db=burst_spur_supp_db,
                target_motion=target_motion,
                carrier_center_offset_hz=carrier_center_offset_hz,
                doppler_hz=doppler_hz,
            )
            if n_obs is not None:
                nr_raw_obs.append(n_obs)
                if fc_mhz > 0.0:
                    nr_obs_freqs_mhz.append(fc_mhz)

        chosen_std = "none"
        chosen: dict[str, Any] | None = None
        if lte_res and lte_res["mib_decoded"]:
            chosen_std, chosen = "LTE", lte_res
        elif nr_res and nr_res["mib_decoded"]:
            chosen_std, chosen = "NR", nr_res
        elif lte_res and lte_res["detected"]:
            chosen_std, chosen = "LTE", lte_res
        elif nr_res and nr_res["detected"]:
            chosen_std, chosen = "NR", nr_res

        if chosen is not None:
            verdict = chosen["verdict"]
            pci = chosen["pci"]
            sfn = chosen["sfn"]
            bw_mhz = chosen.get("dl_bw_mhz") if chosen_std == "LTE" else None
            tx_ports = chosen.get("tx_ports")
            pbch_eq = chosen.get("pbch_equalizer")
            cfo_hz = chosen["cfo_hz"]
            apparent_cfo_hz = chosen.get("apparent_cfo_hz")
            apparent_ppm = chosen.get("apparent_ppm")
            xtal_ppm = chosen.get("xtal_ppm")
            cfo_decomp = chosen["cfo_decomposition"]
            pss_status = "OK"
            sss_status = f"OK ({chosen['sss_score']:.2f})"
            mib_status = "CRC OK" if chosen["mib_decoded"] else "NO MIB"
            tag = f"{chosen_std} PCI {pci}"
            if tag not in unique_pcis:
                unique_pcis.append(tag)
            if tx_ports is not None:
                tx_ports_set.add(int(tx_ports))
            if apparent_cfo_hz is not None:
                decoded_cfos_hz.append(float(apparent_cfo_hz))
            if xtal_ppm is not None:
                decoded_xtal_ppms.append(float(xtal_ppm))
        else:
            verdict = "no_indoor_decode"
            pci = None
            sfn = None
            bw_mhz = None
            tx_ports = None
            pbch_eq = None
            ref = lte_res or nr_res or {}
            cfo_hz = ref.get("cfo_hz")
            apparent_cfo_hz = None
            apparent_ppm = None
            xtal_ppm = None
            cfo_decomp = build_cfo_decomposition(
                None,
                fc_mhz,
                carrier_center_offset_hz=carrier_center_offset_hz,
                doppler_hz=doppler_hz,
                target_motion=target_motion,
            )
            pss_status = "PASS" if ref.get("pss_detected") else "MISS"
            sss_status = f"{float(ref.get('sss_score') or 0.0):.2f}"
            mib_status = "NONE"

        row_item: dict[str, Any] = {
            "burst_index": b_idx,
            "seq": int(br.get("seq", b_idx)),
            "ts_us": int(br.get("ts_us", 0)),
            "capture_us": int(br.get("capture_us", 0)),
            "gap_us": int(br.get("gap_us", 0)),
            "sample_count": int(_first_not_none(br, "sample_count", "samples", default=0) or 0),
            "center_freq_mhz": round(fc_mhz, 3),
            "spectrum_snr_db": round(float(_first_not_none(br, "spectrum_snr_db", default=spec_d.get("snr_db", 0.0)) or 0.0), 2),
            "dc_offset_mag": round(float(_first_not_none(br, "dc_offset_mag", default=iqe_d.get("dc_offset_mag", 0.0)) or 0.0), 2),
            "dc_removed_mag": round(burst_dc_removed, 4),
            "clipping_pct": round(float(_first_not_none(br, "clipping_pct", default=nsc_d.get("clipping_pct", 0.0)) or 0.0), 4),
            "notches_applied": burst_notches,
            "spur_suppression_db": round(burst_spur_supp_db, 2),
            "standard": chosen_std,
            "pci": pci,
            "sfn": sfn,
            "bw_mhz": bw_mhz,
            "tx_ports": tx_ports,
            "pbch_equalizer": pbch_eq,
            "scs_common_khz": (nr_res.get("scs_common_khz") if chosen_std == "NR" and nr_res else None),
            "cfo_hz": cfo_hz,
            "apparent_cfo_hz": apparent_cfo_hz,
            "apparent_ppm": apparent_ppm,
            "xtal_ppm": xtal_ppm,
            "cfo_decomposition": cfo_decomp,
            "rx_xtal_vs_center_vs_doppler": cfo_decomp["rx_xtal_vs_center_vs_doppler"],
            "pss_status": pss_status,
            "sss_status": sss_status,
            "mib_status": mib_status,
            "verdict": verdict,
            "lte": lte_res,
            "nr": nr_res,
        }
        if br.get("segment_id"):
            row_item["segment_id"] = str(br["segment_id"])
        rows.append(row_item)

    if not rows:
        return None

    lte_fc_ref = float(statistics.median(lte_obs_freqs_mhz)) if lte_obs_freqs_mhz else (sess_fc_mhz if sess_fc_mhz > 0 else 1.0)
    nr_fc_ref = float(statistics.median(nr_obs_freqs_mhz)) if nr_obs_freqs_mhz else (sess_fc_mhz if sess_fc_mhz > 0 else 1.0)
    lte_consensus = (
        cell_stress.combine_multiburst_observations(lte_raw_obs, carrier_freq_mhz=lte_fc_ref, rat="lte")
        if lte_raw_obs
        else None
    )
    nr_consensus = (
        cell_stress.combine_multiburst_observations(nr_raw_obs, carrier_freq_mhz=nr_fc_ref, rat="nr")
        if nr_raw_obs
        else None
    )
    primary_consensus: dict[str, Any] | None = None
    for cand_cons in (lte_consensus, nr_consensus):
        if cand_cons is None:
            continue
        if primary_consensus is None:
            primary_consensus = cand_cons
        elif cand_cons.get("consensus_mib_valid") and not primary_consensus.get("consensus_mib_valid"):
            primary_consensus = cand_cons
        elif cand_cons.get("consensus_locked") and not primary_consensus.get("consensus_locked"):
            primary_consensus = cand_cons
        elif cand_cons.get("detected_bursts", 0) > primary_consensus.get("detected_bursts", 0):
            primary_consensus = cand_cons

    median_app_cfo = (
        float(primary_consensus["cfo_trimmed_median_hz"])
        if (primary_consensus and primary_consensus.get("cfo_trimmed_median_hz") is not None)
        else (float(statistics.median(decoded_cfos_hz)) if decoded_cfos_hz else None)
    )
    summary_fc_mhz = (
        float(primary_consensus["carrier_freq_mhz"])
        if (primary_consensus and primary_consensus.get("carrier_freq_mhz") and sess_fc_mhz > 0)
        else (sess_fc_mhz if sess_fc_mhz > 0 else (rows[0]["center_freq_mhz"] if rows else 0.0))
    )
    session_cfo_decomp = build_cfo_decomposition(
        median_app_cfo,
        summary_fc_mhz,
        carrier_center_offset_hz=carrier_center_offset_hz,
        doppler_hz=doppler_hz,
        target_motion=target_motion,
    )

    decoded_count = sum(1 for r in rows if r["verdict"] != "no_indoor_decode")
    no_decode_count = len(rows) - decoded_count
    elapsed_ms = round((time.monotonic() - t_start) * 1000.0, 2)
    overall_verdict = "decoded" if decoded_count > 0 else "no_indoor_decode"
    cons_mib = (primary_consensus or {}).get("consensus_mib") or {}
    sources_list = list(predecoded.get("sources") or [])

    partial_flag = bool(predecoded.get("partial", False)) or (len(sess.get("bursts") or []) > len(rows))
    return {
        "schema": "fg-observatory-cellular-v2",
        "decoder_backend": "analysis/cellular_decoder_stress.py",
        "session_id": sess["id"],
        "iq_available": True,
        "reused_from_disk": True,
        "predecoded_source": ", ".join(sources_list[:4]) + (f" (+{len(sources_list) - 4} more)" if len(sources_list) > 4 else ""),
        "predecoded_sources": sources_list,
        "partial_predecoded": partial_flag,
        "pending_segments": int(predecoded.get("pending_segments", 0)),
        "completed_segments": int(predecoded.get("completed_segments", 0)),
        "parameters": {
            "standard": standard,
            "max_cfo_hz": float(max_cfo_hz),
            "decimator": decimator,
            "remove_dc": bool(remove_dc),
            "notch_spurs": bool(notch_spurs),
            "target_motion": target_motion,
            "carrier_center_offset_hz": float(carrier_center_offset_hz),
            "doppler_hz": float(doppler_hz),
        },
        "verdict": overall_verdict,
        "elapsed_ms": elapsed_ms,
        "rerun_triggered": False,
        "honesty_note": (
            "Reused pre-decoded WP3 cellular results directly from disk without spawning host DSP CPU load. "
            "Use 'Run On-Demand Decode' (POST /api/session/<id>/cellular?async=1) to force a fresh decode "
            "through the bounded single-worker background queue."
        ),
        "consensus": {
            "lte": lte_consensus,
            "nr": nr_consensus,
            "primary": primary_consensus,
        },
        "cfo_decomposition": session_cfo_decomp,
        "rx_xtal_vs_center_vs_doppler": session_cfo_decomp["rx_xtal_vs_center_vs_doppler"],
        "summary": {
            "burst_count": len(rows),
            "decoded_bursts": decoded_count,
            "no_decode_bursts": no_decode_count,
            "unique_pcis": unique_pcis,
            "tx_ports_detected": sorted(tx_ports_set),
            "total_notches_applied": total_notches,
            "max_spur_suppression_db": round(max_spur_supp_db, 2),
            "median_apparent_cfo_hz": session_cfo_decomp["apparent_cfo_hz"],
            "median_apparent_ppm": session_cfo_decomp["apparent_ppm"],
            "median_xtal_ppm": (
                round(float(statistics.median(decoded_xtal_ppms)), 3)
                if decoded_xtal_ppms
                else session_cfo_decomp["estimated_rx_xtal_ppm"]
            ),
            "xtal_attribution_valid": session_cfo_decomp["xtal_attribution_valid"],
            "rx_xtal_vs_center_vs_doppler": session_cfo_decomp["rx_xtal_vs_center_vs_doppler"],
            "consensus_locked": bool((primary_consensus or {}).get("consensus_locked", False)),
            "consensus_pci": (primary_consensus or {}).get("consensus_pci"),
            "consensus_rat": (primary_consensus or {}).get("rat"),
            "consensus_mib_valid": bool((primary_consensus or {}).get("consensus_mib_valid", False)),
            "consensus_tx_ports": cons_mib.get("num_tx_ports"),
        },
        "bursts": rows,
    }


def _infer_band_label(center_freq_hz: float | None, explicit_band: str | None = None) -> str:
    """Return a normalized human-readable band label for search/filtering."""
    if explicit_band and str(explicit_band).strip():
        return str(explicit_band).strip()
    if center_freq_hz is None or center_freq_hz <= 0.0:
        return "unspecified"
    f_mhz = center_freq_hz / 1_000_000.0
    if 2110.0 <= f_mhz <= 2170.0:
        return f"EU Band 1 ({f_mhz:.1f} MHz)"
    if 2620.0 <= f_mhz <= 2690.0:
        return f"EU Band 7 ({f_mhz:.1f} MHz)"
    if 2400.0 <= f_mhz <= 2485.0:
        return f"ISM 2.4 GHz ({f_mhz:.1f} MHz)"
    if 1930.0 <= f_mhz <= 2010.0:
        return f"LEO D2C / PCS ({f_mhz:.1f} MHz)"
    return f"{f_mhz:.1f} MHz"


def _stat_fingerprint(path: Path) -> tuple[int, int]:
    try:
        st = path.stat()
        return (int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return (0, 0)


def _first_not_none(mapping: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """Return the first non-None value for ``keys`` in ``mapping`` (preserving 0 and False)."""
    for k in keys:
        if k in mapping and mapping[k] is not None:
            return mapping[k]
    return default


def _normalize_live_status_record(
    payload: dict[str, Any],
    status_path: Path,
    allowed_root: Path,
    *,
    matched_session_id: str | None = None,
    seg_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Normalize a ``live_status.json`` (or segmented ``segments_index.json``) record from ``auto_radio_observatory.py``."""
    try:
        st = status_path.stat()
        mtime_dt = dt.datetime.fromtimestamp(st.st_mtime, tz=dt.timezone.utc)
        mtime_utc = mtime_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        age_s = max(0.0, round(time.time() - st.st_mtime, 2))
    except OSError:
        mtime_utc = ""
        age_s = 0.0

    try:
        rel_path = status_path.resolve().relative_to(allowed_root.resolve()).as_posix()
    except ValueError:
        rel_path = status_path.name

    if seg_info is None and status_path.parent.is_dir():
        bdir = status_path.parent
        if (bdir / "segments_index.json").is_file() or (bdir / "segments").is_dir() or (bdir / "run_config.json").is_file():
            seg_info = _inspect_segmented_bundle(bdir, allowed_root, live_raw=payload)

    raw_state = str(
        _first_not_none(payload, "state", "status", "phase", default="unknown")
    ).strip().lower()
    if raw_state == "unknown" and status_path.name == "segments_index.json":
        raw_state = "completed" if payload.get("budget_stop_reason") else "segmented"
    active_flag = payload.get("active")
    is_active = bool(active_flag) if isinstance(active_flag, bool) else (raw_state in ACTIVE_LIVE_STATES)

    totals = payload.get("totals") if isinstance(payload.get("totals"), dict) else {}
    band_plan = payload.get("band_plan") if isinstance(payload.get("band_plan"), dict) else {}
    device_state = payload.get("device_state") if isinstance(payload.get("device_state"), dict) else {}
    decode_pipe = (
        payload.get("decode_pipeline")
        if isinstance(payload.get("decode_pipeline"), dict)
        else (payload.get("decode_queue") if isinstance(payload.get("decode_queue"), dict) else {})
    )
    band_val = (
        payload.get("band")
        or payload.get("band_label")
        or band_plan.get("label")
        or band_plan.get("band")
        or (seg_info.get("index_doc", {}).get("band_label") if seg_info else "")
        or (seg_info.get("index_doc", {}).get("band") if seg_info else "")
        or ""
    )
    bursts_cap = _first_not_none(
        payload, "bursts_captured", "total_bursts",
        default=_first_not_none(
            totals, "bursts_captured",
            default=(seg_info["total_bursts"] if seg_info else 0),
        ),
    )
    lte_mib = _first_not_none(payload, "lte_mib_decoded", default=_first_not_none(totals, "lte_mib_decoded", default=0))
    nr_mib = _first_not_none(payload, "nr_mib_decoded", default=_first_not_none(totals, "nr_mib_decoded", default=0))
    lte_pci = _first_not_none(payload, "lte_pci_detected", default=_first_not_none(totals, "lte_pci_detected", default=0))
    nr_pci = _first_not_none(payload, "nr_pci_detected", default=_first_not_none(totals, "nr_pci_detected", default=0))
    if seg_info and seg_info.get("segments") and not (lte_pci or nr_pci or lte_mib or nr_mib):
        lte_pci = sum(int(s.get("lte_pci_detected") or 0) for s in seg_info["segments"])
        lte_mib = sum(int(s.get("lte_mib_decoded") or 0) for s in seg_info["segments"])
        nr_pci = sum(int(s.get("nr_pci_detected") or 0) for s in seg_info["segments"])
        nr_mib = sum(int(s.get("nr_mib_decoded") or 0) for s in seg_info["segments"])
    failures_cnt = _first_not_none(payload, "failures_count", default=_first_not_none(totals, "failures_count", default=0))
    decoded_bursts = payload.get("decoded_bursts")
    if decoded_bursts is None:
        decoded_bursts = int(lte_pci or 0) + int(nr_pci or 0)

    cycle_val = _first_not_none(payload, "cycle_current", "cycle", "current_cycle", default=1)
    cycles_total_val = _first_not_none(payload, "cycles_target", "cycles_total", "target_cycles", "cycles", default=None)
    cur_freq_val = _first_not_none(payload, "current_candidate_freq_mhz", "current_freq_mhz", "freq_mhz", default=None)
    rf_owner_val = _first_not_none(
        payload, "rf_owner", default=_first_not_none(device_state, "rf_owner", "owner", default=None)
    )
    baud_val = _first_not_none(
        payload, "baud", default=_first_not_none(device_state, "baud", default=None)
    )
    msg_val = str(_first_not_none(payload, "message", "last_event", "budget_stop_reason", default="") or "")
    last_event_val = str(_first_not_none(payload, "last_event", "message", "budget_stop_reason", default="") or "")

    # Segmented long-run, disk budget, bounded decode queue & phase mode telemetry.
    is_segmented = bool(
        (seg_info and seg_info.get("is_segmented"))
        or payload.get("segments_index_file")
        or _as_optional_int(_first_not_none(payload, "segments_count", "segment_count", default=None))
    )
    seg_count = int(
        _as_optional_int(
            _first_not_none(
                payload, "segments_count", "segment_count",
                default=(seg_info["segment_count"] if seg_info else 0),
            )
        )
        or 0
    )
    seg_decoded = int(
        _as_optional_int(
            _first_not_none(
                payload, "segments_decoded", "decode_segments_completed",
                default=_first_not_none(
                    decode_pipe, "decode_segments_completed",
                    default=(seg_info["segments_decoded"] if seg_info else 0),
                ),
            )
        )
        or 0
    )
    seg_pending = int(
        _as_optional_int(
            _first_not_none(
                payload, "segments_pending",
                default=(seg_info["segments_pending"] if seg_info else 0),
            )
        )
        or 0
    )
    seg_deferred = int(
        _as_optional_int(
            _first_not_none(
                payload, "segments_deferred", "decode_backpressure_deferred",
                default=_first_not_none(
                    decode_pipe, "decode_backpressure_deferred",
                    default=(seg_info["segments_deferred"] if seg_info else 0),
                ),
            )
        )
        or 0
    )
    decode_mode = _first_not_none(
        payload, "decode_mode",
        default=_first_not_none(
            decode_pipe, "decode_mode",
            default=(seg_info["decode_mode"] if seg_info else None),
        ),
    )
    decode_queue_max = _as_optional_int(
        _first_not_none(
            payload, "decode_queue_max",
            default=_first_not_none(
                decode_pipe, "decode_queue_max",
                default=(seg_info["decode_queue_max"] if seg_info else None),
            ),
        )
    )
    decode_queue_depth = int(
        _as_optional_int(
            _first_not_none(
                payload, "decode_queue_depth",
                default=_first_not_none(
                    decode_pipe, "decode_queue_depth",
                    default=(seg_info["decode_queue_depth"] if seg_info else 0),
                ),
            )
        )
        or 0
    )
    decode_queue_high_water = int(
        _as_optional_int(
            _first_not_none(
                payload, "decode_queue_high_water",
                default=_first_not_none(
                    decode_pipe, "decode_queue_high_water",
                    default=(seg_info["decode_queue_high_water"] if seg_info else decode_queue_depth),
                ),
            )
        )
        or 0
    )
    decode_segments_queued = int(
        _as_optional_int(
            _first_not_none(
                payload, "decode_segments_queued",
                default=_first_not_none(
                    decode_pipe, "decode_segments_queued",
                    default=(seg_info["decode_segments_queued"] if seg_info else seg_count),
                ),
            )
        )
        or 0
    )
    decode_segments_completed = int(
        _as_optional_int(
            _first_not_none(
                payload, "decode_segments_completed",
                default=_first_not_none(
                    decode_pipe, "decode_segments_completed",
                    default=(seg_info["decode_segments_completed"] if seg_info else seg_decoded),
                ),
            )
        )
        or 0
    )
    decode_bp_waits = int(
        _as_optional_int(
            _first_not_none(
                payload, "decode_backpressure_waits",
                default=_first_not_none(
                    decode_pipe, "decode_backpressure_waits",
                    default=(seg_info["decode_backpressure_waits"] if seg_info else 0),
                ),
            )
        )
        or 0
    )
    decode_bp_deferred = int(
        _as_optional_int(
            _first_not_none(
                payload, "decode_backpressure_deferred",
                default=_first_not_none(
                    decode_pipe, "decode_backpressure_deferred",
                    default=(seg_info["decode_backpressure_deferred"] if seg_info else seg_deferred),
                ),
            )
        )
        or 0
    )
    phase_mode = _first_not_none(
        payload, "phase_mode",
        default=(seg_info["phase_mode"] if seg_info else None),
    )
    jitter_min_ms = _as_optional_float(
        _first_not_none(payload, "jitter_min_ms", default=(seg_info["jitter_min_ms"] if seg_info else None))
    )
    jitter_max_ms = _as_optional_float(
        _first_not_none(payload, "jitter_max_ms", default=(seg_info["jitter_max_ms"] if seg_info else None))
    )

    elapsed_s = _as_optional_float(
        _first_not_none(payload, "elapsed_s", "elapsed_runtime_s", default=(seg_info["elapsed_s"] if seg_info else None))
    )
    if elapsed_s is None:
        t_s = _parse_iso_utc(payload.get("started_at_utc"))
        t_e = _parse_iso_utc(_first_not_none(payload, "finished_at_utc", "updated_at_utc", default=None))
        if t_s is not None and t_e is not None and t_e >= t_s:
            elapsed_s = round((t_e - t_s).total_seconds(), 2)
    duration_s = _as_optional_float(
        _first_not_none(payload, "duration_s", "duration_budget_s", default=(seg_info["duration_s"] if seg_info else None))
    )
    disk_used_bytes = _as_optional_int(
        _first_not_none(payload, "disk_used_bytes", "disk_bytes", default=(seg_info["disk_used_bytes"] if seg_info else None))
    )
    disk_used_mb = _as_optional_float(
        _first_not_none(payload, "disk_used_mb", default=(seg_info["disk_used_mb"] if seg_info else None))
    )
    if disk_used_mb is None and disk_used_bytes is not None:
        disk_used_mb = round(disk_used_bytes / (1024.0 * 1024.0), 4)
    max_disk_mb = _as_optional_float(
        _first_not_none(payload, "max_disk_mb", "disk_budget_mb", default=(seg_info["max_disk_mb"] if seg_info else None))
    )
    disk_usage_pct = (
        round((float(disk_used_mb) / float(max_disk_mb)) * 100.0, 2)
        if (disk_used_mb is not None and max_disk_mb is not None and max_disk_mb > 0.0)
        else (seg_info["disk_usage_pct"] if seg_info else None)
    )
    budget_stop_reason = _first_not_none(
        payload, "budget_stop_reason", default=(seg_info["budget_stop_reason"] if seg_info else None)
    )
    exp_meta = _first_not_none(
        payload, "experiment_metadata", default=(seg_info["experiment_metadata"] if seg_info else None)
    )

    return {
        "schema_version": payload.get("schema_version"),
        "run_id": str(payload.get("run_id") or status_path.parent.name),
        "state": raw_state,
        "phase": str(_first_not_none(payload, "phase", "stage", default=raw_state) or raw_state),
        "active": is_active,
        "source": str(payload.get("source") or "unknown"),
        "band": str(band_val),
        "cycle": cycle_val,
        "cycles_total": cycles_total_val,
        "cycles_completed": _first_not_none(payload, "cycles_completed", default=None),
        "current_freq_mhz": cur_freq_val,
        "bursts_captured": int(bursts_cap or 0),
        "decoded_bursts": int(decoded_bursts or 0),
        "lte_pci_detected": int(lte_pci or 0),
        "lte_mib_decoded": int(lte_mib or 0),
        "nr_pci_detected": int(nr_pci or 0),
        "nr_mib_decoded": int(nr_mib or 0),
        "failures_count": int(failures_cnt or 0),
        "rf_owner": rf_owner_val,
        "baud": baud_val,
        "message": msg_val,
        "last_event": last_event_val,
        "is_segmented": is_segmented,
        "segment_count": seg_count,
        "segments_count": seg_count,
        "segments_decoded": seg_decoded,
        "segments_pending": seg_pending,
        "segments_deferred": seg_deferred,
        "elapsed_s": round(elapsed_s, 2) if elapsed_s is not None else None,
        "duration_s": round(duration_s, 2) if duration_s is not None else None,
        "duration_budget_s": round(duration_s, 2) if duration_s is not None else None,
        "disk_used_bytes": disk_used_bytes,
        "disk_used_mb": round(disk_used_mb, 4) if disk_used_mb is not None else None,
        "max_disk_mb": round(max_disk_mb, 3) if max_disk_mb is not None else None,
        "disk_budget_mb": round(max_disk_mb, 3) if max_disk_mb is not None else None,
        "disk_usage_pct": disk_usage_pct,
        "budget_stop_reason": budget_stop_reason,
        "decode_mode": str(decode_mode) if decode_mode is not None else None,
        "decode_queue_max": decode_queue_max,
        "decode_queue_depth": decode_queue_depth,
        "decode_queue_high_water": decode_queue_high_water,
        "decode_segments_queued": decode_segments_queued,
        "decode_segments_completed": decode_segments_completed,
        "decode_backpressure_waits": decode_bp_waits,
        "decode_backpressure_deferred": decode_bp_deferred,
        "phase_mode": str(phase_mode) if phase_mode is not None else None,
        "jitter_min_ms": jitter_min_ms,
        "jitter_max_ms": jitter_max_ms,
        "experiment_metadata": exp_meta if isinstance(exp_meta, dict) else None,
        "updated_at_utc": str(_first_not_none(payload, "updated_at_utc", "timestamp_utc", default=mtime_utc) or mtime_utc),
        "mtime_utc": mtime_utc,
        "age_s": age_s,
        "rel_path": rel_path,
        "matched_session_id": matched_session_id,
        "payload": payload,
    }


def _load_observatory_run_bundle(
    session_id: str,
    bundle_dir: Path,
    allowed_root: Path,
) -> dict[str, Any]:
    """Load an ``auto_radio_observatory.py`` run bundle (flat or Sprint 4 segmented) with isolated per-burst IQ8s."""
    bdir = bundle_dir.resolve()
    if not bdir.is_relative_to(allowed_root.resolve()):
        raise PathTraversalError("observatory bundle path escapes allowed root")

    summary_data = _safe_read_json(bdir / "observatory_summary.json") or {}
    live_raw = _safe_read_json(bdir / "live_status.json")
    seg_info = _inspect_segmented_bundle(bdir, allowed_root, summary_data=summary_data, live_raw=live_raw)
    live_norm = (
        _normalize_live_status_record(
            live_raw, bdir / "live_status.json", allowed_root, matched_session_id=session_id, seg_info=seg_info
        )
        if live_raw is not None
        else (
            _normalize_live_status_record(
                seg_info["index_doc"],
                bdir / "segments_index.json",
                allowed_root,
                matched_session_id=session_id,
                seg_info=seg_info,
            )
            if (seg_info["is_segmented"] and (bdir / "segments_index.json").is_file())
            else None
        )
    )

    # Load isolated IQ8 bursts from segments/ (when segmented) or captures/ -> sweep/.
    bursts: list[dict[str, Any]] = []
    if seg_info["is_segmented"]:
        for seg in seg_info["segments"]:
            seg_id = seg["segment_id"]
            for sc in seg.get("_iq_sidecars", []):
                try:
                    loaded_single = _load_iq8_session_from_disk(session_id, sc, allowed_root)
                except Exception:
                    continue
                for b in loaded_single.get("bursts", []):
                    b_copy = dict(b)
                    b_copy["bundle_stage"] = "segment"
                    b_copy["segment_id"] = seg_id
                    b_copy["source_file"] = sc.relative_to(bdir).as_posix()
                    bursts.append(b_copy)

    if not bursts:
        for sub_name in ("captures", "sweep"):
            sub_dir = bdir / sub_name
            if not sub_dir.is_dir():
                continue
            sidecars = sorted(sub_dir.glob("*.json"), key=lambda p: p.name.lower())
            for sc in sidecars:
                meta = _safe_read_json(sc)
                if not meta:
                    continue
                iq_rel = meta.get("iq_file") or sc.with_suffix(".iq8").name
                try:
                    iq_p = resolve_confined_path(sc.parent, str(iq_rel))
                except PathTraversalError:
                    continue
                if not iq_p.is_file():
                    continue
                try:
                    loaded_single = _load_iq8_session_from_disk(session_id, sc, allowed_root)
                except Exception:
                    continue
                for b in loaded_single.get("bursts", []):
                    b_copy = dict(b)
                    b_copy["bundle_stage"] = sub_name
                    b_copy["source_file"] = sc.name
                    bursts.append(b_copy)
            if bursts:
                break

    bursts.sort(key=lambda b: (int(b.get("ts_us", 0)), int(b.get("seq", 0))))
    for idx, b in enumerate(bursts):
        if idx == 0 and b.get("gap_us") is None:
            b["gap_us"] = 0

    predecoded_cellular = _collect_predecoded_cellular_from_bundle(bdir, allowed_root, summary_data, seg_info)

    band_plan = summary_data.get("band_plan") if isinstance(summary_data.get("band_plan"), dict) else {}
    totals = summary_data.get("totals") if isinstance(summary_data.get("totals"), dict) else {}
    idx_doc = seg_info.get("index_doc") if isinstance(seg_info.get("index_doc"), dict) else {}
    source_name = str(
        summary_data.get("source")
        or (live_norm["source"] if live_norm else None)
        or idx_doc.get("source")
        or "observatory"
    )
    band_label = str(
        band_plan.get("label")
        or band_plan.get("band")
        or (live_norm["band"] if live_norm and live_norm["band"] else "")
        or idx_doc.get("band_label")
        or idx_doc.get("band")
        or ""
    )
    fs0 = bursts[0]["sample_rate_hz"] if bursts else None
    fc0 = bursts[0]["center_freq_hz"] if bursts else None
    if fc0 is None and seg_info["segments"] and seg_info["segments"][0].get("freq_mhz"):
        fc0 = float(seg_info["segments"][0]["freq_mhz"]) * 1e6
    if fs0 is None and seg_info["segments"] and seg_info["segments"][0].get("rate_msps"):
        fs0 = float(seg_info["segments"][0]["rate_msps"]) * 1e6
    band_label = _infer_band_label(fc0, band_label or None)
    run_id = str(
        summary_data.get("run_id")
        or (live_norm["run_id"] if live_norm else None)
        or idx_doc.get("run_id")
        or bdir.name
    )
    live_state = live_norm["state"] if live_norm else ("completed" if summary_data else "unknown")
    is_live = bool(live_norm and live_norm["active"])

    lte_det = int(totals.get("lte_pci_detected", 0) or 0)
    nr_det = int(totals.get("nr_pci_detected", 0) or 0)
    lte_mib = int(totals.get("lte_mib_decoded", 0) or 0)
    nr_mib = int(totals.get("nr_mib_decoded", 0) or 0)
    if not (lte_det or nr_det) and live_norm:
        lte_det = int(live_norm.get("lte_pci_detected", 0) or 0)
        lte_mib = int(live_norm.get("lte_mib_decoded", 0) or 0)
        nr_det = int(live_norm.get("nr_pci_detected", 0) or 0)
        nr_mib = int(live_norm.get("nr_mib_decoded", 0) or 0)
    decoded_total = lte_det + nr_det
    if decoded_total == 0 and live_norm:
        decoded_total = int(live_norm.get("decoded_bursts", 0) or 0)

    try:
        rel_display = bdir.relative_to(allowed_root.resolve()).as_posix()
        if rel_display == ".":
            rel_display = bdir.name
    except ValueError:
        rel_display = bdir.name

    tags = ["observatory", source_name]
    if band_plan.get("band"):
        tags.append(str(band_plan["band"]))
    elif idx_doc.get("band"):
        tags.append(str(idx_doc["band"]))
    if seg_info["is_segmented"]:
        tags.append("segmented")
    if seg_info["decode_mode"]:
        tags.append(f"decode:{seg_info['decode_mode']}")
    if seg_info["phase_mode"]:
        tags.append(f"phase:{seg_info['phase_mode']}")
    if is_live:
        tags.append("live")
    if decoded_total > 0:
        tags.append("decoded")
    if len(bursts) > 1:
        tags.append("multi-burst")
    if any(int(b.get("gap_us", 0)) > 0 for b in bursts[1:]):
        tags.append("gaps")

    seg_pub = _public_segmented_summary(seg_info)
    seg_desc = (
        f", {seg_pub['segment_count']} segment(s), decode_mode={seg_pub['decode_mode'] or 'n/a'}, "
        f"phase_mode={seg_pub['phase_mode'] or 'n/a'}"
        if seg_pub["is_segmented"]
        else ""
    )
    out_bundle: dict[str, Any] = {
        "id": session_id,
        "title": (
            f"Observatory Run: {run_id} ({band_label}, "
            f"{seg_pub['segment_count']} seg / {len(bursts)} burst{'s' if len(bursts) != 1 else ''})"
            if seg_pub["is_segmented"]
            else f"Observatory Run: {run_id} ({band_label}, {len(bursts)} burst{'s' if len(bursts) != 1 else ''})"
        ),
        "kind": "observatory_run",
        "source": rel_display,
        "description": (
            f"Automated Radio Observatory run ({source_name}, {band_label}, state={live_state}"
            f"{seg_desc}, {len(bursts)} captured burst(s), LTE PCI/MIB={lte_det}/{lte_mib}, NR PCI/MIB={nr_det}/{nr_mib})."
        ),
        "sample_rate_hz": fs0,
        "center_freq_hz": fc0,
        "has_iq": len(bursts) > 0,
        "has_walk_telemetry": False,
        "bursts": bursts,
        "metadata": {
            "schema": summary_data.get("schema_version") or idx_doc.get("schema_version") or "fg-observatory-v1",
            "run_id": run_id,
            "source_mode": source_name,
            "band": band_label,
            "band_key": band_plan.get("band") or idx_doc.get("band") or "",
            "live_state": live_state,
            "is_live": is_live,
            "is_segmented": seg_pub["is_segmented"],
            "segment_count": seg_pub["segment_count"],
            "decode_mode": seg_pub["decode_mode"],
            "phase_mode": seg_pub["phase_mode"],
            "totals": totals,
            "decoded_bursts": decoded_total,
        },
        "observatory_summary": summary_data,
        "live_status": live_norm,
        "segmented_run": seg_pub if seg_pub["is_segmented"] else None,
        "tags": tags,
    }
    if predecoded_cellular is not None:
        out_bundle["predecoded_cellular"] = predecoded_cellular
    return out_bundle


# =====================================================================
# Observatory Session Catalog & Cached DSP Computation Store
# =====================================================================


class ObservatoryStore:
    """Thread-safe session registry and DSP cache backed by ``sdr_signal_analysis`` + WP3 ``cellular_decoder_stress``."""

    def __init__(
        self,
        *,
        sessions_dirs: Sequence[Path] = (),
        include_example_session: bool = True,
        include_demos: bool = True,
        decode_max_pending: int = DEFAULT_DECODE_MAX_PENDING,
    ) -> None:
        self._lock = threading.RLock()
        # Keep resolved paths even if not yet created so live observatory runs can populate them later.
        self.sessions_dirs: list[Path] = [Path(d).resolve() for d in sessions_dirs]
        self.include_example_session = bool(include_example_session)
        self.include_demos = bool(include_demos)
        self._entries: dict[str, dict[str, Any]] = {}
        self._fingerprints: dict[str, Any] = {}
        self._loaded_cache: dict[str, dict[str, Any]] = {}
        self._cellular_cache: dict[tuple[Any, ...], dict[str, Any]] = {}
        self._decoded_status_cache: dict[str, tuple[bool, int, list[str]]] = {}
        self._decode_queue = BoundedDecodeJobQueue(max_pending=decode_max_pending)
        self.refresh_catalog()

    def close(self) -> None:
        self._decode_queue.close()

    def get_decode_queue_metrics(self) -> dict[str, Any]:
        return self._decode_queue.get_metrics()

    def get_job(self, raw_job_id: str) -> dict[str, Any]:
        return self._decode_queue.get_job(raw_job_id)

    def list_jobs(self, *, limit: int = 32) -> dict[str, Any]:
        return self._decode_queue.list_jobs(limit=limit)

    def allowed_roots(self) -> list[Path]:
        roots = [d for d in self.sessions_dirs if d.is_dir()]
        if self.include_example_session and EXAMPLE_SESSION_DIR.is_dir():
            roots.append(EXAMPLE_SESSION_DIR.resolve())
        return roots

    def _evict_session_caches(self, sid: str) -> None:
        self._loaded_cache.pop(sid, None)
        self._decoded_status_cache.pop(sid, None)
        stale_keys = [k for k in self._cellular_cache if k and k[0] == sid]
        for k in stale_keys:
            self._cellular_cache.pop(k, None)

    def refresh_catalog(self) -> None:
        """Discover built-in demos, disk IQ8 captures, observatory bundles, Walk bundles, and RC1 example."""
        with self._lock:
            entries: dict[str, dict[str, Any]] = {}
            new_fingerprints: dict[str, Any] = {}

            if self.include_demos:
                demo_specs = (
                    (
                        "demo-lte-band1-multiburst",
                        "Demo: EU Band 1 LTE Multi-Burst + Clock Spur (4 Bursts, Gap-Aware)",
                        "demo_iq",
                        "builtin:synthetic_demo",
                        4,
                        sdr.DEFAULT_S3_RATE_HZ,
                        2_140_000_000.0,
                        True,
                        False,
                        True,
                        "EU Band 1 (2140 MHz)",
                        True,
                        3,
                        ["demo", "lte", "multi-burst", "gaps", "spur"],
                        _build_demo_lte_multiburst,
                    ),
                    (
                        "demo-lte-2tx-sfbc-spur",
                        "Demo: EU Band 1 2-TX SFBC LTE + EVA + Spurs (WP3 Hardened)",
                        "demo_iq",
                        "builtin:synthetic_demo",
                        3,
                        sdr.DEFAULT_S3_RATE_HZ,
                        2_140_000_000.0,
                        True,
                        False,
                        True,
                        "EU Band 1 (2140 MHz)",
                        True,
                        3,
                        ["demo", "lte", "2tx-sfbc", "eva", "spur", "multi-burst", "gaps", "wp3"],
                        _build_demo_lte_2tx_sfbc_spur,
                    ),
                    (
                        "demo-nr-band7-single",
                        "Demo: EU Band 7 5G NR SSB Single-Burst (2655 MHz)",
                        "demo_iq",
                        "builtin:synthetic_demo",
                        1,
                        sdr.DEFAULT_S3_RATE_HZ,
                        2_655_000_000.0,
                        True,
                        False,
                        False,
                        "EU Band 7 (2655 MHz)",
                        True,
                        1,
                        ["demo", "5g-nr", "single-burst", "continuous"],
                        _build_demo_nr_single,
                    ),
                    (
                        "demo-spur-indoor-nodecode",
                        "Demo: Indoor Band 1 DC Offset & Clock Spurs (Honest no_indoor_decode)",
                        "demo_iq",
                        "builtin:synthetic_demo",
                        2,
                        sdr.DEFAULT_S3_RATE_HZ,
                        2_140_000_000.0,
                        True,
                        False,
                        True,
                        "EU Band 1 Indoor Control (2140 MHz)",
                        False,
                        0,
                        ["demo", "spur", "dc-offset", "no-indoor-decode", "gaps"],
                        _build_demo_spur_nodecode,
                    ),
                )
                for (
                    sid, title, kind, src, bcnt, fs, fc, has_iq, has_walk, has_gaps,
                    band, has_dec, dec_cnt, tags, builder,
                ) in demo_specs:
                    entries[sid] = {
                        "id": sid,
                        "title": title,
                        "kind": kind,
                        "source": src,
                        "burst_count": bcnt,
                        "sample_rate_hz": fs,
                        "center_freq_hz": fc,
                        "band": band,
                        "has_iq": has_iq,
                        "has_walk_telemetry": has_walk,
                        "has_gaps": has_gaps,
                        "has_decoded_cells": has_dec,
                        "decoded_bursts": dec_cnt,
                        "is_live": False,
                        "live_state": None,
                        "tags": tags,
                        "_loader": builder,
                    }
                    new_fingerprints[sid] = ("builtin", sid)

            if self.include_example_session and EXAMPLE_SESSION_DIR.is_dir():
                sid = "example-rc1-sample-session"
                ex_root = EXAMPLE_SESSION_DIR.resolve()
                entries[sid] = {
                    "id": sid,
                    "title": "Sanitized RC1 Sample Session (examples/rc1_sample_session)",
                    "kind": "telemetry_session",
                    "source": "examples/rc1_sample_session",
                    "burst_count": 0,
                    "sample_rate_hz": None,
                    "center_freq_hz": None,
                    "band": "Wi-Fi 2.4 GHz Telemetry",
                    "has_iq": False,
                    "has_walk_telemetry": True,
                    "has_gaps": False,
                    "has_decoded_cells": False,
                    "decoded_bursts": 0,
                    "is_live": False,
                    "live_state": None,
                    "tags": ["example", "rc1", "telemetry", "csi"],
                    "_loader": lambda _sid=sid, _d=ex_root: _load_walk_or_telemetry_bundle(
                        _sid, _d, _d, is_rc1_example=True
                    ),
                }
                new_fingerprints[sid] = ("example", _stat_fingerprint(ex_root / "manifest.json"))

            for root in self.sessions_dirs:
                if root.is_dir():
                    self._scan_sessions_dir(root, entries, new_fingerprints)

            # Evict cached session payloads & cellular decodes ONLY for removed or modified sessions.
            removed_sids = set(self._fingerprints.keys()) - set(new_fingerprints.keys())
            for sid in removed_sids:
                self._evict_session_caches(sid)
            for sid, fp in new_fingerprints.items():
                if self._fingerprints.get(sid) != fp:
                    self._evict_session_caches(sid)

            self._entries = entries
            self._fingerprints = new_fingerprints

    def _unique_id(self, base: str, entries: dict[str, dict[str, Any]]) -> str:
        clean = _slugify(base)
        if clean not in entries:
            return clean
        suffix = 2
        while f"{clean}-{suffix}" in entries:
            suffix += 1
        return f"{clean}-{suffix}"

    def _is_observatory_run_dir(self, d: Path) -> bool:
        if not d.is_dir():
            return False
        if (d / "observatory_summary.json").is_file():
            return True
        if (d / "segments_index.json").is_file():
            return True
        segs_dir = d / "segments"
        if segs_dir.is_dir():
            try:
                if any(c.is_dir() and c.name.startswith("seg_") for c in segs_dir.iterdir()):
                    return True
            except OSError:
                pass
        if (d / "live_status.json").is_file() and (
            (d / "captures").is_dir()
            or (d / "sweep").is_dir()
            or (d / "segments").is_dir()
            or (d / "run_config.json").is_file()
        ):
            return True
        return False

    def _is_walk_or_telemetry_dir(self, d: Path) -> bool:
        if not d.is_dir():
            return False
        if (d / "walk_manifest.json").is_file():
            return True
        if (d / "run_info.json").is_file() and (
            (d / "flippergotchi").is_dir()
            or (d / "telemetry").is_dir()
            or (d / "modules").is_dir()
            or (d / "summary.json").is_file()
        ):
            return True
        if (d / "manifest.json").is_file() and (
            (d / "telemetry").is_dir() or (d / "expected_summary.json").is_file()
        ):
            return True
        if (d / "summary.json").is_file() and ((d / "telemetry").is_dir() or (d / "modules").is_dir()):
            return True
        return False

    def _scan_sessions_dir(
        self,
        root: Path,
        entries: dict[str, dict[str, Any]],
        fingerprints: dict[str, Any],
    ) -> None:
        root_res = root.resolve()
        seen_iq_files: set[Path] = set()

        def _walk(cur: Path, depth: int) -> None:
            if depth > 3:
                return
            cur_res = cur.resolve()
            if not cur_res.is_relative_to(root_res):
                return

            if self._is_observatory_run_dir(cur_res):
                rel = cur_res.relative_to(root_res).as_posix()
                base_name = f"obs-{cur_res.name}" if rel == "." else f"obs-{rel.replace('/', '-')}"
                sid = self._unique_id(base_name, entries)
                sum_p = cur_res / "observatory_summary.json"
                live_p = cur_res / "live_status.json"
                seg_idx_p = cur_res / "segments_index.json"
                sum_data = _safe_read_json(sum_p) or {}
                live_data = _safe_read_json(live_p)
                seg_info = _inspect_segmented_bundle(
                    cur_res, root_res, summary_data=sum_data, live_raw=live_data
                )
                live_norm = (
                    _normalize_live_status_record(
                        live_data, live_p, root_res, matched_session_id=sid, seg_info=seg_info
                    )
                    if live_data is not None
                    else (
                        _normalize_live_status_record(
                            seg_info["index_doc"],
                            seg_idx_p,
                            root_res,
                            matched_session_id=sid,
                            seg_info=seg_info,
                        )
                        if (seg_info["is_segmented"] and seg_idx_p.is_file())
                        else None
                    )
                )
                cap_dir = cur_res / "captures"
                sw_dir = cur_res / "sweep"
                cap_jsons = sorted(cap_dir.glob("*.json")) if cap_dir.is_dir() else []
                sw_jsons = sorted(sw_dir.glob("*.json")) if sw_dir.is_dir() else []
                active_jsons = cap_jsons or sw_jsons
                if seg_info["is_segmented"]:
                    seg_iq_sidecars = [
                        sc for s in seg_info["segments"] for sc in s.get("_iq_sidecars", [])
                    ]
                    bcnt = int(seg_info["total_bursts"]) or len(seg_iq_sidecars) or len(active_jsons)
                    first_meta = (
                        _safe_read_json(seg_iq_sidecars[0])
                        if seg_iq_sidecars
                        else (_safe_read_json(active_jsons[0]) if active_jsons else None)
                    )
                else:
                    seg_iq_sidecars = []
                    bcnt = len(active_jsons)
                    first_meta = _safe_read_json(active_jsons[0]) if active_jsons else None

                fs = (
                    float(
                        first_meta.get("sample_rate_hz")
                        or (float(first_meta["rate_msps"]) * 1e6 if "rate_msps" in first_meta else sdr.DEFAULT_S3_RATE_HZ)
                    )
                    if first_meta
                    else (
                        float(seg_info["segments"][0]["rate_msps"]) * 1e6
                        if (seg_info["segments"] and seg_info["segments"][0].get("rate_msps"))
                        else None
                    )
                )
                fc = (
                    float(
                        first_meta.get("center_freq_hz")
                        or (float(first_meta["freq_mhz"]) * 1e6 if "freq_mhz" in first_meta else 0.0)
                    )
                    if first_meta
                    else (
                        float(seg_info["segments"][0]["freq_mhz"]) * 1e6
                        if (seg_info["segments"] and seg_info["segments"][0].get("freq_mhz"))
                        else None
                    )
                )
                band_plan = sum_data.get("band_plan") if isinstance(sum_data.get("band_plan"), dict) else {}
                totals = sum_data.get("totals") if isinstance(sum_data.get("totals"), dict) else {}
                idx_doc = seg_info.get("index_doc") if isinstance(seg_info.get("index_doc"), dict) else {}
                band_lbl = _infer_band_label(
                    fc,
                    str(
                        band_plan.get("label")
                        or band_plan.get("band")
                        or (live_norm["band"] if live_norm else "")
                        or idx_doc.get("band_label")
                        or idx_doc.get("band")
                        or ""
                    )
                    or None,
                )
                run_id = str(
                    sum_data.get("run_id")
                    or (live_norm["run_id"] if live_norm else None)
                    or idx_doc.get("run_id")
                    or cur_res.name
                )
                is_live = bool(live_norm and live_norm["active"])
                live_state = live_norm["state"] if live_norm else ("completed" if sum_data else "unknown")
                dec_cnt = int(totals.get("lte_pci_detected", 0) or 0) + int(totals.get("nr_pci_detected", 0) or 0)
                if dec_cnt == 0 and live_norm:
                    dec_cnt = int(live_norm.get("decoded_bursts", 0) or 0)
                if dec_cnt == 0 and seg_info["segments"]:
                    dec_cnt = sum(
                        int(s.get("lte_pci_detected") or 0) + int(s.get("nr_pci_detected") or 0)
                        for s in seg_info["segments"]
                    )
                has_dec: bool | None = (dec_cnt > 0) if (totals or live_norm or seg_info["is_segmented"]) else None
                source_mode = str(
                    sum_data.get("source")
                    or (live_norm["source"] if live_norm else None)
                    or idx_doc.get("source")
                    or "observatory"
                )
                tags = ["observatory", source_mode]
                if band_plan.get("band"):
                    tags.append(str(band_plan["band"]))
                elif idx_doc.get("band"):
                    tags.append(str(idx_doc["band"]))
                if seg_info["is_segmented"]:
                    tags.append("segmented")
                if seg_info["decode_mode"]:
                    tags.append(f"decode:{seg_info['decode_mode']}")
                if seg_info["phase_mode"]:
                    tags.append(f"phase:{seg_info['phase_mode']}")
                if is_live:
                    tags.append("live")
                if dec_cnt > 0:
                    tags.append("decoded")
                if bcnt > 1:
                    tags.append("multi-burst")
                latest_mtime_ns = max(
                    [
                        _stat_fingerprint(sum_p)[0],
                        _stat_fingerprint(live_p)[0],
                        _stat_fingerprint(seg_idx_p)[0],
                        int(seg_info.get("latest_mtime_ns", 0)),
                    ]
                    + [_stat_fingerprint(p)[0] for p in active_jsons[-3:]],
                    default=0,
                )
                updated_utc = (
                    dt.datetime.fromtimestamp(latest_mtime_ns / 1e9, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    if latest_mtime_ns > 0
                    else ""
                )
                has_iq_flag = bool(seg_iq_sidecars or active_jsons)
                entries[sid] = {
                    "id": sid,
                    "title": (
                        f"Observatory Run: {run_id} ({band_lbl}, {seg_info['segment_count']} seg / {bcnt} burst{'s' if bcnt != 1 else ''})"
                        if seg_info["is_segmented"]
                        else f"Observatory Run: {run_id} ({band_lbl}, {bcnt} burst{'s' if bcnt != 1 else ''})"
                    ),
                    "kind": "observatory_run",
                    "source": rel if rel != "." else cur_res.name,
                    "run_id": run_id,
                    "burst_count": bcnt,
                    "sample_rate_hz": fs,
                    "center_freq_hz": fc,
                    "band": band_lbl,
                    "has_iq": has_iq_flag,
                    "has_walk_telemetry": False,
                    "has_gaps": bcnt > 1,
                    "has_decoded_cells": has_dec,
                    "decoded_bursts": dec_cnt,
                    "is_live": is_live,
                    "live_state": live_state,
                    "is_segmented": seg_info["is_segmented"],
                    "segment_count": seg_info["segment_count"],
                    "segments_count": seg_info["segments_count"],
                    "segments_decoded": seg_info["segments_decoded"],
                    "segments_pending": seg_info["segments_pending"],
                    "elapsed_s": seg_info["elapsed_s"],
                    "duration_s": seg_info["duration_s"],
                    "duration_budget_s": seg_info["duration_budget_s"],
                    "disk_used_bytes": seg_info["disk_used_bytes"],
                    "disk_used_mb": seg_info["disk_used_mb"],
                    "max_disk_mb": seg_info["max_disk_mb"],
                    "disk_budget_mb": seg_info["disk_budget_mb"],
                    "disk_usage_pct": seg_info["disk_usage_pct"],
                    "decode_mode": seg_info["decode_mode"],
                    "decode_queue_max": seg_info["decode_queue_max"],
                    "decode_queue_depth": seg_info["decode_queue_depth"],
                    "decode_queue_high_water": seg_info["decode_queue_high_water"],
                    "decode_segments_queued": seg_info["decode_segments_queued"],
                    "decode_segments_completed": seg_info["decode_segments_completed"],
                    "decode_backpressure_waits": seg_info["decode_backpressure_waits"],
                    "decode_backpressure_deferred": seg_info["decode_backpressure_deferred"],
                    "phase_mode": seg_info["phase_mode"],
                    "updated_at_utc": updated_utc,
                    "tags": tags,
                    "_loader": lambda _sid=sid, _d=cur_res, _r=root_res: _load_observatory_run_bundle(
                        _sid, _d, _r
                    ),
                }
                fingerprints[sid] = (
                    "obs",
                    _stat_fingerprint(sum_p),
                    _stat_fingerprint(live_p),
                    _stat_fingerprint(seg_idx_p),
                    seg_info["segment_count"],
                    seg_info["segments_decoded"],
                    len(cap_jsons),
                    len(sw_jsons),
                    latest_mtime_ns,
                )
                return

            if self._is_walk_or_telemetry_dir(cur_res):
                rel = cur_res.relative_to(root_res).as_posix()
                base_name = f"walk-{cur_res.name}" if rel == "." else f"walk-{rel.replace('/', '-')}"
                sid = self._unique_id(base_name, entries)
                fp_parts = tuple(
                    (fn, _stat_fingerprint(cur_res / fn))
                    for fn in ("walk_manifest.json", "run_info.json", "manifest.json", "summary.json")
                    if (cur_res / fn).is_file()
                )
                entries[sid] = {
                    "id": sid,
                    "title": f"Walk / Telemetry Bundle: {cur_res.name}",
                    "kind": "walk_survey",
                    "source": rel if rel != "." else cur_res.name,
                    "burst_count": 0,
                    "sample_rate_hz": None,
                    "center_freq_hz": None,
                    "band": "Wi-Fi 2.4 GHz Walk Survey",
                    "has_iq": False,
                    "has_walk_telemetry": True,
                    "has_gaps": False,
                    "has_decoded_cells": False,
                    "decoded_bursts": 0,
                    "is_live": False,
                    "live_state": None,
                    "tags": ["walk-survey", "telemetry"],
                    "_loader": lambda _sid=sid, _d=cur_res, _r=root_res: _load_walk_or_telemetry_bundle(
                        _sid, _d, _r
                    ),
                }
                fingerprints[sid] = ("walk", fp_parts)

            try:
                children = sorted(cur_res.iterdir(), key=lambda p: p.name.lower())
            except OSError:
                return

            # First pair .json sidecars with .iq8 payloads.
            for child in children:
                if child.is_file() and child.suffix.lower() == ".json":
                    if child.name in ("live_status.json", "observatory_summary.json", "walk_manifest.json", "run_info.json", "manifest.json", "summary.json"):
                        continue
                    try:
                        c_res = child.resolve()
                        if not c_res.is_relative_to(root_res):
                            continue
                        meta = json.loads(c_res.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        continue
                    if not isinstance(meta, dict):
                        continue
                    iq_cand_name = meta.get("iq_file")
                    if iq_cand_name:
                        try:
                            iq_cand = resolve_confined_path(c_res.parent, str(iq_cand_name))
                        except PathTraversalError:
                            continue
                    else:
                        iq_cand = c_res.with_suffix(".iq8")
                    if not iq_cand.is_file():
                        continue
                    seen_iq_files.add(iq_cand.resolve())
                    rel = c_res.relative_to(root_res).as_posix()
                    sid = self._unique_id(f"iq-{rel[:-5].replace('/', '-')}", entries)
                    bursts_meta = meta.get("bursts")
                    bcnt = len(bursts_meta) if isinstance(bursts_meta, list) and bursts_meta else 1
                    has_gaps = bool(
                        isinstance(bursts_meta, list)
                        and len(bursts_meta) > 1
                        and any(int(b.get("gap_us", 0)) > 0 for b in bursts_meta[1:] if isinstance(b, dict))
                    )
                    fs = float(
                        meta.get("sample_rate_hz")
                        or (float(meta["rate_msps"]) * 1e6 if "rate_msps" in meta else sdr.DEFAULT_S3_RATE_HZ)
                    )
                    fc = float(
                        meta.get("center_freq_hz")
                        or (float(meta["freq_mhz"]) * 1e6 if "freq_mhz" in meta else 0.0)
                    )
                    band_lbl = _infer_band_label(fc, meta.get("band"))
                    iq_fp = _stat_fingerprint(iq_cand)
                    meta_fp = _stat_fingerprint(c_res)
                    mtime_ns = max(iq_fp[0], meta_fp[0])
                    updated_utc = (
                        dt.datetime.fromtimestamp(mtime_ns / 1e9, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                        if mtime_ns > 0
                        else ""
                    )
                    dec_hint: bool | None = None
                    dec_cnt = 0
                    if "decoded_bursts" in meta:
                        dec_cnt = int(meta.get("decoded_bursts") or 0)
                        dec_hint = dec_cnt > 0
                    elif meta.get("verdict") in ("decoded", "lte_mib_decoded", "nr_mib_decoded"):
                        dec_hint = True
                        dec_cnt = 1
                    elif meta.get("verdict") in ("no_decode", "no_indoor_decode"):
                        dec_hint = False
                        dec_cnt = 0

                    entries[sid] = {
                        "id": sid,
                        "title": f"IQ8 Capture: {c_res.stem} ({bcnt} burst{'s' if bcnt != 1 else ''})",
                        "kind": "iq_capture",
                        "source": rel,
                        "burst_count": bcnt,
                        "sample_rate_hz": fs,
                        "center_freq_hz": fc,
                        "band": band_lbl,
                        "has_iq": True,
                        "has_walk_telemetry": False,
                        "has_gaps": has_gaps,
                        "has_decoded_cells": dec_hint,
                        "decoded_bursts": dec_cnt,
                        "is_live": False,
                        "live_state": None,
                        "updated_at_utc": updated_utc,
                        "tags": ["iq8", "multi-burst" if bcnt > 1 else "single-burst"] + (["gaps"] if has_gaps else []),
                        "_loader": lambda _sid=sid, _p=c_res, _r=root_res: _load_iq8_session_from_disk(
                            _sid, _p, _r
                        ),
                    }
                    fingerprints[sid] = ("iq_json", iq_fp, meta_fp)

            # Then pick up any standalone .iq8 files without a sidecar.
            for child in children:
                if child.is_file() and child.suffix.lower() == ".iq8":
                    c_res = child.resolve()
                    if not c_res.is_relative_to(root_res) or c_res in seen_iq_files:
                        continue
                    rel = c_res.relative_to(root_res).as_posix()
                    sid = self._unique_id(f"iq-{rel[:-4].replace('/', '-')}", entries)
                    iq_fp = _stat_fingerprint(c_res)
                    updated_utc = (
                        dt.datetime.fromtimestamp(iq_fp[0] / 1e9, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                        if iq_fp[0] > 0
                        else ""
                    )
                    entries[sid] = {
                        "id": sid,
                        "title": f"IQ8 Capture: {c_res.stem} (1 burst)",
                        "kind": "iq_capture",
                        "source": rel,
                        "burst_count": 1,
                        "sample_rate_hz": sdr.DEFAULT_S3_RATE_HZ,
                        "center_freq_hz": 0.0,
                        "band": "unspecified",
                        "has_iq": True,
                        "has_walk_telemetry": False,
                        "has_gaps": False,
                        "has_decoded_cells": None,
                        "decoded_bursts": 0,
                        "is_live": False,
                        "live_state": None,
                        "updated_at_utc": updated_utc,
                        "tags": ["iq8", "single-burst"],
                        "_loader": lambda _sid=sid, _p=c_res, _r=root_res: _load_iq8_session_from_disk(
                            _sid, _p, _r
                        ),
                    }
                    fingerprints[sid] = ("iq_raw", iq_fp)

            for child in children:
                if child.is_dir() and not child.name.startswith(".") and child.name != "flippergotchi":
                    _walk(child, depth + 1)

        _walk(root_res, 0)

    def _enrich_session_listing(self, entry: dict[str, Any]) -> dict[str, Any]:
        item = {k: v for k, v in entry.items() if not k.startswith("_")}
        sid = item["id"]
        cached_dec = self._decoded_status_cache.get(sid)
        if cached_dec is not None:
            item["has_decoded_cells"] = cached_dec[0]
            item["decoded_bursts"] = cached_dec[1]
            item["decoded_pcis"] = list(cached_dec[2])
        else:
            item.setdefault("decoded_pcis", [])
        return item

    def list_sessions(
        self,
        *,
        auto_refresh: bool = True,
        q: str = "",
        kind: str = "",
        band: str = "",
        decoded_only: bool = False,
    ) -> list[dict[str, Any]]:
        if auto_refresh:
            self.refresh_catalog()
        with self._lock:
            raw_items = [self._enrich_session_listing(e) for e in self._entries.values()]

        filtered: list[dict[str, Any]] = []
        q_clean = q.strip().lower()
        kind_tokens = [k.strip().lower() for k in kind.split(",") if k.strip()] if kind else []
        band_clean = band.strip().lower()

        for item in raw_items:
            if kind_tokens:
                matched_kind = False
                for kt in kind_tokens:
                    if kt == "all":
                        matched_kind = True
                    elif kt == "walk":
                        matched_kind = bool(item.get("has_walk_telemetry"))
                    elif kt == "iq":
                        matched_kind = bool(item.get("has_iq"))
                    elif kt == "live":
                        matched_kind = bool(item.get("is_live")) or item.get("kind") == "observatory_run"
                    elif str(item.get("kind", "")).lower() == kt:
                        matched_kind = True
                if not matched_kind:
                    continue

            if band_clean and band_clean != "all":
                band_norm = band_clean.replace("_", " ").replace("-", " ")
                fc_hz = item.get("center_freq_hz")
                fc_mhz = (float(fc_hz) / 1e6) if fc_hz else 0.0
                hay_band = " ".join([
                    str(item.get("band") or ""),
                    str(item.get("title") or ""),
                    " ".join(str(t) for t in item.get("tags") or ()),
                    f"{fc_mhz:.2f} mhz" if fc_mhz > 0 else "",
                ]).lower().replace("_", " ").replace("-", " ")
                band_hit = band_norm in hay_band
                if not band_hit and band_norm in ("eu band1", "band1", "band 1", "b1", "n1"):
                    band_hit = (2110.0 <= fc_mhz <= 2170.0) or ("band 1" in hay_band) or ("band1" in hay_band)
                elif not band_hit and band_norm in ("eu band7", "band7", "band 7", "b7", "n7"):
                    band_hit = (2620.0 <= fc_mhz <= 2690.0) or ("band 7" in hay_band) or ("band7" in hay_band)
                elif not band_hit and band_norm in ("ism 24", "ism", "2.4", "2400"):
                    band_hit = (2400.0 <= fc_mhz <= 2485.0) or ("ism" in hay_band) or ("wi fi" in hay_band)
                elif not band_hit and band_norm in ("d2c", "1997"):
                    band_hit = (1930.0 <= fc_mhz <= 2010.0) or ("d2c" in hay_band) or ("1997" in hay_band)
                if not band_hit:
                    continue

            if q_clean:
                haystack = " ".join([
                    str(item.get("id") or ""),
                    str(item.get("title") or ""),
                    str(item.get("source") or ""),
                    str(item.get("kind") or ""),
                    str(item.get("band") or ""),
                    str(item.get("run_id") or ""),
                    str(item.get("live_state") or ""),
                    " ".join(str(t) for t in item.get("tags") or ()),
                    " ".join(str(p) for p in item.get("decoded_pcis") or ()),
                ]).lower()
                if q_clean not in haystack:
                    continue

            if decoded_only:
                has_dec = item.get("has_decoded_cells")
                if has_dec is None and item.get("has_iq"):
                    # Evaluate cellular decode on-demand (cached) for unknown disk captures.
                    try:
                        ce = self.get_cellular(item["id"])
                        dec_n = int(ce.get("summary", {}).get("decoded_bursts", 0))
                        has_dec = dec_n > 0
                        item["has_decoded_cells"] = has_dec
                        item["decoded_bursts"] = dec_n
                        item["decoded_pcis"] = list(ce.get("summary", {}).get("unique_pcis", []))
                    except Exception:
                        has_dec = False
                if not has_dec:
                    continue

            filtered.append(item)
        return filtered

    def get_live_status(self) -> dict[str, Any]:
        """Scan ``--sessions-dir`` for ``live_status.json`` files and return live status."""
        self.refresh_catalog()
        with self._lock:
            entries_snapshot = list(self._entries.values())

        # Map relative bundle paths to session IDs for quick jump-to-session in the UI.
        source_to_sid = {
            str(e.get("source", "")): str(e["id"])
            for e in entries_snapshot
            if e.get("kind") == "observatory_run"
        }

        runs: list[dict[str, Any]] = []
        seen_paths: set[Path] = set()

        def _find_live_files(root: Path) -> None:
            root_res = root.resolve()

            def _walk(cur: Path, depth: int) -> None:
                if depth > 3:
                    return
                cur_res = cur.resolve()
                if not cur_res.is_relative_to(root_res):
                    return
                cand = cur_res / "live_status.json"
                seg_cand = cur_res / "segments_index.json"
                status_file = cand if cand.is_file() else (seg_cand if seg_cand.is_file() else None)
                if status_file is not None:
                    c_res = status_file.resolve()
                    if c_res.is_relative_to(root_res) and c_res not in seen_paths:
                        seen_paths.add(c_res)
                        payload = _safe_read_json(c_res)
                        if payload is not None:
                            rel_dir = cur_res.relative_to(root_res).as_posix()
                            matched_sid = source_to_sid.get(rel_dir if rel_dir != "." else cur_res.name)
                            runs.append(
                                _normalize_live_status_record(
                                    payload, c_res, root_res, matched_session_id=matched_sid
                                )
                            )
                try:
                    children = sorted(cur_res.iterdir(), key=lambda p: p.name.lower())
                except OSError:
                    return
                for child in children:
                    if child.is_dir() and not child.name.startswith(".") and child.name not in ("captures", "sweep", "segments", "flippergotchi"):
                        _walk(child, depth + 1)

            _walk(root_res, 0)

        for root in self.sessions_dirs:
            if root.is_dir():
                _find_live_files(root)

        # Sort newest / active first.
        runs.sort(key=lambda r: (1 if r["active"] else 0, r["updated_at_utc"], r["mtime_utc"]), reverse=True)
        latest = runs[0] if runs else None
        any_active = any(r["active"] for r in runs)
        overall_state = latest["state"] if latest else "idle"
        return {
            "schema": "fg-observatory-live-status-v1",
            "server_time_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "active": any_active,
            "state": overall_state,
            "run_count": len(runs),
            "session_count": len(entries_snapshot),
            "ui_decode_queue": self.get_decode_queue_metrics(),
            "latest": latest,
            "runs": runs,
        }

    def get_session(self, raw_session_id: str) -> dict[str, Any]:
        sid = validate_session_id(raw_session_id)
        # Always verify disk freshness if sid is missing or backed by disk files.
        with self._lock:
            entry = self._entries.get(sid)
            is_disk_backed = (entry is None) or (entry.get("source") != "builtin:synthetic_demo")
        if is_disk_backed:
            self.refresh_catalog()
        with self._lock:
            if sid in self._loaded_cache:
                return self._loaded_cache[sid]
            entry = self._entries.get(sid)
            if entry is None:
                raise SessionNotFoundError(f"session not found: {sid}")
            loader = entry["_loader"]
        loaded = loader()
        with self._lock:
            self._loaded_cache[sid] = loaded
            return loaded

    # -----------------------------------------------------------------
    # Tab 1: Overview & Sessions
    # -----------------------------------------------------------------
    def get_overview(self, raw_session_id: str) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        bursts_summary: list[dict[str, Any]] = []
        total_cap_us = 0
        total_gap_us = 0
        for idx, b in enumerate(sess.get("bursts", [])):
            cap_us = int(b.get("capture_us", 0))
            gap_us = int(b.get("gap_us", 0)) if idx > 0 else 0
            total_cap_us += cap_us
            total_gap_us += gap_us
            bursts_summary.append({
                "burst_index": idx,
                "seq": b["seq"],
                "ts_us": b["ts_us"],
                "capture_us": cap_us,
                "gap_us": int(b.get("gap_us", 0)),
                "sample_count": b["sample_count"],
                "sample_rate_hz": b["sample_rate_hz"],
                "center_freq_hz": b["center_freq_hz"],
                "crc32": b["crc32"],
                "crc32_ok": b["crc32_ok"],
                "pll_in_window": b.get("pll_in_window", True),
                "gain_mode": b.get("gain_mode"),
                "gain_code": b.get("gain_code"),
                "clipped": b.get("clipped", 0),
                "note": b.get("note", ""),
            })
        total_span_us = total_cap_us + total_gap_us
        eta = (total_cap_us / total_span_us) if total_span_us > 0 else None
        out: dict[str, Any] = {
            "schema": "fg-observatory-overview-v1",
            "id": sess["id"],
            "title": sess["title"],
            "kind": sess["kind"],
            "source": sess["source"],
            "description": sess.get("description", ""),
            "has_iq": sess["has_iq"],
            "has_walk_telemetry": sess["has_walk_telemetry"],
            "sample_rate_hz": sess.get("sample_rate_hz"),
            "center_freq_hz": sess.get("center_freq_hz"),
            "burst_count": len(bursts_summary),
            "bursts": bursts_summary,
            "timing": {
                "total_capture_us": total_cap_us,
                "total_gap_us": total_gap_us,
                "total_span_us": total_span_us,
                "capture_duty_cycle": round(eta, 6) if eta is not None else None,
                "has_discontinuities": total_gap_us > 0,
            },
            "tags": sess.get("tags", []),
            "metadata": sess.get("metadata", {}),
        }
        if "walk_telemetry" in sess:
            out["walk_telemetry"] = sess["walk_telemetry"]
        if "live_status" in sess and sess["live_status"] is not None:
            out["live_status"] = sess["live_status"]
        if sess.get("segmented_run") is not None:
            out["segmented_run"] = sess["segmented_run"]
        if "observatory_summary" in sess and sess["observatory_summary"]:
            out["observatory_summary"] = {
                "run_id": sess["observatory_summary"].get("run_id"),
                "source": sess["observatory_summary"].get("source"),
                "band_plan": sess["observatory_summary"].get("band_plan"),
                "totals": sess["observatory_summary"].get("totals"),
                "started_at_utc": sess["observatory_summary"].get("started_at_utc"),
                "finished_at_utc": sess["observatory_summary"].get("finished_at_utc"),
            }
        return out

    # -----------------------------------------------------------------
    # Tab 2: Spectrum (reusing sdr.compute_spectrum + CFAR + Noise/Spur)
    # -----------------------------------------------------------------
    def get_spectrum(
        self,
        raw_session_id: str,
        *,
        burst_param: str = "all",
        fft_size: int = 512,
        window: str = "hann",
        remove_dc: bool = True,
    ) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        if not sess["has_iq"] or not sess.get("bursts"):
            wt = sess.get("walk_telemetry", {})
            return {
                "schema": "fg-observatory-spectrum-v1",
                "session_id": sess["id"],
                "iq_available": False,
                "session_kind": sess["kind"],
                "reason": (
                    "Telemetry / Walk Survey session contains Wi-Fi channel telemetry "
                    "rather than raw IQ8 baseband samples."
                ),
                "freqs_hz": [],
                "freqs_mhz": [],
                "psd_db": [],
                "cfar_threshold_db": [],
                "cfar_detections": [],
                "spurs": [],
                "wifi_channels": wt.get("channels", []),
            }

        if window.lower() not in ALLOWED_WINDOWS:
            raise ValueError(f"unsupported window {window!r}; expected one of {sorted(ALLOWED_WINDOWS)}")
        if fft_size not in ALLOWED_FFT_SIZES:
            raise ValueError(f"unsupported fft_size {fft_size}; expected one of {sorted(ALLOWED_FFT_SIZES)}")

        bursts = sess["bursts"]
        if burst_param.lower() == "all":
            selected_indices = list(range(len(bursts)))
        else:
            b_idx = int(burst_param)
            if not (0 <= b_idx < len(bursts)):
                raise ValueError(f"burst index {b_idx} out of range [0, {len(bursts) - 1}]")
            selected_indices = [b_idx]

        # Compute spectrum strictly per burst (NEVER concatenating discontinuous bursts!).
        first_b = bursts[selected_indices[0]]
        fs = float(first_b["sample_rate_hz"])
        fc = float(first_b["center_freq_hz"])
        min_len = min(len(bursts[i]["samples"]) for i in selected_indices)
        eff_fft = min(fft_size, 1 << (max(64, min_len).bit_length() - 1))

        per_burst_spectra: list[dict[str, Any]] = []
        total_segments = 0
        for idx in selected_indices:
            b = bursts[idx]
            sp = sdr.compute_spectrum(
                b["samples"],
                float(b["sample_rate_hz"]),
                fft_size=eff_fft,
                window=window.lower(),
                center_freq_hz=float(b["center_freq_hz"]),
                remove_dc=remove_dc,
            )
            per_burst_spectra.append(sp)
            total_segments += int(sp["segments"])

        if len(per_burst_spectra) == 1:
            agg_lin = per_burst_spectra[0]["psd_linear"]
            freqs_hz = per_burst_spectra[0]["freqs_hz"]
            enbw_hz = per_burst_spectra[0]["enbw_hz"]
        else:
            freqs_hz = per_burst_spectra[0]["freqs_hz"]
            enbw_hz = per_burst_spectra[0]["enbw_hz"]
            n_bins = len(freqs_hz)
            inv_k = 1.0 / len(per_burst_spectra)
            agg_lin = [
                sum(sp["psd_linear"][k] for sp in per_burst_spectra) * inv_k
                for k in range(n_bins)
            ]

        psd_db = [round(10.0 * math.log10(max(v, 1e-18)), 3) for v in agg_lin]
        peak_bin = max(range(len(agg_lin)), key=lambda k: agg_lin[k])
        noise_floor_db = round(float(statistics.median(psd_db)), 3)
        peak_db = psd_db[peak_bin]

        cfar = sdr.detect_signals_cfar(
            freqs_hz,
            agg_lin,
            num_averages=max(1, total_segments),
        )
        # Spur & noise-floor diagnostics from primary selected burst via sdr_signal_analysis.
        nsc = sdr.analyze_noise_spur_clipping(
            first_b["samples"],
            fs,
            fft_size=eff_fft,
            center_freq_hz=fc,
        )

        cfar_out = [
            {
                "bin_index": d["bin_index"],
                "freq_hz": round(d["freq_hz"], 2),
                "freq_mhz": round(d["freq_hz"] / 1e6, 6),
                "offset_khz": round((d["freq_hz"] - fc) / 1e3, 2),
                "peak_db": round(d["peak_db"], 2),
                "threshold_db": round(d["threshold_db"], 2),
                "noise_db": round(d["noise_db"], 2),
                "snr_db": round(d["snr_db"], 2),
                "bandwidth_khz": round(d["bandwidth_hz"] / 1e3, 2),
            }
            for d in cfar["detections"][:32]
        ]
        spurs_out = [
            {
                "bin_index": s["bin_index"],
                "freq_hz": round(s["freq_hz"], 2),
                "freq_mhz": round(s["freq_hz"] / 1e6, 6),
                "offset_khz": round((s["freq_hz"] - fc) / 1e3, 2),
                "power_db": round(s["power_db"], 2),
                "local_floor_db": round(s["local_floor_db"], 2),
                "prominence_db": round(s["prominence_db"], 2),
            }
            for s in nsc["spurs"][:24]
        ]

        return {
            "schema": "fg-observatory-spectrum-v1",
            "session_id": sess["id"],
            "iq_available": True,
            "burst_selection": burst_param,
            "burst_count": len(bursts),
            "bursts_averaged": len(selected_indices),
            "gap_aware_averaging": len(selected_indices) > 1,
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "center_freq_mhz": round(fc / 1e6, 6),
            "fft_size": eff_fft,
            "window": window.lower(),
            "remove_dc": remove_dc,
            "segments": total_segments,
            "enbw_hz": round(enbw_hz, 2),
            "freqs_hz": [round(f, 2) for f in freqs_hz],
            "freqs_mhz": [round(f / 1e6, 6) for f in freqs_hz],
            "psd_db": psd_db,
            "noise_floor_db": noise_floor_db,
            "cfar_threshold_db": [round(v, 3) for v in cfar["threshold_db"]],
            "peak_bin": peak_bin,
            "peak_freq_hz": round(freqs_hz[peak_bin], 2),
            "peak_freq_mhz": round(freqs_hz[peak_bin] / 1e6, 6),
            "peak_db": peak_db,
            "snr_db": round(peak_db - noise_floor_db, 3),
            "cfar_detections": cfar_out,
            "spurs": spurs_out,
            "spur_count": len(spurs_out),
            "dc_offset_mag": round(nsc["dc_offset_mag"], 3),
            "dc_spur_prominence_db": round(nsc["dc_spur_prominence_db"], 3),
            "spectral_flatness": round(nsc["spectral_flatness"], 5),
            "dynamic_range_db": round(nsc["dynamic_range_db"], 3),
            "clipping_pct": round(nsc["clipping_pct"], 4),
            "headroom_db": round(nsc["headroom_db"], 3),
            "calibration_note": (
                "Relative uncalibrated PSD in dB (sdr_calibrated=0; driver power readbacks "
                "are not externally calibrated dBm measurements)."
            ),
        }

    # -----------------------------------------------------------------
    # Tab 3: Gap-Aware Time-Frequency Waterfall
    # -----------------------------------------------------------------
    def get_waterfall(
        self,
        raw_session_id: str,
        *,
        fft_size: int = 256,
        window: str = "hann",
        remove_dc: bool = True,
        max_frames_per_burst: int = 24,
    ) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        if not sess["has_iq"] or not sess.get("bursts"):
            return {
                "schema": "fg-observatory-waterfall-v1",
                "session_id": sess["id"],
                "iq_available": False,
                "session_kind": sess["kind"],
                "reason": "Telemetry / Walk Survey session has no raw IQ8 baseband bursts.",
                "freqs_hz": [],
                "freqs_mhz": [],
                "segments": [],
                "rows": [],
                "has_discontinuities": False,
            }

        if window.lower() not in ALLOWED_WINDOWS:
            raise ValueError(f"unsupported window {window!r}")
        if fft_size not in ALLOWED_FFT_SIZES:
            raise ValueError(f"unsupported fft_size {fft_size}")

        bursts = sess["bursts"]
        min_len = min(len(b["samples"]) for b in bursts)
        eff_fft = min(fft_size, 1 << (max(64, min_len).bit_length() - 1))
        fs0 = float(bursts[0]["sample_rate_hz"])
        fc0 = float(bursts[0]["center_freq_hz"])
        freqs_hz = sdr.fft_freqs_shifted(eff_fft, fs0, fc0)

        segments: list[dict[str, Any]] = []
        rows: list[dict[str, Any]] = []
        all_db: list[float] = []
        total_cap_us = 0
        total_gap_us = 0
        gap_count = 0
        prev_end_us: int | None = None

        for b_idx, b in enumerate(bursts):
            samps = b["samples"]
            fs = float(b["sample_rate_hz"])
            fc = float(b["center_freq_hz"])
            ts_us = int(b["ts_us"])
            cap_us = int(b["capture_us"] or round((len(samps) / max(fs, 1.0)) * 1_000_000.0))

            # Determine explicit inter-burst discontinuity from gap_us or ts_us jump.
            explicit_gap_us = 0
            if b_idx > 0:
                meta_gap = int(b.get("gap_us", 0))
                ts_gap = max(0, ts_us - prev_end_us) if prev_end_us is not None else 0
                explicit_gap_us = meta_gap if meta_gap > 0 else ts_gap

            if explicit_gap_us > 0:
                gap_start = prev_end_us if prev_end_us is not None else max(0, ts_us - explicit_gap_us)
                gap_end = gap_start + explicit_gap_us
                gap_label = f"GAP +{explicit_gap_us / 1000.0:.2f} ms (no IQ captured)"
                segments.append({
                    "kind": "gap",
                    "gap_index": gap_count,
                    "before_burst": b_idx - 1,
                    "after_burst": b_idx,
                    "start_us": gap_start,
                    "end_us": gap_end,
                    "duration_us": explicit_gap_us,
                    "label": gap_label,
                })
                rows.append({
                    "type": "gap",
                    "gap_index": gap_count,
                    "start_us": gap_start,
                    "end_us": gap_end,
                    "duration_us": explicit_gap_us,
                    "label": gap_label,
                })
                total_gap_us += explicit_gap_us
                gap_count += 1

            # Choose hop size to bound per-burst frames cleanly while covering the full burst.
            n_s = len(samps)
            if n_s <= eff_fft:
                hop = eff_fft
            else:
                hop = max(eff_fft // 2, int(math.ceil((n_s - eff_fft) / max(1, max_frames_per_burst - 1))))

            wf = sdr.compute_waterfall(
                samps,
                fs,
                fft_size=eff_fft,
                hop_size=hop,
                window=window.lower(),
                center_freq_hz=fc,
                remove_dc=remove_dc,
                start_time_s=ts_us / 1_000_000.0,
            )
            rounded_rows = [[round(v, 2) for v in row] for row in wf["power_db"]]
            times_us = [round(t_s * 1_000_000.0, 2) for t_s in wf["times_s"]]
            for r_i, (t_u, p_row) in enumerate(zip(times_us, rounded_rows)):
                all_db.extend(p_row)
                rows.append({
                    "type": "spectrum",
                    "burst_index": b_idx,
                    "seq": b["seq"],
                    "frame_in_burst": r_i,
                    "time_us": t_u,
                    "power_db": p_row,
                })

            segments.append({
                "kind": "burst",
                "burst_index": b_idx,
                "seq": b["seq"],
                "start_us": ts_us,
                "end_us": ts_us + cap_us,
                "capture_us": cap_us,
                "gap_us_before": explicit_gap_us,
                "sample_count": len(samps),
                "frame_count": len(rounded_rows),
                "times_us": times_us,
                "crc32": b["crc32"],
                "crc32_ok": b["crc32_ok"],
            })
            total_cap_us += cap_us
            prev_end_us = ts_us + cap_us

        total_span_us = total_cap_us + total_gap_us
        eta = (total_cap_us / total_span_us) if total_span_us > 0 else 1.0
        min_db = round(min(all_db), 2) if all_db else -100.0
        max_db = round(max(all_db), 2) if all_db else 0.0
        med_db = round(float(statistics.median(all_db)), 2) if all_db else -50.0

        return {
            "schema": "fg-observatory-waterfall-v1",
            "session_id": sess["id"],
            "iq_available": True,
            "sample_rate_hz": fs0,
            "center_freq_hz": fc0,
            "center_freq_mhz": round(fc0 / 1e6, 6),
            "fft_size": eff_fft,
            "window": window.lower(),
            "remove_dc": remove_dc,
            "burst_count": len(bursts),
            "gap_count": gap_count,
            "has_discontinuities": gap_count > 0,
            "continuity_mode": "discontinuous_multiburst" if gap_count > 0 else "continuous_single_burst",
            "total_capture_us": total_cap_us,
            "total_gap_us": total_gap_us,
            "total_span_us": total_span_us,
            "capture_duty_cycle": round(eta, 6),
            "continuity_honesty_note": (
                f"Discontinuous multi-burst capture: {len(bursts)} continuous windows separated by "
                f"{gap_count} explicit inter-burst gap(s) totaling {total_gap_us / 1000.0:.2f} ms "
                f"(duty cycle eta={eta * 100.0:.2f}%). Gaps are rendered explicitly and never interpolated."
                if gap_count > 0
                else "Single continuous capture window with zero inter-burst gaps."
            ),
            "freqs_hz": [round(f, 2) for f in freqs_hz],
            "freqs_mhz": [round(f / 1e6, 6) for f in freqs_hz],
            "min_db": min_db,
            "max_db": max_db,
            "median_db": med_db,
            "segments": segments,
            "rows": rows,
        }

    # -----------------------------------------------------------------
    # Tab 4: IQ Explorer (reusing sdr.analyze_iq_explorer & noise/spur/clip)
    # -----------------------------------------------------------------
    def get_iq(
        self,
        raw_session_id: str,
        *,
        burst_index: int = 0,
        max_points: int = 512,
    ) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        if not sess["has_iq"] or not sess.get("bursts"):
            return {
                "schema": "fg-observatory-iq-v1",
                "session_id": sess["id"],
                "iq_available": False,
                "session_kind": sess["kind"],
                "reason": "Telemetry / Walk Survey session has no raw IQ8 samples.",
            }

        bursts = sess["bursts"]
        if not (0 <= burst_index < len(bursts)):
            raise ValueError(f"burst index {burst_index} out of range [0, {len(bursts) - 1}]")

        b = bursts[burst_index]
        samps = b["samples"]
        fs = float(b["sample_rate_hz"])
        fc = float(b["center_freq_hz"])
        n = len(samps)
        cap_pts = max(32, min(1024, int(max_points)))

        iq_stats = sdr.analyze_iq_explorer(samps, fs, max_constellation_points=cap_pts)
        nsc = sdr.analyze_noise_spur_clipping(samps, fs, center_freq_hz=fc)

        # Decimated time-domain trace for responsive canvas plotting.
        stride = max(1, n // cap_pts)
        trace_idx: list[int] = []
        trace_us: list[float] = []
        trace_i: list[float] = []
        trace_q: list[float] = []
        trace_mag: list[float] = []
        for k in range(0, n, stride):
            if len(trace_idx) >= cap_pts:
                break
            z = samps[k]
            trace_idx.append(k)
            trace_us.append(round((k / fs) * 1_000_000.0, 3))
            trace_i.append(round(z.real, 3))
            trace_q.append(round(z.imag, 3))
            trace_mag.append(round(math.hypot(z.real, z.imag), 3))

        # Amplitude distribution histogram (24 bins across [0, max_mag]).
        n_amp_bins = 24
        mags = [math.hypot(z.real, z.imag) for z in samps]
        max_m = max(max(mags), 1.0)
        amp_counts = [0] * n_amp_bins
        for m in mags:
            bi = min(n_amp_bins - 1, int((m / max_m) * n_amp_bins))
            amp_counts[bi] += 1
        amp_edges = [round((k * max_m) / n_amp_bins, 3) for k in range(n_amp_bins + 1)]

        # Phase distribution histogram (24 bins across [-180 deg, +180 deg]).
        n_ph_bins = 24
        ph_counts = [0] * n_ph_bins
        for z in samps:
            deg = math.degrees(math.atan2(z.imag, z.real))
            bi = min(n_ph_bins - 1, max(0, int(((deg + 180.0) / 360.0) * n_ph_bins)))
            ph_counts[bi] += 1
        ph_edges = [round(-180.0 + (360.0 * k) / n_ph_bins, 1) for k in range(n_ph_bins + 1)]

        return {
            "schema": "fg-observatory-iq-v1",
            "session_id": sess["id"],
            "iq_available": True,
            "burst_index": burst_index,
            "burst_count": len(bursts),
            "seq": b["seq"],
            "ts_us": b["ts_us"],
            "capture_us": b["capture_us"],
            "gap_us": b["gap_us"],
            "sample_count": n,
            "sample_rate_hz": fs,
            "center_freq_hz": fc,
            "crc32": b["crc32"],
            "crc32_ok": b["crc32_ok"],
            "metrics": {
                "i_mean": round(iq_stats["i_mean"], 4),
                "q_mean": round(iq_stats["q_mean"], 4),
                "dc_offset_mag": round(iq_stats["dc_offset_mag"], 4),
                "i_std": round(iq_stats["i_std"], 4),
                "q_std": round(iq_stats["q_std"], 4),
                "rms_mag": round(iq_stats["rms_mag"], 4),
                "peak_mag": round(iq_stats["peak_mag"], 4),
                "papr_db": round(iq_stats["papr_db"], 3),
                "amplitude_percentiles": {
                    k: round(v, 3) for k, v in iq_stats["amplitude_percentiles"].items()
                },
                "phase_mean_deg": round(math.degrees(iq_stats["phase_mean_rad"]), 3),
                "phase_std_deg": round(math.degrees(iq_stats["phase_std_rad"]), 3),
                "mean_inst_freq_hz": round(iq_stats["mean_inst_freq_hz"], 2),
                "iq_gain_imbalance_db": round(iq_stats["iq_gain_imbalance_db"], 4),
                "iq_quadrature_error_deg": round(iq_stats["iq_quadrature_error_deg"], 4),
                "image_rejection_est_db": round(iq_stats["image_rejection_est_db"], 3),
                "clipping_pct": round(nsc["clipping_pct"], 4),
                "clipped_samples": nsc["clipped_samples"],
                "clipped_i": nsc["clipped_i"],
                "clipped_q": nsc["clipped_q"],
                "headroom_db": round(nsc["headroom_db"], 3),
                "dc_spur_prominence_db": round(nsc["dc_spur_prominence_db"], 3),
                "spectral_flatness": round(nsc["spectral_flatness"], 5),
            },
            "time_trace": {
                "sample_indices": trace_idx,
                "time_us": trace_us,
                "i": trace_i,
                "q": trace_q,
                "mag": trace_mag,
            },
            "constellation_points": iq_stats["constellation_points"],
            "amplitude_histogram": {"bin_edges": amp_edges, "counts": amp_counts},
            "phase_histogram": {"bin_edges_deg": ph_edges, "counts": ph_counts},
        }

    # -----------------------------------------------------------------
    # Tab 5: Cellular Broadcast Decode (WP3 hardened LTE + 5G NR + consensus + CFO decomposition)
    # -----------------------------------------------------------------
    def _validate_cellular_params(
        self,
        *,
        standard: str,
        max_cfo_hz: float,
        decimator: str,
        target_motion: str,
    ) -> tuple[str, str, str]:
        std_clean = standard.lower()
        dec_clean = decimator.lower()
        motion_clean = target_motion.strip().lower()
        if std_clean not in ALLOWED_STANDARDS:
            raise ValueError(f"unsupported standard {standard!r}; expected one of {sorted(ALLOWED_STANDARDS)}")
        if dec_clean not in ALLOWED_DECIMATORS:
            raise ValueError(f"unsupported decimator {decimator!r}; expected one of {sorted(ALLOWED_DECIMATORS)}")
        if motion_clean not in ALLOWED_TARGET_MOTIONS:
            raise ValueError(
                f"unsupported target_motion {target_motion!r}; expected one of {sorted(ALLOWED_TARGET_MOTIONS)}"
            )
        if not (0.0 <= max_cfo_hz <= 120_000.0):
            raise ValueError(f"max_cfo_hz out of range [0, 120000]: {max_cfo_hz}")
        return std_clean, dec_clean, motion_clean

    def _cellular_not_applicable_doc(
        self,
        sess: dict[str, Any],
        *,
        motion_clean: str,
        carrier_center_offset_hz: float,
        doppler_hz: float,
    ) -> dict[str, Any]:
        return {
            "schema": "fg-observatory-cellular-v2",
            "decoder_backend": "analysis/cellular_decoder_stress.py",
            "session_id": sess["id"],
            "iq_available": False,
            "reused_from_disk": False,
            "session_kind": sess["kind"],
            "verdict": "not_applicable_telemetry_only",
            "reason": "Telemetry / Walk Survey session has no raw IQ8 baseband bursts for LTE/NR decoding.",
            "bursts": [],
            "consensus": {"lte": None, "nr": None, "primary": None},
            "cfo_decomposition": build_cfo_decomposition(
                None,
                0.0,
                carrier_center_offset_hz=carrier_center_offset_hz,
                doppler_hz=doppler_hz,
                target_motion=motion_clean,
            ),
            "rx_xtal_vs_center_vs_doppler": "No IQ bursts available.",
            "summary": {
                "burst_count": 0,
                "decoded_bursts": 0,
                "no_decode_bursts": 0,
                "unique_pcis": [],
                "tx_ports_detected": [],
                "total_notches_applied": 0,
                "max_spur_suppression_db": 0.0,
                "median_apparent_cfo_hz": None,
                "median_apparent_ppm": None,
                "median_xtal_ppm": None,
                "consensus_locked": False,
                "consensus_pci": None,
                "consensus_rat": None,
                "consensus_mib_valid": False,
            },
        }

    def _try_reuse_predecoded_cellular(
        self,
        sess: dict[str, Any],
        *,
        std_clean: str,
        max_cfo_hz: float,
        dec_clean: str,
        remove_dc: bool,
        notch_spurs: bool,
        motion_clean: str,
        carrier_center_offset_hz: float,
        doppler_hz: float,
    ) -> dict[str, Any] | None:
        predecoded = sess.get("predecoded_cellular")
        if not isinstance(predecoded, dict):
            return None
        # Only reuse standard WP3 pre-decoded disk records when caller uses compatible WP3 defaults.
        if dec_clean != "fir" or not remove_dc or not notch_spurs or abs(float(max_cfo_hz) - 60_000.0) > 1.0:
            return None
        return _build_cellular_from_predecoded(
            sess,
            predecoded,
            standard=std_clean,
            max_cfo_hz=max_cfo_hz,
            decimator=dec_clean,
            remove_dc=remove_dc,
            notch_spurs=notch_spurs,
            target_motion=motion_clean,
            carrier_center_offset_hz=carrier_center_offset_hz,
            doppler_hz=doppler_hz,
        )

    def _compute_cellular_uncached(
        self,
        sess: dict[str, Any],
        *,
        cache_key: tuple[Any, ...],
        std_clean: str,
        max_cfo_hz: float,
        dec_clean: str,
        remove_dc: bool,
        notch_spurs: bool,
        motion_clean: str,
        carrier_center_offset_hz: float,
        doppler_hz: float,
        force_rerun: bool,
    ) -> dict[str, Any]:
        if not sess["has_iq"] or not sess.get("bursts"):
            return self._cellular_not_applicable_doc(
                sess,
                motion_clean=motion_clean,
                carrier_center_offset_hz=carrier_center_offset_hz,
                doppler_hz=doppler_hz,
            )

        t_start = time.monotonic()
        rows: list[dict[str, Any]] = []
        decoded_cfos_hz: list[float] = []
        decoded_ppms: list[float] = []
        decoded_xtal_ppms: list[float] = []
        unique_pcis: list[str] = []
        tx_ports_set: set[int] = set()
        total_notches = 0
        max_spur_supp_db = 0.0

        lte_raw_obs: list[dict[str, Any]] = []
        lte_obs_freqs_mhz: list[float] = []
        nr_raw_obs: list[dict[str, Any]] = []
        nr_obs_freqs_mhz: list[float] = []

        for b_idx, b in enumerate(sess["bursts"]):
            samps = b["samples"]
            fs = float(b["sample_rate_hz"])
            fc = float(b["center_freq_hz"])
            fc_mhz = fc / 1_000_000.0

            eff_spec_fft = min(256, 1 << (max(64, len(samps)).bit_length() - 1))
            sp = sdr.compute_spectrum(samps, fs, fft_size=eff_spec_fft, remove_dc=True)
            nsc = sdr.analyze_noise_spur_clipping(samps, fs, fft_size=eff_spec_fft)

            # Shared pre-decimation DC removal + FFT narrowband spur notching (WP3 hardened).
            if notch_spurs:
                spur_prep = cell_stress.detect_and_notch_spurs(
                    samps,
                    sample_rate_hz=fs,
                    remove_dc=remove_dc,
                )
                clean_samps = spur_prep["samples"]
                burst_notches = int(spur_prep["notches_applied"])
                burst_spur_supp_db = float(spur_prep["max_spur_suppression_db"])
                burst_dc_removed = round(abs(spur_prep["dc_removed"]), 4)
            else:
                if remove_dc and samps:
                    dc_mean = sum(samps) / len(samps)
                    clean_samps = [z - dc_mean for z in samps]
                    burst_dc_removed = round(abs(dc_mean), 4)
                else:
                    clean_samps = list(samps)
                    burst_dc_removed = 0.0
                burst_notches = 0
                burst_spur_supp_db = 0.0

            total_notches += burst_notches
            if burst_spur_supp_db > max_spur_supp_db:
                max_spur_supp_db = burst_spur_supp_db

            lte_res: dict[str, Any] | None = None
            nr_res: dict[str, Any] | None = None

            if std_clean in ("both", "lte"):
                if abs(fs - sdr.DEFAULT_S3_RATE_HZ) < 1.0 or abs(fs - sdr.LTE_RATE_HZ) < 1.0:
                    lte_raw = cell_stress.detect_lte_stress_hardened(
                        clean_samps,
                        sample_rate_hz=fs,
                        max_cfo_hz=max_cfo_hz,
                        decimator=dec_clean,
                        remove_dc=False,
                        notch_spurs=False,
                        decode_mib=True,
                    )
                    lte_raw["notches_applied"] = burst_notches
                    lte_raw["max_spur_suppression_db"] = burst_spur_supp_db
                    lte_raw["dc_removed_mag"] = burst_dc_removed
                    lte_raw_obs.append(lte_raw)
                    if fc_mhz > 0.0:
                        lte_obs_freqs_mhz.append(fc_mhz)

                    lte_cfo = float(lte_raw["cfo_hz"]) if lte_raw["detected"] else None
                    lte_decomp = build_cfo_decomposition(
                        lte_cfo,
                        fc_mhz,
                        carrier_center_offset_hz=carrier_center_offset_hz,
                        doppler_hz=doppler_hz,
                        target_motion=motion_clean,
                    )
                    mib = lte_raw.get("mib") or {}
                    ports_val = lte_raw.get("num_tx_ports")
                    lte_res = {
                        "detected": bool(lte_raw["detected"]),
                        "pss_detected": bool(lte_raw["pss_detected"]),
                        "sss_detected": bool(lte_raw["sss_detected"]),
                        "mib_decoded": bool(lte_raw["mib_decoded"]),
                        "pci": lte_raw["pci"],
                        "nid1": lte_raw["nid1"],
                        "nid2": lte_raw["nid2"],
                        "subframe": lte_raw["subframe"],
                        "sfn": mib.get("sfn"),
                        "dl_bw_mhz": mib.get("dl_bw_mhz"),
                        "num_tx_ports": ports_val,
                        "tx_ports": ports_val,
                        "pbch_equalizer": lte_raw.get("pbch_equalizer"),
                        "notches_applied": burst_notches,
                        "spur_suppression_db": round(burst_spur_supp_db, 2),
                        "cfo_hz": lte_raw["cfo_hz"],
                        "apparent_cfo_hz": lte_decomp["apparent_cfo_hz"],
                        "apparent_ppm": lte_decomp["apparent_ppm"],
                        "xtal_ppm": lte_decomp["estimated_rx_xtal_ppm"],
                        "cfo_decomposition": lte_decomp,
                        "rx_xtal_vs_center_vs_doppler": lte_decomp["rx_xtal_vs_center_vs_doppler"],
                        "pss_papr_db": lte_raw["pss_papr_db"],
                        "pss_corr_mag": lte_raw["pss_corr_mag"],
                        "sss_score": lte_raw["sss_score"],
                        "verdict": (
                            "lte_mib_decoded"
                            if lte_raw["mib_decoded"]
                            else ("lte_cell_detected" if lte_raw["detected"] else "no_indoor_decode")
                        ),
                    }
                else:
                    lte_res = {
                        "detected": False,
                        "pss_detected": False,
                        "sss_detected": False,
                        "mib_decoded": False,
                        "pci": None,
                        "sfn": None,
                        "dl_bw_mhz": None,
                        "num_tx_ports": None,
                        "tx_ports": None,
                        "pbch_equalizer": None,
                        "notches_applied": burst_notches,
                        "spur_suppression_db": round(burst_spur_supp_db, 2),
                        "cfo_hz": 0.0,
                        "apparent_cfo_hz": None,
                        "apparent_ppm": None,
                        "xtal_ppm": None,
                        "pss_papr_db": 0.0,
                        "pss_corr_mag": 0.0,
                        "sss_score": 0.0,
                        "verdict": "unsupported_sample_rate",
                    }

            if std_clean in ("both", "nr"):
                if abs(fs - sdr.DEFAULT_S3_RATE_HZ) < 1.0 or abs(fs - sdr.NR_RATE_HZ) < 1.0:
                    nr_raw = cell_stress.detect_nr_stress_hardened(
                        clean_samps,
                        sample_rate_hz=fs,
                        max_cfo_hz=max_cfo_hz,
                        decimator=dec_clean,
                        remove_dc=False,
                        notch_spurs=False,
                        decode_mib=True,
                    )
                    nr_raw["notches_applied"] = burst_notches
                    nr_raw["max_spur_suppression_db"] = burst_spur_supp_db
                    nr_raw["dc_removed_mag"] = burst_dc_removed
                    nr_raw_obs.append(nr_raw)
                    if fc_mhz > 0.0:
                        nr_obs_freqs_mhz.append(fc_mhz)

                    nr_cfo = float(nr_raw.get("cfo_hz_aligned", nr_raw["cfo_hz"])) if nr_raw["detected"] else None
                    nr_decomp = build_cfo_decomposition(
                        nr_cfo,
                        fc_mhz,
                        carrier_center_offset_hz=carrier_center_offset_hz,
                        doppler_hz=doppler_hz,
                        target_motion=motion_clean,
                    )
                    mib = nr_raw.get("mib") or {}
                    nr_res = {
                        "detected": bool(nr_raw["detected"]),
                        "pss_detected": bool(nr_raw["pss_detected"]),
                        "sss_detected": bool(nr_raw["sss_detected"]),
                        "mib_decoded": bool(nr_raw["mib_decoded"]),
                        "pci": nr_raw["pci"],
                        "nid1": nr_raw["nid1"],
                        "nid2": nr_raw["nid2"],
                        "sfn": mib.get("sfn"),
                        "scs_common_khz": mib.get("scs_common_khz"),
                        "tx_ports": None,
                        "pbch_equalizer": nr_raw.get("pbch_equalizer"),
                        "notches_applied": burst_notches,
                        "spur_suppression_db": round(burst_spur_supp_db, 2),
                        "cfo_hz": nr_raw.get("cfo_hz_aligned", nr_raw["cfo_hz"]),
                        "apparent_cfo_hz": nr_decomp["apparent_cfo_hz"],
                        "apparent_ppm": nr_decomp["apparent_ppm"],
                        "xtal_ppm": nr_decomp["estimated_rx_xtal_ppm"],
                        "cfo_decomposition": nr_decomp,
                        "rx_xtal_vs_center_vs_doppler": nr_decomp["rx_xtal_vs_center_vs_doppler"],
                        "pss_papr_db": nr_raw["pss_papr_db"],
                        "pss_corr_mag": nr_raw["pss_corr_mag"],
                        "sss_score": nr_raw["sss_score"],
                        "verdict": (
                            "nr_mib_decoded"
                            if nr_raw["mib_decoded"]
                            else ("nr_cell_detected" if nr_raw["detected"] else "no_indoor_decode")
                        ),
                    }
                else:
                    nr_res = {
                        "detected": False,
                        "pss_detected": False,
                        "sss_detected": False,
                        "mib_decoded": False,
                        "pci": None,
                        "sfn": None,
                        "scs_common_khz": None,
                        "tx_ports": None,
                        "pbch_equalizer": None,
                        "notches_applied": burst_notches,
                        "spur_suppression_db": round(burst_spur_supp_db, 2),
                        "cfo_hz": 0.0,
                        "apparent_cfo_hz": None,
                        "apparent_ppm": None,
                        "xtal_ppm": None,
                        "pss_papr_db": 0.0,
                        "pss_corr_mag": 0.0,
                        "sss_score": 0.0,
                        "verdict": "unsupported_sample_rate",
                    }

            # Choose primary decoded broadcast for table summary (prefer MIB-decoded, then cell-detected).
            chosen_std = "none"
            chosen: dict[str, Any] | None = None
            if lte_res and lte_res["mib_decoded"]:
                chosen_std, chosen = "LTE", lte_res
            elif nr_res and nr_res["mib_decoded"]:
                chosen_std, chosen = "NR", nr_res
            elif lte_res and lte_res["detected"]:
                chosen_std, chosen = "LTE", lte_res
            elif nr_res and nr_res["detected"]:
                chosen_std, chosen = "NR", nr_res

            if chosen is not None:
                verdict = chosen["verdict"]
                pci = chosen["pci"]
                sfn = chosen["sfn"]
                bw_mhz = chosen.get("dl_bw_mhz") if chosen_std == "LTE" else None
                tx_ports = chosen.get("tx_ports")
                pbch_eq = chosen.get("pbch_equalizer")
                cfo_hz = chosen["cfo_hz"]
                apparent_cfo_hz = chosen.get("apparent_cfo_hz")
                apparent_ppm = chosen.get("apparent_ppm")
                xtal_ppm = chosen.get("xtal_ppm")
                cfo_decomp = chosen["cfo_decomposition"]
                pss_status = "OK"
                sss_status = f"OK ({chosen['sss_score']:.2f})"
                mib_status = "CRC OK" if chosen["mib_decoded"] else "NO MIB"
                tag = f"{chosen_std} PCI {pci}"
                if tag not in unique_pcis:
                    unique_pcis.append(tag)
                if tx_ports is not None:
                    tx_ports_set.add(int(tx_ports))
                if apparent_cfo_hz is not None:
                    decoded_cfos_hz.append(float(apparent_cfo_hz))
                if apparent_ppm is not None:
                    decoded_ppms.append(float(apparent_ppm))
                if xtal_ppm is not None:
                    decoded_xtal_ppms.append(float(xtal_ppm))
            else:
                verdict = "no_indoor_decode"
                pci = None
                sfn = None
                bw_mhz = None
                tx_ports = None
                pbch_eq = None
                ref = lte_res or nr_res or {}
                cfo_hz = ref.get("cfo_hz")
                apparent_cfo_hz = None
                apparent_ppm = None
                xtal_ppm = None
                cfo_decomp = build_cfo_decomposition(
                    None,
                    fc_mhz,
                    carrier_center_offset_hz=carrier_center_offset_hz,
                    doppler_hz=doppler_hz,
                    target_motion=motion_clean,
                )
                pss_status = "PASS" if ref.get("pss_detected") else "MISS"
                sss_status = f"{ref.get('sss_score', 0.0):.2f}"
                mib_status = "NONE"

            rows.append({
                "burst_index": b_idx,
                "seq": b["seq"],
                "ts_us": b["ts_us"],
                "capture_us": b["capture_us"],
                "gap_us": b["gap_us"],
                "sample_count": b["sample_count"],
                "center_freq_mhz": round(fc_mhz, 3),
                "spectrum_snr_db": round(sp["snr_db"], 2),
                "dc_offset_mag": round(nsc["dc_offset_mag"], 2),
                "dc_removed_mag": burst_dc_removed,
                "clipping_pct": round(nsc["clipping_pct"], 4),
                "notches_applied": burst_notches,
                "spur_suppression_db": round(burst_spur_supp_db, 2),
                "standard": chosen_std,
                "pci": pci,
                "sfn": sfn,
                "bw_mhz": bw_mhz,
                "tx_ports": tx_ports,
                "pbch_equalizer": pbch_eq,
                "scs_common_khz": (nr_res.get("scs_common_khz") if chosen_std == "NR" and nr_res else None),
                "cfo_hz": cfo_hz,
                "apparent_cfo_hz": apparent_cfo_hz,
                "apparent_ppm": apparent_ppm,
                "xtal_ppm": xtal_ppm,
                "cfo_decomposition": cfo_decomp,
                "rx_xtal_vs_center_vs_doppler": cfo_decomp["rx_xtal_vs_center_vs_doppler"],
                "pss_status": pss_status,
                "sss_status": sss_status,
                "mib_status": mib_status,
                "verdict": verdict,
                "lte": lte_res,
                "nr": nr_res,
            })

        # Discontinuous multi-burst consensus combining (WP3 combine_multiburst_observations).
        sess_fc_mhz = (float(sess["center_freq_hz"]) / 1e6) if sess.get("center_freq_hz") else 0.0
        lte_fc_ref = float(statistics.median(lte_obs_freqs_mhz)) if lte_obs_freqs_mhz else (sess_fc_mhz if sess_fc_mhz > 0 else 1.0)
        nr_fc_ref = float(statistics.median(nr_obs_freqs_mhz)) if nr_obs_freqs_mhz else (sess_fc_mhz if sess_fc_mhz > 0 else 1.0)

        lte_consensus = (
            cell_stress.combine_multiburst_observations(lte_raw_obs, carrier_freq_mhz=lte_fc_ref, rat="lte")
            if lte_raw_obs
            else None
        )
        nr_consensus = (
            cell_stress.combine_multiburst_observations(nr_raw_obs, carrier_freq_mhz=nr_fc_ref, rat="nr")
            if nr_raw_obs
            else None
        )
        primary_consensus: dict[str, Any] | None = None
        for cand_cons in (lte_consensus, nr_consensus):
            if cand_cons is None:
                continue
            if primary_consensus is None:
                primary_consensus = cand_cons
            elif cand_cons.get("consensus_mib_valid") and not primary_consensus.get("consensus_mib_valid"):
                primary_consensus = cand_cons
            elif cand_cons.get("consensus_locked") and not primary_consensus.get("consensus_locked"):
                primary_consensus = cand_cons
            elif cand_cons.get("detected_bursts", 0) > primary_consensus.get("detected_bursts", 0):
                primary_consensus = cand_cons

        median_app_cfo = (
            float(primary_consensus["cfo_trimmed_median_hz"])
            if (primary_consensus and primary_consensus.get("cfo_trimmed_median_hz") is not None)
            else (float(statistics.median(decoded_cfos_hz)) if decoded_cfos_hz else None)
        )
        summary_fc_mhz = (
            float(primary_consensus["carrier_freq_mhz"])
            if (primary_consensus and primary_consensus.get("carrier_freq_mhz") and sess_fc_mhz > 0)
            else sess_fc_mhz
        )
        session_cfo_decomp = build_cfo_decomposition(
            median_app_cfo,
            summary_fc_mhz,
            carrier_center_offset_hz=carrier_center_offset_hz,
            doppler_hz=doppler_hz,
            target_motion=motion_clean,
        )

        decoded_count = sum(1 for r in rows if r["verdict"] != "no_indoor_decode")
        no_decode_count = len(rows) - decoded_count
        elapsed_ms = round((time.monotonic() - t_start) * 1000.0, 2)
        overall_verdict = "decoded" if decoded_count > 0 else "no_indoor_decode"
        cons_mib = (primary_consensus or {}).get("consensus_mib") or {}

        result = {
            "schema": "fg-observatory-cellular-v2",
            "decoder_backend": "analysis/cellular_decoder_stress.py",
            "session_id": sess["id"],
            "iq_available": True,
            "reused_from_disk": False,
            "predecoded_source": None,
            "parameters": {
                "standard": std_clean,
                "max_cfo_hz": float(max_cfo_hz),
                "decimator": dec_clean,
                "remove_dc": bool(remove_dc),
                "notch_spurs": bool(notch_spurs),
                "target_motion": motion_clean,
                "carrier_center_offset_hz": float(carrier_center_offset_hz),
                "doppler_hz": float(doppler_hz),
            },
            "verdict": overall_verdict,
            "elapsed_ms": elapsed_ms,
            "rerun_triggered": bool(force_rerun),
            "honesty_note": (
                "WP3 hardened per-burst isolation enforced via analysis/cellular_decoder_stress.py "
                "(DC removal, width-guarded FFT narrowband spur notching, 1/2/4-port CRS+SFBC LTE PBCH, "
                "DMRS-MRC 5G NR PBCH, and discontinuous multi-burst consensus — never concatenated across gaps). "
                "Measured apparent CFO is decomposed into RX XTAL, nominal carrier center offset, and Doppler."
            ),
            "consensus": {
                "lte": lte_consensus,
                "nr": nr_consensus,
                "primary": primary_consensus,
            },
            "cfo_decomposition": session_cfo_decomp,
            "rx_xtal_vs_center_vs_doppler": session_cfo_decomp["rx_xtal_vs_center_vs_doppler"],
            "summary": {
                "burst_count": len(rows),
                "decoded_bursts": decoded_count,
                "no_decode_bursts": no_decode_count,
                "unique_pcis": unique_pcis,
                "tx_ports_detected": sorted(tx_ports_set),
                "total_notches_applied": total_notches,
                "max_spur_suppression_db": round(max_spur_supp_db, 2),
                "median_apparent_cfo_hz": session_cfo_decomp["apparent_cfo_hz"],
                "median_apparent_ppm": session_cfo_decomp["apparent_ppm"],
                "median_xtal_ppm": (
                    round(float(statistics.median(decoded_xtal_ppms)), 3)
                    if decoded_xtal_ppms
                    else session_cfo_decomp["estimated_rx_xtal_ppm"]
                ),
                "xtal_attribution_valid": session_cfo_decomp["xtal_attribution_valid"],
                "rx_xtal_vs_center_vs_doppler": session_cfo_decomp["rx_xtal_vs_center_vs_doppler"],
                "consensus_locked": bool((primary_consensus or {}).get("consensus_locked", False)),
                "consensus_pci": (primary_consensus or {}).get("consensus_pci"),
                "consensus_rat": (primary_consensus or {}).get("rat"),
                "consensus_mib_valid": bool((primary_consensus or {}).get("consensus_mib_valid", False)),
                "consensus_tx_ports": cons_mib.get("num_tx_ports"),
            },
            "bursts": rows,
        }
        with self._lock:
            self._cellular_cache[cache_key] = result
            self._decoded_status_cache[sess["id"]] = (decoded_count > 0, decoded_count, list(unique_pcis))
        return result

    def get_cellular(
        self,
        raw_session_id: str,
        *,
        standard: str = "both",
        max_cfo_hz: float = 60_000.0,
        decimator: str = "fir",
        remove_dc: bool = True,
        notch_spurs: bool = True,
        target_motion: str = "static_terrestrial",
        carrier_center_offset_hz: float = 0.0,
        doppler_hz: float = 0.0,
        force_rerun: bool = False,
    ) -> dict[str, Any]:
        sess = self.get_session(raw_session_id)
        std_clean, dec_clean, motion_clean = self._validate_cellular_params(
            standard=standard,
            max_cfo_hz=max_cfo_hz,
            decimator=decimator,
            target_motion=target_motion,
        )
        cache_key = (
            sess["id"],
            std_clean,
            round(float(max_cfo_hz), 1),
            dec_clean,
            bool(remove_dc),
            bool(notch_spurs),
            motion_clean,
            round(float(carrier_center_offset_hz), 1),
            round(float(doppler_hz), 1),
        )
        if not force_rerun:
            with self._lock:
                cached = self._cellular_cache.get(cache_key)
                if cached is not None:
                    return cached
            predecoded_res = self._try_reuse_predecoded_cellular(
                sess,
                std_clean=std_clean,
                max_cfo_hz=max_cfo_hz,
                dec_clean=dec_clean,
                remove_dc=remove_dc,
                notch_spurs=notch_spurs,
                motion_clean=motion_clean,
                carrier_center_offset_hz=carrier_center_offset_hz,
                doppler_hz=doppler_hz,
            )
            if predecoded_res is not None:
                dec_cnt = int(predecoded_res["summary"]["decoded_bursts"])
                with self._lock:
                    self._cellular_cache[cache_key] = predecoded_res
                    self._decoded_status_cache[sess["id"]] = (
                        dec_cnt > 0,
                        dec_cnt,
                        list(predecoded_res["summary"]["unique_pcis"]),
                    )
                return predecoded_res

        if not sess["has_iq"] or not sess.get("bursts"):
            return self._cellular_not_applicable_doc(
                sess,
                motion_clean=motion_clean,
                carrier_center_offset_hz=carrier_center_offset_hz,
                doppler_hz=doppler_hz,
            )

        params_dict = {
            "standard": std_clean,
            "max_cfo_hz": float(max_cfo_hz),
            "decimator": dec_clean,
            "remove_dc": bool(remove_dc),
            "notch_spurs": bool(notch_spurs),
            "target_motion": motion_clean,
            "carrier_center_offset_hz": float(carrier_center_offset_hz),
            "doppler_hz": float(doppler_hz),
            "force_rerun": bool(force_rerun),
        }
        return self._decode_queue.run_sync(
            session_id=sess["id"],
            params=params_dict,
            fn=lambda: self._compute_cellular_uncached(
                sess,
                cache_key=cache_key,
                std_clean=std_clean,
                max_cfo_hz=max_cfo_hz,
                dec_clean=dec_clean,
                remove_dc=remove_dc,
                notch_spurs=notch_spurs,
                motion_clean=motion_clean,
                carrier_center_offset_hz=carrier_center_offset_hz,
                doppler_hz=doppler_hz,
                force_rerun=force_rerun,
            ),
        )

    def submit_cellular_job(
        self,
        raw_session_id: str,
        *,
        standard: str = "both",
        max_cfo_hz: float = 60_000.0,
        decimator: str = "fir",
        remove_dc: bool = True,
        notch_spurs: bool = True,
        target_motion: str = "static_terrestrial",
        carrier_center_offset_hz: float = 0.0,
        doppler_hz: float = 0.0,
        force_rerun: bool = True,
    ) -> dict[str, Any]:
        """Enqueue a non-blocking cellular decode job onto the single-worker bounded queue (HTTP 202)."""
        sess = self.get_session(raw_session_id)
        std_clean, dec_clean, motion_clean = self._validate_cellular_params(
            standard=standard,
            max_cfo_hz=max_cfo_hz,
            decimator=decimator,
            target_motion=target_motion,
        )
        cache_key = (
            sess["id"],
            std_clean,
            round(float(max_cfo_hz), 1),
            dec_clean,
            bool(remove_dc),
            bool(notch_spurs),
            motion_clean,
            round(float(carrier_center_offset_hz), 1),
            round(float(doppler_hz), 1),
        )
        params_dict = {
            "standard": std_clean,
            "max_cfo_hz": float(max_cfo_hz),
            "decimator": dec_clean,
            "remove_dc": bool(remove_dc),
            "notch_spurs": bool(notch_spurs),
            "target_motion": motion_clean,
            "carrier_center_offset_hz": float(carrier_center_offset_hz),
            "doppler_hz": float(doppler_hz),
            "force_rerun": bool(force_rerun),
        }

        def _job_runner() -> dict[str, Any]:
            if not force_rerun:
                predecoded_res = self._try_reuse_predecoded_cellular(
                    sess,
                    std_clean=std_clean,
                    max_cfo_hz=max_cfo_hz,
                    dec_clean=dec_clean,
                    remove_dc=remove_dc,
                    notch_spurs=notch_spurs,
                    motion_clean=motion_clean,
                    carrier_center_offset_hz=carrier_center_offset_hz,
                    doppler_hz=doppler_hz,
                )
                if predecoded_res is not None:
                    return predecoded_res
            return self._compute_cellular_uncached(
                sess,
                cache_key=cache_key,
                std_clean=std_clean,
                max_cfo_hz=max_cfo_hz,
                dec_clean=dec_clean,
                remove_dc=remove_dc,
                notch_spurs=notch_spurs,
                motion_clean=motion_clean,
                carrier_center_offset_hz=carrier_center_offset_hz,
                doppler_hz=doppler_hz,
                force_rerun=force_rerun,
            )

        snap, _ = self._decode_queue.submit(
            session_id=sess["id"],
            params=params_dict,
            fn=_job_runner,
            mode="async",
        )
        return {
            "schema": "fg-observatory-job-v1",
            "accepted": True,
            "job_id": snap["job_id"],
            "status": snap["status"],
            "session_id": sess["id"],
            "job_url": f"/api/jobs/{snap['job_id']}",
            "job": snap,
            "queue": self._decode_queue.get_metrics(),
        }


# =====================================================================
# HTTP Request Handler & Server Factory
# =====================================================================


def _parse_float_param(
    query: dict[str, list[str]],
    name: str,
    default: float | None,
    *,
    lo: float | None = None,
    hi: float | None = None,
) -> float | None:
    vals = query.get(name)
    if not vals or vals[0] == "":
        return default
    try:
        val = float(vals[0])
    except ValueError as exc:
        raise ValueError(f"invalid numeric parameter {name!r}: {vals[0]!r}") from exc
    if not math.isfinite(val):
        raise ValueError(f"non-finite parameter {name!r}")
    if lo is not None and val < lo:
        raise ValueError(f"parameter {name!r}={val} below minimum {lo}")
    if hi is not None and val > hi:
        raise ValueError(f"parameter {name!r}={val} above maximum {hi}")
    return val


def _parse_bool_param(query: dict[str, list[str]], name: str, default: bool) -> bool:
    vals = query.get(name)
    if not vals or vals[0] == "":
        return default
    raw = vals[0].strip().lower()
    if raw in ("1", "true", "yes", "on"):
        return True
    if raw in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"invalid boolean parameter {name!r}: {vals[0]!r}")


class RadioObservatoryServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        *,
        store: ObservatoryStore,
        quiet: bool = False,
    ) -> None:
        self.store = store
        self.quiet = quiet
        super().__init__(server_address, handler_cls)

    def server_close(self) -> None:
        try:
            self.store.close()
        finally:
            super().server_close()


class RadioObservatoryHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        if getattr(self.server, "quiet", False):
            return
        super().log_message(format, *args)

    def _send_bytes(
        self,
        status: int,
        payload: bytes,
        content_type: str,
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; connect-src 'self'; font-src 'self'; object-src 'none'",
        )
        if extra_headers:
            for hk, hv in extra_headers.items():
                self.send_header(hk, hv)
        self.end_headers()
        self.wfile.write(payload)

    def _send_json(
        self,
        status: int,
        data: Any,
        *,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        body = (json.dumps(data, ensure_ascii=False) + "\n").encode("utf-8")
        self._send_bytes(status, body, "application/json; charset=utf-8", extra_headers=extra_headers)

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValueError("invalid Content-Length") from exc
        if length <= 0:
            return {}
        if length > 262_144:
            raise ValueError("request body exceeds 256 KB limit")
        raw = self.rfile.read(length)
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON body must be an object")
        return parsed

    def _serve_static(self, rel_name: str) -> None:
        try:
            target = resolve_confined_path(STATIC_DIR, rel_name)
        except PathTraversalError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc), "status": 403})
            return
        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "static asset not found", "status": 404})
            return
        ctype = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        self._send_bytes(HTTPStatus.OK, target.read_bytes(), ctype)

    def _handle_sky_passes(self, query: dict[str, list[str]], body: dict[str, Any] | None = None) -> None:
        obs_lat = _parse_float_param(query, "lat", sky.DEFAULT_OBSERVER_LAT, lo=-90.0, hi=90.0)
        obs_lon = _parse_float_param(query, "lon", sky.DEFAULT_OBSERVER_LON, lo=-180.0, hi=180.0)
        alt_m = _parse_float_param(query, "alt_m", sky.DEFAULT_OBSERVER_ALT_M, lo=-500.0, hi=100_000.0)
        hours = _parse_float_param(query, "hours", 12.0, lo=0.25, hi=168.0)
        min_el = _parse_float_param(query, "min_el", 5.0, lo=0.0, hi=89.0)
        freq_mhz = _parse_float_param(query, "freq_mhz", None, lo=1.0, hi=100_000.0)
        sat_filter = (query.get("sat", [""])[0] or "").strip()
        start_utc_str = (query.get("start_utc", [""])[0] or "").strip()
        prop_mode = (query.get("propagator", ["kepler_j2"])[0] or "kepler_j2").strip().lower()

        if body:
            if "lat" in body and body["lat"] is not None:
                obs_lat = float(body["lat"])
            if "lon" in body and body["lon"] is not None:
                obs_lon = float(body["lon"])
            if "alt_m" in body and body["alt_m"] is not None:
                alt_m = float(body["alt_m"])
            if "hours" in body and body["hours"] is not None:
                hours = float(body["hours"])
            if "min_el" in body and body["min_el"] is not None:
                min_el = float(body["min_el"])
            if "freq_mhz" in body and body["freq_mhz"] not in (None, ""):
                freq_mhz = float(body["freq_mhz"])
            if "start_utc" in body and body["start_utc"]:
                start_utc_str = str(body["start_utc"]).strip()
            if "propagator" in body and body["propagator"]:
                prop_mode = str(body["propagator"]).strip().lower()

        if prop_mode not in ALLOWED_SKY_PROPAGATORS:
            raise ValueError(
                f"unsupported propagator {prop_mode!r}; expected one of {sorted(ALLOWED_SKY_PROPAGATORS)}"
            )

        start_dt: dt.datetime | None = None
        if start_utc_str:
            norm = start_utc_str.replace("Z", "+00:00")
            try:
                start_dt = dt.datetime.fromisoformat(norm)
            except ValueError as exc:
                raise ValueError(f"invalid start_utc ISO timestamp: {start_utc_str!r}") from exc

        sats: list[sky.TLEElement]
        if body and body.get("tle_text"):
            sats = sky.parse_tle_text(
                str(body["tle_text"]),
                default_freq_mhz=freq_mhz if freq_mhz is not None else 145.800,
                verify_checksum=bool(body.get("verify_checksum", True)),
            )
        else:
            sats = sky.get_builtin_catalog()
            if sat_filter:
                low = sat_filter.lower()
                sats = [
                    s for s in sats
                    if low in s.name.lower() or low == str(s.norad_id)
                ]
                if not sats:
                    raise ValueError(f"no catalog satellite matches {sat_filter!r}")

        assert obs_lat is not None and obs_lon is not None and alt_m is not None
        assert hours is not None and min_el is not None
        res = sky.predict_passes(
            sats,
            obs_lat=obs_lat,
            obs_lon=obs_lon,
            alt_m=alt_m,
            start_utc=start_dt,
            hours=hours,
            min_elevation_deg=min_el,
            freq_mhz_override=freq_mhz,
            propagator=prop_mode,
        )
        self._send_json(HTTPStatus.OK, res)

    def _handle_sky_attribute(self, query: dict[str, list[str]], body: dict[str, Any] | None = None) -> None:
        b = body or {}
        obs_freq_default = _as_optional_float(b.get("observed_freq_mhz"))
        obs_freq = _parse_float_param(query, "observed_freq_mhz", obs_freq_default, lo=1.0, hi=100_000.0)
        if obs_freq is None:
            raise ValueError("observed_freq_mhz is required")

        obs_cfo_default = _as_optional_float(b.get("observed_cfo_hz"))
        obs_cfo = _parse_float_param(query, "observed_cfo_hz", obs_cfo_default, lo=-5_000_000.0, hi=5_000_000.0)

        obs_rate_default = _as_optional_float(b.get("observed_doppler_rate_hz_s"))
        obs_rate = _parse_float_param(query, "observed_doppler_rate_hz_s", obs_rate_default, lo=-50_000.0, hi=50_000.0)

        rx_unc_default = _as_optional_float(b.get("rx_xtal_uncertainty_hz"))
        if rx_unc_default is None:
            rx_unc_default = sky.DEFAULT_RX_XTAL_UNCERTAINTY_HZ
        rx_unc = _parse_float_param(query, "rx_xtal_uncertainty_hz", rx_unc_default, lo=0.0, hi=1_000_000.0)
        assert rx_unc is not None

        band_tol_default = _as_optional_float(b.get("band_tolerance_mhz"))
        if band_tol_default is None:
            band_tol_default = sky.DEFAULT_BAND_TOLERANCE_MHZ
        band_tol = _parse_float_param(query, "band_tolerance_mhz", band_tol_default, lo=0.001, hi=50.0)
        assert band_tol is not None

        min_el_default = _as_optional_float(b.get("min_elevation_deg"))
        if min_el_default is None:
            min_el_default = 0.0
        min_el = _parse_float_param(query, "min_elevation_deg", min_el_default, lo=0.0, hi=89.0)
        assert min_el is not None

        req_rate = (
            bool(b["require_doppler_rate"])
            if "require_doppler_rate" in b
            else _parse_bool_param(query, "require_doppler_rate", False)
        )
        rej_stale = (
            bool(b["reject_stale_tle"])
            if "reject_stale_tle" in b
            else _parse_bool_param(query, "reject_stale_tle", False)
        )

        obs_time_raw = b.get("obs_time_utc") or (query.get("obs_time_utc", [""])[0] or "").strip() or None
        observations = b.get("observations")
        if observations is not None and not isinstance(observations, list):
            raise ValueError("observations must be a JSON array")

        passes_input = b.get("passes")
        if passes_input is not None:
            if not isinstance(passes_input, list):
                raise ValueError("passes must be a JSON array")
            passes_list = passes_input
            propagator_used = str(b.get("propagator") or "caller_supplied")
            tle_staleness = None
        else:
            obs_lat = _parse_float_param(
                query, "lat", _as_optional_float(b.get("lat")) if b.get("lat") is not None else sky.DEFAULT_OBSERVER_LAT,
                lo=-90.0, hi=90.0,
            )
            obs_lon = _parse_float_param(
                query, "lon", _as_optional_float(b.get("lon")) if b.get("lon") is not None else sky.DEFAULT_OBSERVER_LON,
                lo=-180.0, hi=180.0,
            )
            alt_m = _parse_float_param(
                query, "alt_m", _as_optional_float(b.get("alt_m")) if b.get("alt_m") is not None else sky.DEFAULT_OBSERVER_ALT_M,
                lo=-500.0, hi=100_000.0,
            )
            freq_override = _parse_float_param(
                query, "freq_mhz", _as_optional_float(b.get("freq_mhz")), lo=1.0, hi=100_000.0
            )
            prop_mode = str(b.get("propagator") or (query.get("propagator", ["sgp4"])[0] or "sgp4")).strip().lower()
            if prop_mode not in ALLOWED_SKY_PROPAGATORS:
                raise ValueError(
                    f"unsupported propagator {prop_mode!r}; expected one of {sorted(ALLOWED_SKY_PROPAGATORS)}"
                )
            sat_filter = str(b.get("sat") or (query.get("sat", [""])[0] or "")).strip()
            if b.get("tle_text"):
                sats = sky.parse_tle_text(
                    str(b["tle_text"]),
                    default_freq_mhz=freq_override if freq_override is not None else obs_freq,
                    verify_checksum=bool(b.get("verify_checksum", True)),
                )
            else:
                sats = sky.get_builtin_catalog()
                if sat_filter:
                    low = sat_filter.lower()
                    sats = [s for s in sats if low in s.name.lower() or low == str(s.norad_id)]
                    if not sats:
                        raise ValueError(f"no catalog satellite matches {sat_filter!r}")

            ref_t = sky._parse_utc_timestamp(obs_time_raw) if obs_time_raw is not None else (
                sky._parse_utc_timestamp(observations[0].get("obs_time_utc"))
                if (observations and isinstance(observations[0], dict) and observations[0].get("obs_time_utc"))
                else sky.ensure_utc(None)
            )
            assert obs_lat is not None and obs_lon is not None and alt_m is not None
            pred = sky.predict_passes(
                sats,
                obs_lat=obs_lat,
                obs_lon=obs_lon,
                alt_m=alt_m,
                start_utc=ref_t - dt.timedelta(hours=1.0),
                hours=2.0,
                min_elevation_deg=0.0,
                freq_mhz_override=freq_override,
                propagator=prop_mode,
            )
            passes_list = pred["passes"]
            propagator_used = pred["propagator"]
            tle_staleness = pred.get("tle_staleness")

        res = sky.attribute_signal_to_pass(
            obs_freq,
            obs_cfo,
            obs_time_raw,
            passes_list,
            rx_xtal_uncertainty_hz=rx_unc,
            observed_doppler_rate_hz_s=obs_rate,
            observations=observations,
            band_tolerance_mhz=band_tol,
            min_elevation_deg=min_el,
            require_doppler_rate=req_rate,
            reject_stale_tle=rej_stale,
        )
        res["propagator"] = propagator_used
        if tle_staleness is not None:
            res["tle_staleness"] = tle_staleness
        self._send_json(HTTPStatus.OK, res)

    def _dispatch(self, method: str) -> None:
        raw_url = self.path
        parsed = urllib.parse.urlsplit(raw_url)
        raw_path = parsed.path
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)

        # Global early path-traversal barrier on raw request URI path & query path params.
        if _contains_traversal_tokens(raw_path):
            self._send_json(
                HTTPStatus.FORBIDDEN,
                {"error": "path traversal rejected", "status": 403},
            )
            return
        for qk in ("path", "file", "dir", "session", "id"):
            for qv in query.get(qk, ()):
                if _contains_traversal_tokens(qv):
                    self._send_json(
                        HTTPStatus.FORBIDDEN,
                        {"error": f"path traversal rejected in query parameter {qk!r}", "status": 403},
                    )
                    return

        store: ObservatoryStore = self.server.store  # type: ignore[attr-defined]
        srv_host, srv_port = self.server.server_address[:2]

        try:
            # Static dashboard files (GET only).
            if method == "GET" and raw_path in ("/", "/index.html"):
                self._serve_static("index.html")
                return
            if method == "GET" and raw_path.startswith("/static/"):
                self._serve_static(raw_path[len("/static/"):])
                return
            if method == "GET" and raw_path in ("/style.css", "/app.js"):
                self._serve_static(raw_path.lstrip("/"))
                return

            # Health & metadata API.
            if method == "GET" and raw_path == "/api/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "service": "flippergotchi-radio-observatory",
                        "schema_version": SCHEMA_VERSION,
                        "host": str(srv_host),
                        "port": int(srv_port),
                        "localhost_only": str(srv_host).lower() in LOOPBACK_HOSTS,
                        "offline_only": True,
                        "has_numpy": sdr.HAS_NUMPY,
                        "dsp_backend": "analysis/sdr_signal_analysis.py",
                        "cellular_decoder_backend": "analysis/cellular_decoder_stress.py",
                        "ephemeris_backend": "analysis/sky_ephemeris.py",
                        "session_count": len(store.list_sessions(auto_refresh=True)),
                        "decode_queue": store.get_decode_queue_metrics(),
                    },
                )
                return

            # Background cellular decode jobs API (single-worker bounded queue).
            if raw_path == "/api/jobs" and method == "GET":
                lim_v = int(_parse_float_param(query, "limit", 32.0, lo=1.0, hi=128.0) or 32)
                self._send_json(HTTPStatus.OK, store.list_jobs(limit=lim_v))
                return

            if raw_path.startswith("/api/jobs/") and method == "GET":
                raw_jid = raw_path[len("/api/jobs/"):]
                if not raw_jid or "/" in raw_jid:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "malformed job endpoint path", "status": 400},
                    )
                    return
                self._send_json(HTTPStatus.OK, store.get_job(raw_jid))
                return

            # Live continuous acquisition status API.
            if method == "GET" and raw_path == "/api/live/status":
                self._send_json(HTTPStatus.OK, store.get_live_status())
                return

            # Sessions catalog & history search/filter API (dynamic rescan on request).
            if method == "GET" and raw_path == "/api/sessions":
                q_val = (query.get("q", [""])[0] or "").strip()
                kind_val = (query.get("kind", [""])[0] or "").strip()
                band_val = (query.get("band", [""])[0] or "").strip()
                decoded_only = _parse_bool_param(query, "decoded_only", False)
                all_sessions = store.list_sessions(auto_refresh=True)
                filtered = (
                    store.list_sessions(
                        auto_refresh=False,
                        q=q_val,
                        kind=kind_val,
                        band=band_val,
                        decoded_only=decoded_only,
                    )
                    if (q_val or kind_val or band_val or decoded_only)
                    else all_sessions
                )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "schema": "fg-observatory-sessions-v1",
                        "sessions": filtered,
                        "total_count": len(all_sessions),
                        "filtered_count": len(filtered),
                        "filters": {
                            "q": q_val,
                            "kind": kind_val,
                            "band": band_val,
                            "decoded_only": decoded_only,
                        },
                        "allowed_root_count": len(store.allowed_roots()),
                    },
                )
                return

            # Sky ephemeris API.
            if raw_path == "/api/sky/catalog" and method == "GET":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "schema": "fg-sky-catalog-v1",
                        "default_observer": {
                            "name": sky.DEFAULT_OBSERVER_NAME,
                            "lat": sky.DEFAULT_OBSERVER_LAT,
                            "lon": sky.DEFAULT_OBSERVER_LON,
                            "alt_m": sky.DEFAULT_OBSERVER_ALT_M,
                        },
                        "catalog": [s.to_summary_dict() for s in sky.get_builtin_catalog()],
                    },
                )
                return

            if raw_path == "/api/sky/passes" and method in ("GET", "POST"):
                body = self._read_json_body() if method == "POST" else None
                self._handle_sky_passes(query, body=body)
                return

            if raw_path == "/api/sky/attribute" and method in ("GET", "POST"):
                body = self._read_json_body() if method == "POST" else None
                self._handle_sky_attribute(query, body=body)
                return

            # Session-scoped REST API: /api/session/<id>/<endpoint>
            if raw_path.startswith("/api/session/"):
                rest = raw_path[len("/api/session/"):]
                parts = rest.split("/")
                if len(parts) != 2 or not parts[0] or not parts[1]:
                    self._send_json(
                        HTTPStatus.BAD_REQUEST,
                        {"error": "malformed session endpoint path", "status": 400},
                    )
                    return
                raw_sid, endpoint = parts[0], parts[1]
                sid = validate_session_id(raw_sid)

                if endpoint == "overview" and method == "GET":
                    self._send_json(HTTPStatus.OK, store.get_overview(sid))
                    return

                if endpoint == "spectrum" and method == "GET":
                    burst_p = (query.get("burst", ["all"])[0] or "all").strip()
                    fft_v = int(_parse_float_param(query, "fft_size", 512.0, lo=64.0, hi=2048.0) or 512)
                    win_v = (query.get("window", ["hann"])[0] or "hann").strip()
                    rm_dc = _parse_bool_param(query, "remove_dc", True)
                    self._send_json(
                        HTTPStatus.OK,
                        store.get_spectrum(
                            sid,
                            burst_param=burst_p,
                            fft_size=fft_v,
                            window=win_v,
                            remove_dc=rm_dc,
                        ),
                    )
                    return

                if endpoint == "waterfall" and method == "GET":
                    fft_v = int(_parse_float_param(query, "fft_size", 256.0, lo=64.0, hi=2048.0) or 256)
                    win_v = (query.get("window", ["hann"])[0] or "hann").strip()
                    rm_dc = _parse_bool_param(query, "remove_dc", True)
                    self._send_json(
                        HTTPStatus.OK,
                        store.get_waterfall(sid, fft_size=fft_v, window=win_v, remove_dc=rm_dc),
                    )
                    return

                if endpoint == "iq" and method == "GET":
                    b_idx = int(_parse_float_param(query, "burst", 0.0, lo=0.0, hi=1024.0) or 0)
                    max_pts = int(_parse_float_param(query, "max_points", 512.0, lo=32.0, hi=1024.0) or 512)
                    self._send_json(
                        HTTPStatus.OK,
                        store.get_iq(sid, burst_index=b_idx, max_points=max_pts),
                    )
                    return

                if endpoint == "cellular" and method in ("GET", "POST"):
                    body = self._read_json_body() if method == "POST" else {}
                    std_v = str(body.get("standard") or (query.get("standard", ["both"])[0] or "both")).strip()
                    dec_v = str(body.get("decimator") or (query.get("decimator", ["fir"])[0] or "fir")).strip()
                    cfo_default = float(body["max_cfo_hz"]) if "max_cfo_hz" in body else 60_000.0
                    max_cfo = _parse_float_param(query, "max_cfo_hz", cfo_default, lo=0.0, hi=120_000.0)
                    rm_dc = (
                        bool(body["remove_dc"])
                        if "remove_dc" in body
                        else _parse_bool_param(query, "remove_dc", True)
                    )
                    notch_sp = (
                        bool(body["notch_spurs"])
                        if "notch_spurs" in body
                        else _parse_bool_param(query, "notch_spurs", True)
                    )
                    motion_v = str(
                        body.get("target_motion")
                        or (query.get("target_motion", ["static_terrestrial"])[0] or "static_terrestrial")
                    ).strip()
                    center_off_default = (
                        float(body["carrier_center_offset_hz"])
                        if "carrier_center_offset_hz" in body
                        else 0.0
                    )
                    center_off = _parse_float_param(
                        query, "carrier_center_offset_hz", center_off_default, lo=-5_000_000.0, hi=5_000_000.0
                    )
                    dopp_default = float(body["doppler_hz"]) if "doppler_hz" in body else 0.0
                    dopp_hz = _parse_float_param(
                        query, "doppler_hz", dopp_default, lo=-500_000.0, hi=500_000.0
                    )
                    force = (method == "POST") or _parse_bool_param(query, "run", False)
                    async_mode = (
                        bool(body["async"])
                        if "async" in body
                        else _parse_bool_param(query, "async", False)
                    )
                    assert max_cfo is not None and center_off is not None and dopp_hz is not None
                    if method == "POST" and async_mode:
                        job_resp = store.submit_cellular_job(
                            sid,
                            standard=std_v,
                            max_cfo_hz=max_cfo,
                            decimator=dec_v,
                            remove_dc=rm_dc,
                            notch_spurs=notch_sp,
                            target_motion=motion_v,
                            carrier_center_offset_hz=center_off,
                            doppler_hz=dopp_hz,
                            force_rerun=True,
                        )
                        self._send_json(HTTPStatus.ACCEPTED, job_resp)
                        return
                    self._send_json(
                        HTTPStatus.OK,
                        store.get_cellular(
                            sid,
                            standard=std_v,
                            max_cfo_hz=max_cfo,
                            decimator=dec_v,
                            remove_dc=rm_dc,
                            notch_spurs=notch_sp,
                            target_motion=motion_v,
                            carrier_center_offset_hz=center_off,
                            doppler_hz=dopp_hz,
                            force_rerun=force,
                        ),
                    )
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": f"unknown session endpoint {endpoint!r}", "status": 404})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"endpoint not found: {raw_path}", "status": 404})

        except PathTraversalError as exc:
            self._send_json(HTTPStatus.FORBIDDEN, {"error": str(exc), "status": 403})
        except (SessionNotFoundError, JobNotFoundError) as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc), "status": 404})
        except DecodeQueueFullError as exc:
            self._send_json(
                HTTPStatus.TOO_MANY_REQUESTS,
                {
                    "error": str(exc),
                    "code": "decode_queue_full",
                    "status": 429,
                    "queue": exc.metrics,
                },
                extra_headers={"Retry-After": "2"},
            )
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc), "status": 400})
        except Exception as exc:  # pragma: no cover - defensive 500 handler
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": f"internal error: {type(exc).__name__}", "status": 500},
            )

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._dispatch("POST")


def create_server(
    *,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    sessions_dirs: Sequence[Path] = (),
    include_example_session: bool = True,
    include_demos: bool = True,
    decode_max_pending: int = DEFAULT_DECODE_MAX_PENDING,
    allow_remote: bool = False,
    quiet: bool = False,
) -> RadioObservatoryServer:
    """Create a configured local Radio Observatory HTTP server instance."""
    safe_host = validate_bind_host(host, allow_remote=allow_remote)
    store = ObservatoryStore(
        sessions_dirs=sessions_dirs,
        include_example_session=include_example_session,
        include_demos=include_demos,
        decode_max_pending=decode_max_pending,
    )
    return RadioObservatoryServer(
        (safe_host, int(port)),
        RadioObservatoryHandler,
        store=store,
        quiet=quiet,
    )


def run_self_check(sessions_dirs: Sequence[Path] = ()) -> dict[str, Any]:
    """Spin up an ephemeral-port localhost server and verify all 6 tabs, security, and offline HTML."""
    srv = create_server(
        host=DEFAULT_HOST,
        port=0,
        sessions_dirs=sessions_dirs,
        include_example_session=True,
        include_demos=True,
        quiet=True,
    )
    actual_host, actual_port = srv.server_address[:2]
    base_url = f"http://{actual_host}:{actual_port}"
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    def _get(path: str) -> tuple[int, bytes]:
        req = urllib.request.Request(base_url + path, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=120.0) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    def _post_json(path: str, payload: dict[str, Any]) -> tuple[int, bytes]:
        raw_body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            base_url + path,
            data=raw_body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120.0) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()

    checks: dict[str, Any] = {}
    try:
        st_idx, html_bytes = _get("/")
        html_text = html_bytes.decode("utf-8", errors="replace")
        ext_cdn = re.search(
            r"""<(?:script|link)\b[^>]*\b(?:src|href)\s*=\s*["']https?://""",
            html_text,
            re.I,
        )
        checks["index_html"] = {
            "status": st_idx,
            "bytes": len(html_bytes),
            "offline_no_external_cdn": ext_cdn is None,
            "ok": st_idx == 200 and ext_cdn is None and "FlipperGotchi" in html_text,
        }

        st_h, raw_h = _get("/api/health")
        health = json.loads(raw_h.decode("utf-8"))
        checks["health"] = {
            "status": st_h,
            "localhost_only": health.get("localhost_only"),
            "has_numpy": health.get("has_numpy"),
            "ok": st_h == 200 and health.get("status") == "ok" and bool(health.get("localhost_only")),
        }

        st_s, raw_s = _get("/api/sessions")
        sessions_doc = json.loads(raw_s.decode("utf-8"))
        sids = [s["id"] for s in sessions_doc.get("sessions", [])]
        checks["sessions"] = {
            "status": st_s,
            "count": len(sids),
            "ids": sids,
            "ok": st_s == 200 and "demo-lte-band1-multiburst" in sids,
        }

        demo_id = "demo-lte-band1-multiburst"
        st_ov, raw_ov = _get(f"/api/session/{demo_id}/overview")
        ov = json.loads(raw_ov.decode("utf-8"))
        checks["overview"] = {
            "status": st_ov,
            "burst_count": ov.get("burst_count"),
            "has_discontinuities": ov.get("timing", {}).get("has_discontinuities"),
            "ok": st_ov == 200 and ov.get("burst_count") == 4 and ov["timing"]["has_discontinuities"],
        }

        st_sp, raw_sp = _get(f"/api/session/{demo_id}/spectrum?fft_size=256")
        sp = json.loads(raw_sp.decode("utf-8"))
        checks["spectrum"] = {
            "status": st_sp,
            "snr_db": sp.get("snr_db"),
            "cfar_hits": len(sp.get("cfar_detections", [])),
            "spurs": sp.get("spur_count"),
            "ok": st_sp == 200 and sp.get("iq_available") is True and len(sp.get("psd_db", [])) == 256,
        }

        st_wf, raw_wf = _get(f"/api/session/{demo_id}/waterfall?fft_size=128")
        wf = json.loads(raw_wf.decode("utf-8"))
        checks["waterfall"] = {
            "status": st_wf,
            "gap_count": wf.get("gap_count"),
            "has_discontinuities": wf.get("has_discontinuities"),
            "capture_duty_cycle": wf.get("capture_duty_cycle"),
            "ok": st_wf == 200 and wf.get("gap_count") == 3 and wf.get("has_discontinuities") is True,
        }

        st_iq, raw_iq = _get(f"/api/session/{demo_id}/iq?burst=0")
        iq_doc = json.loads(raw_iq.decode("utf-8"))
        checks["iq_explorer"] = {
            "status": st_iq,
            "dc_offset_mag": iq_doc.get("metrics", {}).get("dc_offset_mag"),
            "clipping_pct": iq_doc.get("metrics", {}).get("clipping_pct"),
            "ok": st_iq == 200 and iq_doc.get("iq_available") is True and len(iq_doc.get("constellation_points", [])) > 0,
        }

        st_ce, raw_ce = _get(f"/api/session/{demo_id}/cellular?standard=lte&max_cfo_hz=60000")
        ce = json.loads(raw_ce.decode("utf-8"))
        burst_verdicts = [b["verdict"] for b in ce.get("bursts", [])]
        checks["cellular"] = {
            "status": st_ce,
            "decoder_backend": ce.get("decoder_backend"),
            "decoded_bursts": ce.get("summary", {}).get("decoded_bursts"),
            "no_decode_bursts": ce.get("summary", {}).get("no_decode_bursts"),
            "unique_pcis": ce.get("summary", {}).get("unique_pcis"),
            "total_notches_applied": ce.get("summary", {}).get("total_notches_applied"),
            "consensus_locked": ce.get("summary", {}).get("consensus_locked"),
            "median_apparent_ppm": ce.get("summary", {}).get("median_apparent_ppm"),
            "verdicts": burst_verdicts,
            "ok": (
                st_ce == 200
                and ce.get("decoder_backend") == "analysis/cellular_decoder_stress.py"
                and ce.get("summary", {}).get("decoded_bursts", 0) >= 3
                and ce.get("summary", {}).get("consensus_locked") is True
                and bool(ce.get("rx_xtal_vs_center_vs_doppler"))
                and "no_indoor_decode" in burst_verdicts
            ),
        }

        st_live, raw_live = _get("/api/live/status")
        live_doc = json.loads(raw_live.decode("utf-8"))
        checks["live_status"] = {
            "status": st_live,
            "active": live_doc.get("active"),
            "state": live_doc.get("state"),
            "ok": st_live == 200 and live_doc.get("schema") == "fg-observatory-live-status-v1",
        }

        st_q, raw_q = _get("/api/sessions?q=2tx&decoded_only=1")
        q_doc = json.loads(raw_q.decode("utf-8"))
        q_ids = [s["id"] for s in q_doc.get("sessions", [])]
        checks["sessions_search_filter"] = {
            "status": st_q,
            "matched_ids": q_ids,
            "ok": st_q == 200 and "demo-lte-2tx-sfbc-spur" in q_ids and "demo-spur-indoor-nodecode" not in q_ids,
        }

        st_sky, raw_sky = _get("/api/sky/passes?hours=12&min_el=5&freq_mhz=137.1&propagator=sgp4&start_utc=2026-12-27T00:00:00Z")
        sky_doc = json.loads(raw_sky.decode("utf-8"))
        checks["sky"] = {
            "status": st_sky,
            "observer": sky_doc.get("observer"),
            "propagator": sky_doc.get("propagator"),
            "pass_count": sky_doc.get("pass_count"),
            "tle_staleness_status": (sky_doc.get("tle_staleness") or {}).get("status"),
            "ok": (
                st_sky == 200
                and sky_doc.get("pass_count", 0) >= 1
                and sky_doc.get("propagator") == "sgp4_wgs72_cleanroom"
                and (sky_doc.get("tle_staleness") or {}).get("status") == "fresh"
            ),
        }

        # Verify async cellular decode job queue (202 -> /api/jobs/<id> -> completed) & /api/jobs.
        st_job_sub, raw_job_sub = _post_json(
            "/api/session/demo-nr-band7-single/cellular?async=1",
            {"standard": "nr", "max_cfo_hz": 60000, "decimator": "fir", "remove_dc": True},
        )
        job_sub = json.loads(raw_job_sub.decode("utf-8"))
        job_id = job_sub.get("job_id")
        final_job_doc: dict[str, Any] = {}
        if st_job_sub == 202 and job_id:
            deadline = time.monotonic() + 60.0
            while time.monotonic() < deadline:
                st_poll, raw_poll = _get(f"/api/jobs/{job_id}")
                if st_poll == 200:
                    final_job_doc = json.loads(raw_poll.decode("utf-8"))
                    if final_job_doc.get("status") in ("completed", "failed"):
                        break
                time.sleep(0.05)
        st_jobs_list, raw_jobs_list = _get("/api/jobs")
        jobs_list_doc = json.loads(raw_jobs_list.decode("utf-8"))
        checks["async_cellular_job_queue"] = {
            "submit_status": st_job_sub,
            "job_id": job_id,
            "final_status": final_job_doc.get("status"),
            "jobs_list_status": st_jobs_list,
            "max_workers": (jobs_list_doc.get("queue") or {}).get("max_workers"),
            "max_pending": (jobs_list_doc.get("queue") or {}).get("max_pending"),
            "max_concurrent_observed": (jobs_list_doc.get("queue") or {}).get("max_concurrent_observed"),
            "ok": (
                st_job_sub == 202
                and final_job_doc.get("status") == "completed"
                and (final_job_doc.get("job") or {}).get("result", {}).get("verdict") == "decoded"
                and st_jobs_list == 200
                and (jobs_list_doc.get("queue") or {}).get("max_workers") == 1
                and (jobs_list_doc.get("queue") or {}).get("max_concurrent_observed", 0) <= 1
            ),
        }

        # Verify fail-closed satellite signal attribution API (positive pass match vs terrestrial rejection).
        attr_ok = False
        if sky_doc.get("passes"):
            p0 = sky_doc["passes"][0]
            tr = p0["track"]
            mid_i = max(1, len(tr) // 4)
            pt = tr[mid_i]
            dt_s = max(1.0, float(tr[mid_i + 1]["t_offset_s"]) - float(tr[mid_i - 1]["t_offset_s"]))
            rate_hz_s = (float(tr[mid_i + 1]["doppler_hz"]) - float(tr[mid_i - 1]["doppler_hz"])) / dt_s
            st_ap, raw_ap = _post_json(
                "/api/sky/attribute",
                {
                    "observed_freq_mhz": p0["freq_mhz"],
                    "observed_cfo_hz": pt["doppler_hz"],
                    "obs_time_utc": pt["t_utc"],
                    "observed_doppler_rate_hz_s": rate_hz_s,
                    "rx_xtal_uncertainty_hz": 1500.0,
                    "passes": [p0],
                },
            )
            st_at, raw_at = _post_json(
                "/api/sky/attribute",
                {
                    "observed_freq_mhz": p0["freq_mhz"],
                    "observed_cfo_hz": pt["doppler_hz"],
                    "obs_time_utc": pt["t_utc"],
                    "observed_doppler_rate_hz_s": 0.0,
                    "rx_xtal_uncertainty_hz": 1500.0,
                    "passes": [p0],
                },
            )
            ap_doc = json.loads(raw_ap.decode("utf-8"))
            at_doc = json.loads(raw_at.decode("utf-8"))
            attr_ok = (
                st_ap == 200
                and ap_doc.get("attributed") is True
                and st_at == 200
                and at_doc.get("attributed") is False
                and at_doc.get("verdict") == "rejected_terrestrial_zero_doppler_rate"
            )
        checks["sky_signal_attribution"] = {
            "ok": attr_ok,
        }

        st_trav, _ = _get("/api/session/..%2F..%2FLICENSE/overview")
        checks["path_traversal_rejected"] = {
            "status": st_trav,
            "ok": st_trav in (400, 403, 404),
        }

        if "example-rc1-sample-session" in sids:
            st_ex, raw_ex = _get("/api/session/example-rc1-sample-session/overview")
            ex = json.loads(raw_ex.decode("utf-8"))
            checks["example_rc1_session"] = {
                "status": st_ex,
                "manifest_status": ex.get("walk_telemetry", {}).get("manifest_status"),
                "unique_bssids": ex.get("walk_telemetry", {}).get("unique_bssids"),
                "ok": st_ex == 200 and ex.get("walk_telemetry", {}).get("unique_bssids") == 3,
            }
    finally:
        srv.shutdown()
        srv.server_close()
        thread.join(timeout=2.0)

    passed = all(bool(item.get("ok")) for item in checks.values())
    return {
        "schema": "fg-observatory-self-check-v1",
        "bound_address": f"{actual_host}:{actual_port}",
        "passed": passed,
        "checks": checks,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"Bind address (default {DEFAULT_HOST}; non-loopback requires --allow-remote)",
    )
    parser.add_argument(
        "--allow-remote",
        action="store_true",
        help="Explicitly allow binding to a non-loopback host address",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"HTTP port (default {DEFAULT_PORT}; 0 chooses an ephemeral port)",
    )
    parser.add_argument(
        "--sessions-dir",
        action="append",
        default=[],
        help="Additional local directory containing .iq8/.json captures or Walk Survey bundles",
    )
    parser.add_argument(
        "--no-example-session",
        action="store_true",
        help="Do not auto-load examples/rc1_sample_session",
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="Run ephemeral-port API/UI/security self-check and exit",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress per-request HTTP server log output",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    sessions_dirs = [Path(p) for p in args.sessions_dir]

    if args.self_check:
        report = run_self_check(sessions_dirs=sessions_dirs)
        print(json.dumps(report, indent=2))
        return 0 if report["passed"] else 1

    try:
        srv = create_server(
            host=args.host,
            port=args.port,
            sessions_dirs=sessions_dirs,
            include_example_session=not args.no_example_session,
            allow_remote=args.allow_remote,
            quiet=args.quiet,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    actual_host, actual_port = srv.server_address[:2]
    print(
        f"FlipperGotchi Local Radio Observatory listening at http://{actual_host}:{actual_port}/ "
        f"(offline-only, {len(srv.store.list_sessions())} session(s) indexed)"
    )
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.shutdown()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
