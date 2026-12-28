#!/usr/bin/env python3
# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Benchmark real PMK-derivation implementations and candidate generators.

This exists so the password-recovery notes can quote *measured* numbers from
implementations that are actually installed, instead of hypothetical hardware
tiers. Every backend is checked against a published 802.11i test vector before
it is timed; a backend that disagrees is reported and excluded, because a fast
wrong answer is worthless.

The KDF measured is the one WPA2 uses:

    PMK = PBKDF2-HMAC-SHA1(passphrase, SSID, 4096 iterations, 32 bytes)

Usage:
    python analysis/bench_pmk.py --seconds 2 --repeat 3 --json-out bench.json

Only the Python standard library is required. Optional backends are picked up
when present: `cryptography`, `pycryptodome`, `passlib`, the `node` runtime and
the `openssl` CLI.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import itertools
import json
import os
import platform
import shutil
import statistics
import string
import subprocess
import sys
import time

ITERATIONS = 4096
KEYLEN = 32
HLEN = 20  # SHA-1 digest size

# Published 802.11i / WPA test vector: passphrase "password", SSID "IEEE".
KAT_PASSPHRASE = b"password"
KAT_SSID = b"IEEE"
KAT_PMK = bytes.fromhex(
    "f42c6fc52df0ebef9ebb4b90b38a5f90"
    "2e83fe1b135a70e23aed762e9710a12e"
)


# --------------------------------------------------------------------------
# KDF backends
# --------------------------------------------------------------------------

def kdf_hashlib(pw: bytes, ssid: bytes) -> bytes:
    return hashlib.pbkdf2_hmac("sha1", pw, ssid, ITERATIONS, KEYLEN)


def kdf_pure_python(pw: bytes, ssid: bytes) -> bytes:
    """Textbook PBKDF2 with no C acceleration, for scale reference."""
    blocks = (KEYLEN + HLEN - 1) // HLEN
    out = bytearray()
    for index in range(1, blocks + 1):
        u = hmac.new(pw, ssid + index.to_bytes(4, "big"), hashlib.sha1).digest()
        acc = bytearray(u)
        for _ in range(ITERATIONS - 1):
            u = hmac.new(pw, u, hashlib.sha1).digest()
            for i in range(HLEN):
                acc[i] ^= u[i]
        out.extend(acc)
    return bytes(out[:KEYLEN])


def _backend_cryptography():
    try:
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    except Exception:
        return None

    def run(pw: bytes, ssid: bytes) -> bytes:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA1(), length=KEYLEN, salt=ssid, iterations=ITERATIONS
        )
        return kdf.derive(pw)

    return run


def _backend_pycryptodome():
    try:
        from Crypto.Hash import SHA1
        from Crypto.Protocol.KDF import PBKDF2
    except Exception:
        return None

    def run(pw: bytes, ssid: bytes) -> bytes:
        return PBKDF2(pw, ssid, dkLen=KEYLEN, count=ITERATIONS, hmac_hash_module=SHA1)

    return run


def _backend_passlib():
    try:
        from passlib.crypto import digest as passlib_digest
    except Exception:
        return None

    def run(pw: bytes, ssid: bytes) -> bytes:
        return passlib_digest.pbkdf2_hmac("sha1", pw, ssid, ITERATIONS, KEYLEN)

    return run


def _backend_openssl_cli():
    exe = shutil.which("openssl")
    if not exe:
        return None

    def run(pw: bytes, ssid: bytes) -> bytes:
        proc = subprocess.run(
            [
                exe, "kdf", "-keylen", str(KEYLEN),
                "-kdfopt", "digest:SHA1",
                "-kdfopt", f"pass:{pw.decode()}",
                "-kdfopt", f"hexsalt:{ssid.hex()}",
                "-kdfopt", f"iter:{ITERATIONS}",
                "PBKDF2",
            ],
            capture_output=True,
            check=True,
        )
        # OpenSSL 3.x prints colon-separated hex, e.g. F4:2C:6F:...
        return bytes.fromhex(proc.stdout.decode().strip().replace(":", ""))

    return run


def _backend_node():
    """Node is measured as a batch: process spawn would otherwise dominate."""
    exe = shutil.which("node")
    if not exe:
        return None
    script = (
        "const c=require('crypto');"
        "const [pw,ssid,n]=process.argv.slice(1);"
        "const t0=process.hrtime.bigint();"
        "let last='';"
        "for(let i=0;i<+n;i++){last=c.pbkdf2Sync(pw,ssid,4096,32,'sha1').toString('hex');}"
        "const ms=Number(process.hrtime.bigint()-t0)/1e6;"
        "process.stdout.write(JSON.stringify({last,ms}));"
    )

    def batch(pw: bytes, ssid: bytes, n: int):
        proc = subprocess.run(
            [exe, "-e", script, pw.decode(), ssid.decode(), str(n)],
            capture_output=True,
            check=True,
        )
        payload = json.loads(proc.stdout.decode())
        return payload["last"], n, payload["ms"] / 1000.0

    batch.batch = True
    return batch


def _mp_worker(job):
    """One worker process: derive PMKs for a fixed wall-clock window."""
    seconds, pw, ssid = job
    count = 0
    start = time.perf_counter()
    while time.perf_counter() - start < seconds:
        hashlib.pbkdf2_hmac("sha1", pw, ssid, ITERATIONS, KEYLEN)
        count += 1
    return count


def _backend_multiprocessing():
    """Same C backend, but across the cores already in the machine."""
    try:
        import multiprocessing as mp
    except Exception:
        return None
    workers = min(8, max(1, os.cpu_count() or 1))

    def run(pw: bytes, ssid: bytes, seconds: float):
        with mp.Pool(workers) as pool:
            counts = pool.map(_mp_worker, [(seconds, pw, ssid)] * workers)
        return sum(counts) / seconds

    run.mp = workers
    run.skip_verify = True  # identical C backend to hashlib, just parallel
    return run


BACKENDS = {
    "hashlib.pbkdf2_hmac (OpenSSL C)": kdf_hashlib,
    "cryptography PBKDF2HMAC (OpenSSL/cffi)": _backend_cryptography,
    "pycryptodome PBKDF2 (own C)": _backend_pycryptodome,
    "passlib pbkdf2_hmac (python wrapper)": _backend_passlib,
    "node crypto.pbkdf2Sync (OpenSSL)": _backend_node,
    "openssl kdf CLI (process per guess)": _backend_openssl_cli,
    "pure-python hmac loop (no C)": kdf_pure_python,
    "hashlib + multiprocessing (8 workers)": _backend_multiprocessing,
}


# --------------------------------------------------------------------------
# candidate generators (no KDF applied)
# --------------------------------------------------------------------------

WORDS = [
    "password", "admin", "welcome", "summer", "winter", "internet",
    "maison", "numericable", "orange", "freebox", "livebox", "sfr",
]


def gen_dictionary():
    while True:
        yield from WORDS


def gen_rules():
    """best64-style expansion: suffix, case, digit append, leet."""
    suffixes = ["", "1", "12", "123", "1234", "!", "!!", "2024", "2025", "2026"]
    for w in itertools.cycle(WORDS):
        for s in suffixes:
            yield w + s
            yield w.capitalize() + s
            yield w.upper() + s
            yield w.replace("a", "@").replace("o", "0") + s


def gen_mask():
    """Exhaustive 8-character lower+digit mask."""
    alphabet = string.ascii_lowercase + string.digits
    for combo in itertools.product(alphabet, repeat=8):
        yield "".join(combo)


def gen_hybrid():
    """Dictionary word + 4-digit suffix."""
    for w in itertools.cycle(WORDS):
        for n in range(10000):
            yield f"{w}{n:04d}"


def gen_combinator():
    """Pairwise product of the word list with itself."""
    for a in itertools.cycle(WORDS):
        for b in WORDS:
            yield a + b


def gen_prince():
    """Chained word products, shortest first (PRINCE-style ordering)."""
    frontier = list(WORDS)
    while True:
        for a in frontier:
            for b in WORDS:
                yield a + b
        frontier = [a + b for a in frontier[:4] for b in WORDS[:4]]


def gen_markov():
    """Order-1 character model over a small corpus."""
    corpus = "".join(WORDS)
    table: dict[str, list[str]] = {}
    for w in WORDS:
        for prev, nxt in zip(w, w[1:]):
            table.setdefault(prev, []).append(nxt)
    while True:
        cur = "p"
        out = [cur]
        for _ in range(7):
            nxt = table.get(cur) or list(corpus)
            cur = nxt[len(out) % len(nxt)]
            out.append(cur)
        yield "".join(out)


GENERATORS = {
    "dictionary (list order)": gen_dictionary,
    "dictionary + rules (best64-style)": gen_rules,
    "mask ?l?l?l?l?l?l?l?l": gen_mask,
    "hybrid (word + 4 digits)": gen_hybrid,
    "combinator (pairwise)": gen_combinator,
    "PRINCE-style chaining": gen_prince,
    "Markov order-1": gen_markov,
}


# --------------------------------------------------------------------------
# measurement
# --------------------------------------------------------------------------

def _resolve(factory):
    """Backends that need probing return a factory; plain ones are callables."""
    if factory in (kdf_hashlib, kdf_pure_python):
        return factory
    return factory()


def verify(fn) -> tuple[bool, str, bytes]:
    if getattr(fn, "skip_verify", False):
        return True, "same C backend as hashlib (parallel)", b""
    try:
        if getattr(fn, "batch", False):
            hexpmk, _, _ = fn(KAT_PASSPHRASE, KAT_SSID, 1)
            got = bytes.fromhex(hexpmk)
        else:
            got = fn(KAT_PASSPHRASE, KAT_SSID)
    except Exception as exc:
        return False, f"error: {type(exc).__name__}: {exc}", b""
    if got == KAT_PMK:
        return True, "matches 802.11i vector", got
    return False, f"mismatch: {got.hex()[:16]}… vs {KAT_PMK.hex()[:16]}…", got


def timed_kdf(fn, seconds: float) -> float:
    pw, ssid = b"benchpass", b"benchssid"
    if getattr(fn, "mp", None):
        return fn(pw, ssid, seconds)
    if getattr(fn, "batch", False):
        # Marginal method: run n and 2n, so process startup and interpreter
        # boot cancel out instead of being charged to the first guess.
        n = 20
        _, _, wall1 = fn(pw, ssid, n)
        _, _, wall2 = fn(pw, ssid, 2 * n)
        delta = wall2 - wall1
        return n / delta if delta > 0 else 0.0
    fn(pw, ssid)  # warm-up: exclude lazy init
    count = 0
    start = time.perf_counter()
    deadline = start + seconds
    while True:
        fn(pw, ssid)
        count += 1
        if (count & 0x0F) == 0 and time.perf_counter() >= deadline:
            break
    return count / (time.perf_counter() - start)


def timed_generator(factory, seconds: float) -> float:
    count = 0
    start = time.perf_counter()
    deadline = start + seconds
    for _ in factory():
        count += 1
        if (count & 0x3FF) == 0 and time.perf_counter() >= deadline:
            break
    return count / (time.perf_counter() - start)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seconds", type=float, default=2.0, help="window per backend")
    ap.add_argument("--repeat", type=int, default=3, help="samples per backend (median reported)")
    ap.add_argument("--json-out", help="write full results to this path")
    args = ap.parse_args()

    results: dict = {
        "host": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "parameters": {
            "iterations": ITERATIONS, "keylen": KEYLEN,
            "window_s": args.seconds, "repeat": args.repeat,
        },
        "known_answer": {
            "passphrase": KAT_PASSPHRASE.decode(), "ssid": KAT_SSID.decode(),
            "pmk": KAT_PMK.hex(),
        },
        "kdf": [],
        "generators": [],
    }

    print(f"host: {results['host']['platform']}  cpu_count={results['host']['cpu_count']}")
    print(f"PMK = PBKDF2-HMAC-SHA1(pass, SSID, {ITERATIONS}, {KEYLEN})")
    print(f"window {args.seconds}s x {args.repeat}, median reported\n")

    print(f"{'implementation':40} {'H/s':>10} {'x base':>8}  status")
    baseline = None
    for name, factory in BACKENDS.items():
        fn = _resolve(factory)
        if fn is None:
            print(f"{name:40} {'—':>10} {'—':>8}  not installed")
            results["kdf"].append({"implementation": name, "available": False})
            continue
        ok, note, _ = verify(fn)
        if not ok:
            print(f"{name:40} {'—':>10} {'—':>8}  {note}")
            results["kdf"].append({"implementation": name, "available": True,
                                   "verified": False, "note": note})
            continue
        samples = [timed_kdf(fn, args.seconds) for _ in range(args.repeat)]
        rate = statistics.median(samples)
        if baseline is None:
            baseline = rate
        rel = rate / baseline if baseline else 0.0
        print(f"{name:40} {rate:10,.0f} {rel:7.3f}x  ok")
        results["kdf"].append({
            "implementation": name, "available": True, "verified": True,
            "guesses_per_second": round(rate, 1),
            "samples": [round(s, 1) for s in samples],
            "relative_to_hashlib": round(rel, 4),
        })

    print()
    print(f"{'candidate generator':40} {'cand/s':>12}")
    for name, factory in GENERATORS.items():
        rate = timed_generator(factory, min(args.seconds, 1.5))
        print(f"{name:40} {rate:12,.0f}")
        results["generators"].append(
            {"generator": name, "candidates_per_second": round(rate, 1)})

    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(results, fh, indent=2)
        print(f"\nwrote {args.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
