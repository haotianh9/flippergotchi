#!/usr/bin/env python3
"""Authorized own-network WPA/WPA2 handshake audit (Lesson 21).

This tool checks whether a *captured handshake from your own access point*
would be recovered by a small, bounded dictionary. It exists so you can
measure the strength of your own Wi-Fi passphrase and confirm that your
capture pipeline actually produced a usable handshake.

It is deliberately NOT a general-purpose cracker. Every run must pass three
hard guardrails, all enforced before any key derivation happens:

  1. ``--i-own-this-network``            explicit authorization statement
  2. an owned-BSSID allowlist            the capture's AP MAC must match it
  3. offline-only operation              this tool never captures or transmits

Supported input: hashcat mode 22000 lines (``WPA*01*`` PMKID and ``WPA*02*``
EAPOL). Convert a ``.pcap``/``.pcapng`` capture with hcxtools
(``hcxpcapngtool -o capture.hc22000 capture.pcapng``) if you have it.

Two checks are always run against every allowlisted hash:

  * known-password check  -> proves the capture is real and usable for *your*
                             network (end-to-end validation)
  * dictionary check      -> reports whether the passphrase is a weak,
                             dictionary-recoverable one

Usage
-----
    python learning/tools/audit_handshake.py \
        --capture capture.hc22000 \
        --owned-bssid <redacted-bssid> \
        --known-password 'MyKnownPassphrase' \
        --i-own-this-network \
        --audit-log audit.json

Self-test the implementation (no hardware needed):

    python learning/tools/audit_handshake.py --self-test
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Safety: the built-in wordlist is intentionally small and boring. This is a
# strength *measurement*, not an exhaustive search.
# ---------------------------------------------------------------------------
BUILTIN_WORDLIST = [
    "password", "123456", "12345678", "123456789", "1234567890", "qwerty",
    "abc123", "password1", "111111", "123123", "admin", "letmein", "welcome",
    "monkey", "dragon", "sunshine", "princess", "football", "iloveyou",
    "000000", "qwerty123", "1q2w3e4r", "zaq12wsx", "1234", "12345",
    "11111111", "88888888", "12345678910", "password123", "admin123",
    "root", "toor", "guest", "test", "changeme", "default", "secret",
    "internet", "wireless", "wifi", "homewifi", "livebox", "sfr", "orange",
    "numericable", "freebox", "bbox", "dlink", "netgear", "linksys", "tplink",
]

PMK_NAME = b"PMK Name"
PRF_LABEL = b"Pairwise key expansion"


# ---------------------------------------------------------------------------
# WPA/WPA2 key derivation (IEEE 802.11i)
# ---------------------------------------------------------------------------
def derive_pmk(passphrase: str, essid: bytes) -> bytes:
    """PMK = PBKDF2-HMAC-SHA1(passphrase, SSID, 4096, 32)."""
    return hashlib.pbkdf2_hmac("sha1", passphrase.encode("utf-8"), essid, 4096, 32)


def compute_pmkid(pmk: bytes, ap_mac: bytes, sta_mac: bytes) -> bytes:
    """PMKID = HMAC-SHA1(PMK, "PMK Name" || AP || STA)[0:16]."""
    return hmac.new(pmk, PMK_NAME + ap_mac + sta_mac, hashlib.sha1).digest()[:16]


def prf_512(key: bytes, label: bytes, data: bytes) -> bytes:
    """IEEE 802.11i PRF-512 producing a 64-byte PTK."""
    out = b""
    for i in range(4):
        out += hmac.new(key, label + b"\x00" + data + bytes([i]), hashlib.sha1).digest()
    return out[:64]


def compute_ptk_kck(pmk: bytes, ap_mac: bytes, sta_mac: bytes,
                    anonce: bytes, snonce: bytes) -> bytes:
    """Return the KCK (first 16 bytes of the PTK)."""
    b = (min(ap_mac, sta_mac) + max(ap_mac, sta_mac) +
         min(anonce, snonce) + max(anonce, snonce))
    ptk = prf_512(pmk, PRF_LABEL, b)
    return ptk[:16]


def compute_eapol_mic(kck: bytes, eapol_zeroed: bytes) -> bytes:
    """MIC = HMAC-SHA1(KCK, EAPOL frame with MIC field zeroed)[0:16]."""
    return hmac.new(kck, eapol_zeroed, hashlib.sha1).digest()[:16]


# ---------------------------------------------------------------------------
# hashcat mode 22000 parsing
# ---------------------------------------------------------------------------
class Handshake:
    """One parsed mode-22000 record."""

    def __init__(self, kind: str, essid: bytes, ap_mac: bytes, sta_mac: bytes,
                 pmkid: bytes | None = None, anonce: bytes | None = None,
                 eapol: bytes | None = None, mic: bytes | None = None,
                 raw: str = ""):
        self.kind = kind          # "pmkid" | "eapol"
        self.essid = essid
        self.ap_mac = ap_mac
        self.sta_mac = sta_mac
        self.pmkid = pmkid
        self.anonce = anonce
        self.eapol = eapol
        self.mic = mic
        self.raw = raw

    def matches_password(self, passphrase: str) -> bool:
        """True if this passphrase reproduces the captured proof."""
        pmk = derive_pmk(passphrase, self.essid)
        if self.kind == "pmkid":
            return compute_pmkid(pmk, self.ap_mac, self.sta_mac) == self.pmkid
        # EAPOL: SNonce lives at offset 17..49 of the stored (MIC-zeroed) frame.
        snonce = self.eapol[17:49]
        if snonce == b"\x00" * 32:
            raise ValueError("EAPOL record has no SNonce (message 4 only?)")
        kck = compute_ptk_kck(pmk, self.ap_mac, self.sta_mac, self.anonce, snonce)
        return compute_eapol_mic(kck, self.eapol) == self.mic


def _hex(value: str) -> bytes:
    return bytes.fromhex(value) if value else b""


def parse_22000_line(line: str) -> Handshake | None:
    line = line.strip()
    if not line or line.startswith("#") or not line.startswith("WPA*"):
        return None
    parts = line.split("*")
    if len(parts) < 6:
        return None
    kind = parts[1]
    if kind == "01":  # PMKID
        return Handshake(
            "pmkid", _hex(parts[5]), _hex(parts[3]), _hex(parts[4]),
            pmkid=_hex(parts[2]), raw=line)
    if kind == "02":  # EAPOL
        return Handshake(
            "eapol", _hex(parts[5]), _hex(parts[3]), _hex(parts[4]),
            anonce=_hex(parts[6]), eapol=_hex(parts[7]), mic=_hex(parts[2]),
            raw=line)
    return None


def load_hashes(path: Path) -> list[Handshake]:
    out: list[Handshake] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        hs = parse_22000_line(line)
        if hs:
            out.append(hs)
    return out


# ---------------------------------------------------------------------------
# Guardrails
# ---------------------------------------------------------------------------
def normalize_mac(mac: str) -> str:
    return mac.replace(":", "").replace("-", "").replace(".", "").lower()


def load_owned_bssids(args) -> list[str]:
    """Owned-network allowlist from CLI and/or a targets file."""
    owned: list[str] = []
    if args.owned_bssid:
        owned.extend(normalize_mac(m) for m in args.owned_bssid)
    if args.targets_file:
        tf = Path(args.targets_file)
        if tf.exists():
            for line in tf.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                # active_targets.txt uses key=value or "bssid: aa:bb:..."
                for token in line.replace("=", " ").split():
                    if token.count(":") == 5 or token.count("-") == 5:
                        owned.append(normalize_mac(token))
    return sorted({m for m in owned if len(m) == 12})


def enforce_guardrails(args, hashes: list[Handshake]) -> list[Handshake]:
    if not args.i_own_this_network:
        die("Refusing to run: pass --i-own-this-network to confirm this is YOUR network.")
    owned = load_owned_bssids(args)
    if not owned:
        die("Refusing to run: no owned-BSSID allowlist. Pass --owned-bssid or --targets-file.")
    allowed = [h for h in hashes if h.ap_mac.hex() in owned]
    if not allowed:
        die("Refusing to run: no capture in the file matches your owned-BSSID allowlist "
            f"({', '.join(owned)}).")
    return allowed


def die(message: str) -> None:
    print(f"[BLOCKED] {message}", file=sys.stderr)
    raise SystemExit(2)


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------
def audit(args) -> int:
    capture = Path(args.capture)
    if not capture.exists():
        die(f"Capture file not found: {capture}")
    if capture.suffix.lower() in (".pcap", ".pcapng", ".cap"):
        die("Raw captures must be converted to mode 22000 first, e.g.\n"
            "    hcxpcapngtool -o capture.hc22000 " + str(capture))

    hashes = load_hashes(capture)
    if not hashes:
        die(f"No mode-22000 handshakes parsed from {capture}")

    allowed = enforce_guardrails(args, hashes)
    print(f"[guardrail] {len(hashes)} record(s) parsed, "
          f"{len(allowed)} match your owned-BSSID allowlist")

    wordlist = list(BUILTIN_WORDLIST)
    if args.wordlist:
        extra = Path(args.wordlist).read_text(encoding="utf-8", errors="ignore").splitlines()
        wordlist = [w.strip() for w in extra if w.strip()] or wordlist

    report = {
        "tool": "audit_handshake",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "capture": str(capture),
        "owned_bssids": sorted({h.ap_mac.hex() for h in allowed}),
        "wordlist_size": len(wordlist),
        "records": [],
    }

    for i, hs in enumerate(allowed):
        rec = {"index": i, "kind": hs.kind, "ap_mac": hs.ap_mac.hex(),
               "sta_mac": hs.sta_mac.hex(),
               "essid": hs.essid.decode("utf-8", errors="replace")}

        # 1) known-password validation (proves the capture is usable)
        if args.known_password:
            try:
                rec["known_password_validates"] = hs.matches_password(args.known_password)
            except ValueError as exc:
                rec["known_password_validates"] = None
                rec["note"] = str(exc)

        # 2) bounded dictionary check
        found = None
        for cand in wordlist:
            try:
                if hs.matches_password(cand):
                    found = cand
                    break
            except ValueError:
                break
        rec["dictionary_hit"] = found
        rec["verdict"] = (
            "WEAK: passphrase is in the small dictionary" if found
            else "not in this small dictionary (not proof of strength)")
        report["records"].append(rec)

        print(f"\n--- record {i} [{hs.kind}] AP={rec['ap_mac']} SSID={rec['essid']!r} ---")
        if args.known_password:
            ok = rec.get("known_password_validates")
            print(f"  known password validates capture : {ok}")
        print(f"  dictionary hit                   : {found if found else 'none'}")
        print(f"  verdict                          : {rec['verdict']}")

    if args.audit_log:
        Path(args.audit_log).write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\n[audit] wrote {args.audit_log}")
    return 0


# ---------------------------------------------------------------------------
# Self-test: prove the implementation against synthetic known answers.
# ---------------------------------------------------------------------------
def self_test() -> int:
    ssid = b"MyOwnNetwork"
    ap = bytes.fromhex("<redacted-mac>")
    sta = bytes.fromhex("aabbccddeeff")
    passphrase = "correct horse battery staple"

    pmk = derive_pmk(passphrase, ssid)
    pmkid = compute_pmkid(pmk, ap, sta)
    line01 = f"WPA*01*{pmkid.hex()}*{ap.hex()}*{sta.hex()}*{ssid.hex()}***"
    hs1 = parse_22000_line(line01)
    assert hs1 and hs1.matches_password(passphrase), "PMKID known-answer failed"
    assert not hs1.matches_password("wrong-password"), "PMKID false positive"

    anonce = bytes(range(32))
    snonce = bytes(range(32, 64))
    eapol = bytearray(121)
    eapol[17:49] = snonce          # SNonce slot
    eapol[81:97] = b"\x00" * 16    # MIC slot (zeroed, as in mode 22000)
    kck = compute_ptk_kck(pmk, ap, sta, anonce, snonce)
    mic = compute_eapol_mic(kck, bytes(eapol))
    line02 = (f"WPA*02*{mic.hex()}*{ap.hex()}*{sta.hex()}*{ssid.hex()}"
              f"*{anonce.hex()}*{bytes(eapol).hex()}*02")
    hs2 = parse_22000_line(line02)
    assert hs2 and hs2.matches_password(passphrase), "EAPOL known-answer failed"
    assert not hs2.matches_password("wrong-password"), "EAPOL false positive"

    print("self-test OK: PMKID + EAPOL known-answer vectors recovered correctly")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--capture", help="mode-22000 file to audit")
    ap.add_argument("--owned-bssid", action="append", default=[],
                    help="owned AP BSSID (repeatable)")
    ap.add_argument("--targets-file",
                    help="active_targets.txt to read owned BSSIDs from")
    ap.add_argument("--known-password", help="your known passphrase (validates the capture)")
    ap.add_argument("--wordlist", help="extra wordlist to append to the built-in one")
    ap.add_argument("--audit-log", help="write a JSON audit record here")
    ap.add_argument("--i-own-this-network", action="store_true",
                    help="REQUIRED: confirm the target network is yours")
    ap.add_argument("--self-test", action="store_true", help="run implementation self-test")
    args = ap.parse_args()

    if args.self_test:
        return self_test()
    if not args.capture:
        ap.error("--capture is required (or use --self-test)")
    return audit(args)


if __name__ == "__main__":
    raise SystemExit(main())
