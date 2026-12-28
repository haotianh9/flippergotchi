# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host regression tests for RC1-1 Flipper Zero FAP release admission & lab UI.

Verifies:
1. Build profile semantics (`FLIPPERGOTCHI_PUBLIC_RELEASE=1` fail-closed default
   vs `FLIPPERGOTCHI_PROFILE_DEV=1` dev profile, single `application.fam` appid).
2. Strict release admission across ALL entry points (`action_registry.c`,
   `auto_policy.c`, `active_trials.c`, `lab_radio.c`, `flippergotchi.c` menus,
   CLI/launch arg parsing, `start_run`, worker dispatch, UART TX dispatch).
3. Zero-TX invariant for passive automation (`Auto` / `Bench` / `Walk`) in the
   public release profile (both descriptor metadata and runtime guards).
4. Fail-closed S3 backend capability negotiation (`rx_only`, unknown backend,
   missing capabilities, disarmed gate, wrong scope, power cap violations) and
   RC1-1 UART command/telemetry contract parity + secret redaction.
5. Optional host C behavioral execution test (runs automatically when `gcc` or
   `cc` is available on the host, such as on Linux CI, compiling and running the
   real C modules under BOTH `FLIPPERGOTCHI_PUBLIC_RELEASE=1` and `=0`).

Uses stdlib `unittest.TestCase` so it runs cleanly under both
`python -m unittest discover -s tests` (CI) and `pytest`.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "firmware" / "flipper_app"
SERVICES = APP / "services"

EXCLUDED_RELEASE_ACTIONS = (
    "FlipperGotchiActionKindActiveDeauthTrial",
    "FlipperGotchiActionKindEapolCaptureDeauthLab",
    "FlipperGotchiActionKindEapolCaptureManual",
    "FlipperGotchiActionKindProtocolLabAgent",
    "FlipperGotchiActionKindSdrTxTrial",
    "FlipperGotchiActionKindWifiLabSoftAp",
    "FlipperGotchiActionKindBleLabGattClient",
    "FlipperGotchiActionKindEspNowPeer",
)

DEFERRED_LAB_ACTIONS = (
    "FlipperGotchiActionKindWifiLabSoftAp",
    "FlipperGotchiActionKindBleLabGattClient",
    "FlipperGotchiActionKindEspNowPeer",
)

QUALIFIED_STANDARD_LAB_ACTIONS = (
    "FlipperGotchiActionKindLabTxStatus",
    "FlipperGotchiActionKindLabTxArm",
    "FlipperGotchiActionKindLabTxDisarm",
    "FlipperGotchiActionKindActiveScan",
    "FlipperGotchiActionKindDirectedActiveScan",
    "FlipperGotchiActionKindWifiLabSta",
    "FlipperGotchiActionKindBleLabAdv",
    "FlipperGotchiActionKindBleLabGattServer",
)

QUALIFIED_PUBLIC_RELEASE_SHORT_NAMES = frozenset(
    {
        # Passive core (28)
        "Auto",
        "Bench",
        "Walk",
        "StressSink",
        "SDRSpec",
        "SDRPwr",
        "SDRIQ",
        "BLEObs",
        "LTEScan",
        "NRScan",
        "R9Sched",
        "APScan",
        "Beacon",
        "Packet",
        "TrackAP",
        "TgtBeacon",
        "CSIPSum",
        "CSIPRaw",
        "CSIRSum",
        "CSIRRaw",
        "RLink",
        "RSpeed",
        "OLink",
        "ESPBoot",
        "ESPPwr",
        "Profiles",
        "Logs",
        "Help",
        # Hardware-qualified low-power standard lab comms (8)
        "LabStat",
        "LabArm",
        "LabDisarm",
        "ActScan",
        "DirScan",
        "LabSTA",
        "BLEAdv",
        "GattSrv",
    }
)


def _read(rel: str) -> str:
    return (APP / rel).read_text(encoding="utf-8")


def _strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    text = re.sub(r"//[^\n]*", "", text)
    return text


def _eval_release_pp(source: str, public_release: bool) -> str:
    """Evaluate `#if FLIPPERGOTCHI_PUBLIC_RELEASE` / `#if !FLIPPERGOTCHI_PUBLIC_RELEASE`
    conditionals while keeping unrelated preprocessor blocks intact.
    """
    out_lines: list[str] = []
    # Stack entries: (is_profile_cond, currently_active, any_branch_taken)
    stack: list[tuple[bool, bool, bool]] = []

    def all_active() -> bool:
        return all(active for _, active, _ in stack)

    for line in source.splitlines():
        stripped = line.strip()
        if re.match(r"^#\s*if\s+FLIPPERGOTCHI_PUBLIC_RELEASE\b", stripped):
            cond = public_release
            stack.append((True, cond, cond))
            continue
        if re.match(r"^#\s*if\s+!FLIPPERGOTCHI_PUBLIC_RELEASE\b", stripped):
            cond = not public_release
            stack.append((True, cond, cond))
            continue
        if re.match(r"^#\s*(?:if|ifdef|ifndef)\b", stripped):
            stack.append((False, True, True))
            if all_active():
                out_lines.append(line)
            continue
        if re.match(r"^#\s*else\b", stripped):
            if stack and stack[-1][0]:
                _, _, taken = stack.pop()
                stack.append((True, not taken, True))
                continue
            if all_active():
                out_lines.append(line)
            continue
        if re.match(r"^#\s*endif\b", stripped):
            if stack:
                is_prof, _, _ = stack.pop()
                if is_prof:
                    continue
            if all_active():
                out_lines.append(line)
            continue
        if all_active():
            out_lines.append(line)
    return "\n".join(out_lines)


def _parse_registry_descriptors(source: str, public_release: bool) -> dict[str, dict[str, str]]:
    """Extract `{kind: {field: value}}` from `flippergotchi_actions[]` for a profile."""
    pp = _strip_c_comments(_eval_release_pp(source, public_release=public_release))
    m = re.search(
        r"static\s+const\s+FlipperGotchiActionDescriptor\s+flippergotchi_actions\[\]\s*=\s*\{(.*?)\n\};",
        pp,
        flags=re.DOTALL,
    )
    if not m:
        raise AssertionError("flippergotchi_actions[] table not found")
    body = m.group(1)
    entries: dict[str, dict[str, str]] = {}
    for block in re.findall(r"\{([^{}]+)\}", body, flags=re.DOTALL):
        fields: dict[str, str] = {}
        for fm in re.finditer(r"\.(\w+)\s*=\s*([^,]+),", block):
            fields[fm.group(1).strip()] = " ".join(fm.group(2).split())
        if "kind" in fields:
            entries[fields["kind"]] = fields
    return entries


class TestFapReleaseProfileConfig(unittest.TestCase):
    def test_public_release_is_fail_closed_default(self) -> None:
        cfg = _read("services/app_config.h")
        self.assertIn("#ifndef FLIPPERGOTCHI_PUBLIC_RELEASE", cfg)
        self.assertIn("#define FLIPPERGOTCHI_PUBLIC_RELEASE (1)", cfg)
        self.assertIn("FLIPPERGOTCHI_PROFILE_DEV", cfg)
        self.assertIn("#error \"Conflicting FAP profiles:", cfg)
        self.assertIn('#define FLIPPERGOTCHI_PROFILE_NAME "public_release"', cfg)
        self.assertIn('#define FLIPPERGOTCHI_PROFILE_NAME "dev"', cfg)

    def test_release_profile_clears_intrusive_and_sdr_tx_command_macros(self) -> None:
        rel_cfg = _strip_c_comments(_eval_release_pp(_read("services/app_config.h"), True))
        self.assertNotIn("sniffpmkid", rel_cfg)
        self.assertNotIn("fgsdr tx", rel_cfg)
        self.assertNotIn("fglab arm 30000 all", rel_cfg)
        self.assertIn('UTX_ARM confirm=1 scope=std_all ms=30000', rel_cfg)

        dev_cfg = _strip_c_comments(_eval_release_pp(_read("services/app_config.h"), False))
        self.assertIn('FLIPPERGOTCHI_LAB_TX_ARM_COMMAND "fglab arm 30000 all"', dev_cfg)
        self.assertIn("sniffpmkid", dev_cfg)
        self.assertIn("fgsdr tx", dev_cfg)

    def test_application_fam_declares_single_unambiguous_public_app(self) -> None:
        fam = _read("application.fam")
        app_calls = re.findall(r"\bApp\s*\(", fam)
        self.assertEqual(len(app_calls), 1, "application.fam must declare exactly one App()")
        self.assertIn('appid="flippergotchi"', fam)
        self.assertNotIn("Marauder", fam)


class TestActionRegistryAdmission(unittest.TestCase):
    def test_release_registry_excludes_legacy_intrusive_and_sdr_tx(self) -> None:
        reg_src = _read("services/action_registry.c")
        rel_entries = _parse_registry_descriptors(reg_src, public_release=True)
        dev_entries = _parse_registry_descriptors(reg_src, public_release=False)

        for excluded in EXCLUDED_RELEASE_ACTIONS:
            self.assertNotIn(
                excluded,
                rel_entries,
                f"{excluded} MUST be excluded from public release registry",
            )
            self.assertIn(
                excluded,
                dev_entries,
                f"{excluded} should remain available in dev profile registry",
            )

        # Verify exact qualified public-alpha action set (36 actions, zero unlisted/deferred).
        rel_short_names = {
            fields["short_name"].strip('"') for fields in rel_entries.values()
        }
        self.assertEqual(rel_short_names, QUALIFIED_PUBLIC_RELEASE_SHORT_NAMES)

        # Verify no intrusive, SDR-TX, or deferred lab strings survive preprocessing in release.
        rel_pp = _strip_c_comments(_eval_release_pp(reg_src, public_release=True))
        for forbidden in (
            "Active Deauth",
            "EAPOL Capture",
            "Protocol Lab Agent",
            "SDR TX Trial",
            "SoftAP Lab",
            '"LabAP"',
            "BLE GATT Client",
            '"GattCli"',
            "ESP-NOW Peer",
            '"LabESPNow"',
            "UWIFI_AP",
            "UBLE_GATT_CLI",
            "UESPNOW",
        ):
            self.assertNotIn(forbidden, rel_pp)

    def test_release_zero_tx_auto_eligible_invariant(self) -> None:
        reg_src = _read("services/action_registry.c")
        rel_entries = _parse_registry_descriptors(reg_src, public_release=True)

        auto_actions = [k for k, f in rel_entries.items() if f.get("auto_eligible") == "true"]
        self.assertTrue(auto_actions, "release profile must retain passive auto survey actions")
        for kind in auto_actions:
            transport = rel_entries[kind].get("transport_kind")
            self.assertEqual(
                transport,
                "FlipperGotchiActionTransportPassive",
                f"Auto-eligible release action {kind} has non-passive transport {transport}",
            )

        # Explicitly verify router/active actions are NOT auto_eligible in release.
        for non_auto in (
            "FlipperGotchiActionKindRouterLinkCheck",
            "FlipperGotchiActionKindRouterCsiSummary",
            *QUALIFIED_STANDARD_LAB_ACTIONS,
        ):
            self.assertIn(non_auto, rel_entries)
            self.assertEqual(
                rel_entries[non_auto].get("auto_eligible"),
                "false",
                f"{non_auto} must NOT be auto_eligible in public release",
            )

    def test_descriptor_lookup_fails_closed_to_denied_sentinel(self) -> None:
        reg_src = _read("services/action_registry.c")
        self.assertIn("flippergotchi_denied_descriptor", reg_src)
        self.assertIn("if(!flippergotchi_action_is_admitted(kind))", reg_src)
        self.assertIn("return &flippergotchi_denied_descriptor;", reg_src)
        # Ensure we no longer fall back to &flippergotchi_actions[0] (AutoAgent).
        self.assertNotIn("return &flippergotchi_actions[0];", reg_src)

    def test_standard_lab_actions_registered_with_capability_guards(self) -> None:
        reg_src = _read("services/action_registry.c")
        rel_entries = _parse_registry_descriptors(reg_src, public_release=True)
        dev_entries = _parse_registry_descriptors(reg_src, public_release=False)

        qualified_caps = {
            "FlipperGotchiActionKindWifiLabSta": ("FlipperGotchiActionCapLabTx",),
            "FlipperGotchiActionKindBleLabAdv": (
                "FlipperGotchiActionCapBle",
                "FlipperGotchiActionCapLabTx",
            ),
            "FlipperGotchiActionKindBleLabGattServer": (
                "FlipperGotchiActionCapBle",
                "FlipperGotchiActionCapLabTx",
                "FlipperGotchiActionCapBleGatt",
            ),
        }
        for kind, caps in qualified_caps.items():
            self.assertIn(kind, rel_entries)
            self.assertEqual(rel_entries[kind].get("manual_allowed"), "true")
            self.assertEqual(rel_entries[kind].get("auto_eligible"), "false")
            cap_expr = rel_entries[kind].get("capability_flags", "")
            for cap in caps:
                self.assertIn(cap, cap_expr, f"{kind} missing required cap flag {cap}")

        deferred_caps = {
            "FlipperGotchiActionKindWifiLabSoftAp": (
                "FlipperGotchiActionCapLabTx",
                "FlipperGotchiActionCapWifiSoftAp",
            ),
            "FlipperGotchiActionKindBleLabGattClient": (
                "FlipperGotchiActionCapBle",
                "FlipperGotchiActionCapLabTx",
                "FlipperGotchiActionCapBleGatt",
            ),
            "FlipperGotchiActionKindEspNowPeer": (
                "FlipperGotchiActionCapLabTx",
                "FlipperGotchiActionCapEspNow",
            ),
        }
        for kind, caps in deferred_caps.items():
            self.assertNotIn(kind, rel_entries, f"Deferred {kind} must be excluded from public_release")
            self.assertIn(kind, dev_entries, f"Deferred {kind} must remain registered in dev")
            self.assertEqual(dev_entries[kind].get("manual_allowed"), "true")
            self.assertEqual(dev_entries[kind].get("auto_eligible"), "false")
            cap_expr = dev_entries[kind].get("capability_flags", "")
            for cap in caps:
                self.assertIn(cap, cap_expr, f"{kind} missing required cap flag {cap} in dev")


class TestAutoPolicyAndDispatchGuards(unittest.TestCase):
    def test_auto_policy_release_has_zero_tx_and_runtime_guard(self) -> None:
        pol_rel = _strip_c_comments(_eval_release_pp(_read("services/auto_policy.c"), True))
        self.assertIn("if(!flippergotchi_action_is_admitted(action)) return false;", pol_rel)
        self.assertIn("flippergotchi_action_transport_transmits_rf(descriptor->transport_kind)", pol_rel)
        self.assertIn("flippergotchi_action_transport_transmits_rf(chosen->transport_kind)", pol_rel)
        # Router/Deauth ladder branches must be compiled out in release.
        self.assertNotIn("FlipperGotchiActionKindRouterLinkCheck", pol_rel)
        self.assertNotIn("FlipperGotchiActionKindRouterCsiSummary", pol_rel)
        self.assertNotIn("FLIPPERGOTCHI_AUTO_ACTIVE_DEAUTH_INTERVAL", pol_rel)

    def test_active_trials_compiles_out_deauth_and_pmkid_in_release(self) -> None:
        trials_rel = _strip_c_comments(_eval_release_pp(_read("services/active_trials.c"), True))
        for forbidden in ("attack -t deauth", "clearlist -a", "add -a -b", "add -c", "-d -l -c"):
            self.assertNotIn(forbidden, trials_rel)
        self.assertIn('"excluded in public release"', trials_rel)

    def test_app_shell_enforces_release_admission_in_menus_cli_dispatch_and_uart(self) -> None:
        app_src = _read("flippergotchi.c")
        app_rel = _strip_c_comments(_eval_release_pp(app_src, True))
        app_dev = _strip_c_comments(_eval_release_pp(app_src, False))

        # 1. Excluded outer modes, legacy workers, and deferred lab actions absent in release.
        for forbidden_sym in (
            "FlipperGotchiOuterModeProtocolLab",
            "FlipperGotchiOuterModeActive",
            "flippergotchi_active_trial_worker",
            "flippergotchi_eapol_manual_worker",
            "flippergotchi_eapol_deauth_worker",
            "flippergotchi_protocol_lab_worker",
            "FlipperGotchiActionKindSdrTxTrial",
            "FlipperGotchiActionKindWifiLabSoftAp",
            "FlipperGotchiActionKindBleLabGattClient",
            "FlipperGotchiActionKindEspNowPeer",
        ):
            self.assertNotIn(forbidden_sym, app_rel)

        # Deferred lab actions remain wired in dev menus & worker dispatch.
        for dev_sym in DEFERRED_LAB_ACTIONS:
            self.assertIn(dev_sym, app_dev)

        # Deferred UI labels & parameter editor titles are absent in public_release.
        for forbidden_ui in (
            "WiFi/BLE/ESP-NOW",
            "BLE Peer MAC",
            "ESP-NOW Peer MAC",
            "ESP-NOW Key (RAM)",
            "Enable ESP-NOW in params",
            "SoftAP: ",
            "GATT Cli: ",
            "ESP-NOW: ",
        ):
            self.assertNotIn(forbidden_ui, app_rel)

        # 2. Qualified standard lab outer modes and actions present in release.
        for mode in (
            "FlipperGotchiOuterModeLabTx",
            "FlipperGotchiOuterModeWifiLab",
            "FlipperGotchiOuterModeBleLab",
        ):
            self.assertIn(mode, app_rel)
        for qual_action in QUALIFIED_STANDARD_LAB_ACTIONS:
            self.assertIn(qual_action, app_rel)

        # 3. Entry-point admission checks in token parser, launch config, start_run, worker, UART TX.
        self.assertIn("if(!flippergotchi_action_is_admitted(kind)) continue;", app_rel)
        self.assertIn("if(config.rejected_action)", app_rel)
        self.assertIn("config.autostart = false;", app_rel)
        self.assertIn("launch: rejected non-admitted action in %s profile", app_rel)
        self.assertIn("if(!flippergotchi_action_is_admitted(action))", app_rel)
        self.assertIn("if(!flippergotchi_action_is_admitted(selected_action))", app_rel)
        self.assertIn("if(line && !flippergotchi_lab_command_is_admitted(line))", app_rel)
        self.assertIn("policy_context.passive_only = true;", app_rel)
        self.assertIn("policy_context.active_deauth_ready = false;", app_rel)
        self.assertIn('flippergotchi_tx_line(app, "UTX_DISARM");', app_rel)

        # 4. Official Flipper API & OTG / Expansion hygiene preserved.
        self.assertIn("expansion_disable(expansion);", app_rel)
        self.assertIn("expansion_enable(expansion);", app_rel)
        self.assertIn("furi_hal_power_is_otg_enabled()", app_rel)


class TestLabRadioContractAndPrivacy(unittest.TestCase):
    def test_lab_radio_uart_contract_and_fail_closed_guards(self) -> None:
        lab_c = _read("services/lab_radio.c")
        cap_c = _read("services/capability_state.c")

        # Fail-closed rx_only & unknown backend guards.
        self.assertIn("FlipperGotchiBackendProfileRxOnly", lab_c)
        self.assertIn("FlipperGotchiBackendProfileUnknown", lab_c)
        self.assertIn('"RX-only: TX unsupported"', lab_c)
        self.assertIn('"Unsupported backend"', lab_c)
        self.assertIn('"Disarmed: run LabArm"', lab_c)
        self.assertIn('"Wrong TX arm scope"', lab_c)
        self.assertIn('"Power policy out of cap"', lab_c)
        self.assertIn("state->lab_tx = (!rx_only) && lab_tx;", cap_c)

        # UART command blocklist in release profile (legacy intrusive, SDR TX, and deferred lab ops).
        rel_lab = _strip_c_comments(_eval_release_pp(lab_c, True))
        dev_lab = _strip_c_comments(_eval_release_pp(lab_c, False))
        for blocked_cmd in (
            '"attack"',
            '"sniffpmkid"',
            '"sniffeapol"',
            '"evilportal"',
            '"rickroll"',
            '"USDR_TX"',
            '"UWIFI_AP"',
            '"UBLE_GATT_CLI"',
            '"UESPNOW"',
            '"auto=1"',
            '"scope=sdr_tx"',
            '"scope=all"',
            '"scope=wifi_ap"',
            '"scope=espnow"',
        ):
            self.assertIn(blocked_cmd, rel_lab)

        # Deferred standalone scopes removed from public_release LabArm selector, retained in dev.
        sel_rel = re.search(
            r"lab_selectable_scopes\[\]\s*=\s*\{([^}]+)\}", rel_lab, flags=re.DOTALL
        )
        sel_dev = re.search(
            r"lab_selectable_scopes\[\]\s*=\s*\{([^}]+)\}", dev_lab, flags=re.DOTALL
        )
        self.assertIsNotNone(sel_rel)
        self.assertIsNotNone(sel_dev)
        assert sel_rel is not None and sel_dev is not None
        self.assertNotIn("FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP", sel_rel.group(1))
        self.assertNotIn("FLIPPERGOTCHI_LAB_SCOPE_ESPNOW", sel_rel.group(1))
        self.assertIn("FLIPPERGOTCHI_LAB_SCOPE_STD_ALL", sel_rel.group(1))
        self.assertIn("FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP", sel_dev.group(1))
        self.assertIn("FLIPPERGOTCHI_LAB_SCOPE_ESPNOW", sel_dev.group(1))

        # Deferred command builders compiled fail-closed in public_release (no format templates).
        for deferred_fmt in ("UWIFI_AP ssid=%s", "UBLE_GATT_CLI addr=%s", "UESPNOW ch=%u"):
            self.assertNotIn(deferred_fmt, rel_lab)
            self.assertIn(deferred_fmt, dev_lab)

        # Secret redaction covers all RC1-1 secret keys.
        for key in ('"pass="', '"key="', '"pmk="', '"lmk="', '"passkey="', '"-p="'):
            self.assertIn(key, lab_c)

        # Full RC1-1 S3 UART response markers parsed.
        for rec in (
            '"FGCAP"',
            '"UINFO"',
            '"UTX_STATUS"',
            '"UTX_POWER"',
            '"USTATUS"',
            '"UTX_ARM"',
            '"UTX_DISARM"',
            '"USTOP"',
            '"UBLE_GATT_PASSKEY"',
            '"UWIFI_ACTIVE"',
            '"UWIFI_JOIN"',
            '"UWIFI_AP"',
            '"UBLE_ADV"',
            '"UBLE_GATT_SRV"',
            '"UBLE_GATT_CLI"',
            '"UESPNOW"',
            '"UERR"',
        ):
            self.assertIn(rec, lab_c)

    def test_lab_config_never_persists_secrets_and_logs_are_sanitized(self) -> None:
        cfg_c = _read("services/lab_config.c")
        for forbidden_sd_key in ("pass=", "password=", "key=", "passkey=", "pmk=", "lmk="):
            self.assertNotIn(forbidden_sd_key, cfg_c)

        app_c = _read("flippergotchi.c")
        start = app_c.index("static void flippergotchi_write_lab_result_locked")
        end = app_c.index("static bool flippergotchi_lab_probe_backend", start)
        logger_fn = app_c[start:end]
        logger_code = re.sub(r"/\*.*?\*/", "", logger_fn, flags=re.DOTALL)
        logger_code = re.sub(r"//.*", "", logger_code)
        self.assertIn('"type\\":\\"lab_result\\"', logger_code)
        for forbidden_log_field in ("passkey", "password", "espnow_key", "peer_mac", "ssid"):
            self.assertNotIn(forbidden_log_field, logger_code)
        # Ensure RAM secrets are scrubbed on app exit.
        self.assertIn("memset(app->lab_ble_passkey, 0, sizeof(app->lab_ble_passkey));", app_c)
        self.assertIn("memset(app->lab_espnow_key, 0, sizeof(app->lab_espnow_key));", app_c)


class TestHostCBehavioralAdmission(unittest.TestCase):
    """Compile and execute the real C admission/policy/lab_radio code when a host
    C compiler (gcc/cc) is available (e.g., on Ubuntu CI).
    """

    def _find_cc(self) -> str | None:
        for candidate in ("gcc", "clang", "cc"):
            path = shutil.which(candidate)
            if path:
                return path
        return None

    def _run_c_profile_test(self, cc: str, public_release: int) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            # Minimal furi.h stub so pure C services compile natively on host.
            (tmp_dir / "furi.h").write_text(
                textwrap.dedent(
                    """
                    #pragma once
                    #include <stdbool.h>
                    #include <stddef.h>
                    #include <stdint.h>
                    #include <string.h>
                    #ifndef COUNT_OF
                    #define COUNT_OF(x) (sizeof(x) / sizeof((x)[0]))
                    #endif
                    #ifndef UNUSED
                    #define UNUSED(x) ((void)(x))
                    #endif
                    static inline size_t fg_stub_strlcpy(char* dst, const char* src, size_t size) {
                        size_t len = src ? strlen(src) : 0;
                        if(size > 0) {
                            size_t cp = len < size - 1 ? len : size - 1;
                            if(cp > 0) memcpy(dst, src, cp);
                            dst[cp] = '\\0';
                        }
                        return len;
                    }
                    #define strlcpy fg_stub_strlcpy
                    """
                ),
                encoding="utf-8",
            )
            storage_dir = tmp_dir / "storage"
            storage_dir.mkdir()
            (storage_dir / "storage.h").write_text(
                "#pragma once\ntypedef struct Storage Storage;\n#define EXT_PATH(x) x\n",
                encoding="utf-8",
            )

            driver = tmp_dir / "test_driver.c"
            driver.write_text(
                textwrap.dedent(
                    f"""
                    #include <assert.h>
                    #include <stdio.h>
                    #include <string.h>
                    #include "action_registry.h"
                    #include "auto_policy.h"
                    #include "capability_state.h"
                    #include "lab_radio.h"

                    int main(void) {{
                        const int is_rel = {public_release};

                        /* 1. Registry admission & fail-closed sentinel. */
                        assert(flippergotchi_action_is_admitted(FlipperGotchiActionKindAutoAgent));
                        assert(flippergotchi_action_is_admitted(FlipperGotchiActionKindLabTxStatus));
                        assert(flippergotchi_action_is_admitted(FlipperGotchiActionKindBleLabGattServer));
                        assert(!flippergotchi_action_is_admitted(FlipperGotchiActionKindCount));
                        assert(!flippergotchi_action_descriptor(FlipperGotchiActionKindCount)->runnable);

                        FlipperGotchiActionKind excluded[] = {{
                            FlipperGotchiActionKindActiveDeauthTrial,
                            FlipperGotchiActionKindEapolCaptureDeauthLab,
                            FlipperGotchiActionKindEapolCaptureManual,
                            FlipperGotchiActionKindProtocolLabAgent,
                            FlipperGotchiActionKindSdrTxTrial,
                            FlipperGotchiActionKindWifiLabSoftAp,
                            FlipperGotchiActionKindBleLabGattClient,
                            FlipperGotchiActionKindEspNowPeer,
                        }};
                        for(size_t i = 0; i < COUNT_OF(excluded); i++) {{
                            assert(flippergotchi_action_is_excluded_in_release(excluded[i]));
                            if(is_rel) {{
                                assert(!flippergotchi_action_is_admitted(excluded[i]));
                                const FlipperGotchiActionDescriptor* d =
                                    flippergotchi_action_descriptor(excluded[i]);
                                assert(!d->runnable);
                                assert(!d->manual_allowed);
                                assert(!d->auto_eligible);
                                assert(d->command[0] == '\\0');
                            }} else {{
                                assert(flippergotchi_action_is_admitted(excluded[i]));
                            }}
                        }}

                        /* 2. Zero-TX auto_eligible invariant in public release. */
                        if(is_rel) {{
                            for(int k = 0; k < FlipperGotchiActionKindCount; k++) {{
                                if(!flippergotchi_action_is_admitted((FlipperGotchiActionKind)k)) continue;
                                const FlipperGotchiActionDescriptor* d =
                                    flippergotchi_action_descriptor((FlipperGotchiActionKind)k);
                                if(d->auto_eligible) {{
                                    assert(d->transport_kind == FlipperGotchiActionTransportPassive);
                                    assert(!flippergotchi_action_transport_transmits_rf(d->transport_kind));
                                }}
                            }}
                        }}

                        /* 3. auto_policy never emits TX in release even when all flags are true. */
                        FlipperGotchiAutoPolicyState ps;
                        FlipperGotchiAutoPolicyContext ctx;
                        flippergotchi_auto_policy_reset(&ps);
                        memset(&ctx, 0, sizeof(ctx));
                        ctx.capabilities.seen = true;
                        ctx.capabilities.csi = true;
                        ctx.capabilities.wifi_session = true;
                        ctx.capabilities.link_rssi = true;
                        ctx.has_channel_candidates = true;
                        ctx.has_selected_profile = true;
                        ctx.router_session_ready = true;
                        ctx.active_deauth_ready = true;
                        ctx.passive_only = false;
                        for(int c = 0; c < 40; c++) {{
                            FlipperGotchiAutoDecision dec =
                                flippergotchi_auto_policy_select(&ps, &ctx, false);
                            assert(dec.valid);
                            if(is_rel) {{
                                assert(flippergotchi_action_is_admitted(dec.action));
                                const FlipperGotchiActionDescriptor* d =
                                    flippergotchi_action_descriptor(dec.action);
                                assert(d->transport_kind == FlipperGotchiActionTransportPassive);
                                assert(!flippergotchi_action_transport_transmits_rf(d->transport_kind));
                            }}
                        }}

                        /* 4. UART command admission, builders, scopes & secret redaction. */
                        char cmd_buf[192];
                        if(is_rel) {{
                            assert(flippergotchi_lab_selectable_scope_count() == 5U);
                            for(size_t i = 0; i < flippergotchi_lab_selectable_scope_count(); i++) {{
                                uint32_t m = flippergotchi_lab_selectable_scope_mask(i);
                                assert(m != FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP);
                                assert(m != FLIPPERGOTCHI_LAB_SCOPE_ESPNOW);
                            }}
                            assert(!flippergotchi_lab_command_is_admitted("attack -t deauth"));
                            assert(!flippergotchi_lab_command_is_admitted("sniffpmkid -serial"));
                            assert(!flippergotchi_lab_command_is_admitted("fgsdr tx 2437 cw 0 20"));
                            assert(!flippergotchi_lab_command_is_admitted("USDR_TX freq=2437"));
                            assert(!flippergotchi_lab_command_is_admitted("UWIFI_AP ssid=Lab pass=12345678 ch=11 ms=2000"));
                            assert(!flippergotchi_lab_command_is_admitted("UBLE_GATT_CLI addr=02:00:00:00:00:01 ms=5000"));
                            assert(!flippergotchi_lab_command_is_admitted("UESPNOW ch=11 count=3 peer=02:00:00:00:00:01 key=12345678 ms=4000"));
                            assert(!flippergotchi_lab_command_is_admitted("UTX_ARM confirm=1 scope=sdr_tx ms=5000"));
                            assert(!flippergotchi_lab_command_is_admitted("UTX_ARM confirm=1 scope=all ms=5000"));
                            assert(!flippergotchi_lab_command_is_admitted("UTX_ARM confirm=1 scope=wifi_ap ms=5000"));
                            assert(!flippergotchi_lab_command_is_admitted("UTX_ARM confirm=1 scope=espnow ms=5000"));
                            assert(!flippergotchi_lab_command_is_admitted("UTX_ARM confirm=1 auto=1"));
                            assert(!flippergotchi_lab_command_is_admitted("UTX_ARM scope=ble_gatt ms=5000"));
                            assert(flippergotchi_lab_command_is_admitted("UTX_ARM confirm=1 scope=std_all ms=30000"));
                            assert(flippergotchi_lab_command_is_admitted("UTX_ARM confirm=1 scope=ble_gatt ms=5000"));
                            assert(flippergotchi_lab_command_is_admitted("UWIFI_JOIN ssid=Lab pass=12345678 ms=5000"));
                            assert(flippergotchi_lab_command_is_admitted("UBLE_ADV ms=3000"));
                            assert(flippergotchi_lab_command_is_admitted("UBLE_GATT_SRV ms=5000 auth=mitm"));
                            assert(!flippergotchi_lab_build_arm_cmd(cmd_buf, sizeof(cmd_buf), FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP, 5000));
                            assert(!flippergotchi_lab_build_arm_cmd(cmd_buf, sizeof(cmd_buf), FLIPPERGOTCHI_LAB_SCOPE_ESPNOW, 5000));
                            assert(flippergotchi_lab_build_arm_cmd(cmd_buf, sizeof(cmd_buf), FLIPPERGOTCHI_LAB_SCOPE_STD_ALL, 30000));
                            assert(!flippergotchi_lab_build_wifi_ap_cmd(cmd_buf, sizeof(cmd_buf), "LabAP", "12345678", 11, 5000, 3333));
                            assert(!flippergotchi_lab_build_ble_gatt_cli_cmd(cmd_buf, sizeof(cmd_buf), "02:00:00:00:00:01", 0, 5000, "ping", true, "123456"));
                            assert(!flippergotchi_lab_build_espnow_cmd(cmd_buf, sizeof(cmd_buf), 11, 3, false, "02:00:00:00:00:01", "12345678", 4000, "msg"));
                        }} else {{
                            assert(flippergotchi_lab_selectable_scope_count() == 7U);
                            assert(flippergotchi_lab_build_wifi_ap_cmd(cmd_buf, sizeof(cmd_buf), "LabAP", "12345678", 11, 5000, 3333));
                            assert(flippergotchi_lab_build_ble_gatt_cli_cmd(cmd_buf, sizeof(cmd_buf), "02:00:00:00:00:01", 0, 5000, "ping", true, "123456"));
                            assert(flippergotchi_lab_build_espnow_cmd(cmd_buf, sizeof(cmd_buf), 11, 3, false, "02:00:00:00:00:01", "12345678", 4000, "msg"));
                        }}

                        char redacted[256];
                        flippergotchi_lab_redact_command(
                            "UWIFI_AP ssid=LabAP pass=MySecret123 ch=11", redacted, sizeof(redacted));
                        assert(strstr(redacted, "MySecret123") == NULL);
                        assert(strstr(redacted, "pass=<redacted>") != NULL);
                        flippergotchi_lab_redact_command(
                            "UESPNOW ch=11 peer=02:00:00:00:00:01 key=SuperKey999 ms=4000",
                            redacted,
                            sizeof(redacted));
                        assert(strstr(redacted, "SuperKey999") == NULL);
                        assert(strstr(redacted, "key=<redacted>") != NULL);
                        flippergotchi_lab_redact_command(
                            "UBLE_GATT_CLI addr=02:00:00:00:00:01 passkey=123456",
                            redacted,
                            sizeof(redacted));
                        assert(strstr(redacted, "123456") == NULL);
                        assert(strstr(redacted, "passkey=<redacted>") != NULL);

                        /* 5. Backend capability fail-closed checks (rx_only, unknown, disarmed, armed). */
                        FlipperGotchiCapabilityState caps;
                        FlipperGotchiLabState lab;
                        char reason[64];

                        /* 5a. No backend -> deny. */
                        flippergotchi_capability_state_reset(&caps);
                        flippergotchi_lab_state_reset(&lab);
                        assert(!flippergotchi_lab_check_backend_admission(
                            FlipperGotchiActionKindBleLabGattServer, &caps, &lab, 0, reason, sizeof(reason)));

                        /* 5b. rx_only -> deny arm and TX. */
                        assert(flippergotchi_lab_parse_line(
                            "FGCAP API:2 CHIP:ESP32S3 PROFILE:rx_only SDR:1 BLE:1 LTE_RX:0 LAB_TX:0 TX_ARMED:0 GATT:0 WIFI_AP:0 ESPNOW:0 SDR_TX:0 FLAGS:CSI,SDR,BLE",
                            &lab, &caps));
                        assert(lab.rx_only && caps.rx_only && !caps.lab_tx && caps.ble);
                        assert(!flippergotchi_lab_check_backend_admission(
                            FlipperGotchiActionKindLabTxArm, &caps, &lab, FLIPPERGOTCHI_LAB_SCOPE_STD_ALL, reason, sizeof(reason)));
                        assert(!flippergotchi_lab_check_backend_admission(
                            FlipperGotchiActionKindBleLabGattServer, &caps, &lab, 0, reason, sizeof(reason)));

                        /* 5c. public_unified disarmed -> allow LabTxArm(std_all), deny GATT TX until armed. */
                        flippergotchi_capability_state_reset(&caps);
                        flippergotchi_lab_state_reset(&lab);
                        assert(flippergotchi_lab_parse_line(
                            "FGCAP API:2 CHIP:ESP32S3 PROFILE:public_unified SDR:1 BLE:1 LTE_RX:0 LAB_TX:1 TX_ARMED:0 GATT:1 WIFI_AP:1 ESPNOW:1 SDR_TX:0 FLAGS:CSI,SDR,BLE,WIFI_TX,BLE_ADV,BLE_GATT,WIFI_AP,ESPNOW",
                            &lab, &caps));
                        assert(flippergotchi_lab_parse_line(
                            "UTX_STATUS build_enabled=1 sdr_tx_enabled=0 gatt_enabled=1 armed=0 auto_arm=0 scope=none scope_mask=0x00 remaining_ms=0 rf_owner=IDLE reason=boot",
                            &lab, &caps));
                        assert(flippergotchi_lab_parse_line(
                            "UTX_POWER wifi_req_qdbm=8 wifi_actual_qdbm=8 wifi_applied=1 wifi_min_qdbm=8 wifi_cap_qdbm=34 ble_req_dbm=-9 ble_actual_dbm=-9 ble_applied=1 ble_min_dbm=-12 ble_cap_dbm=0 sdr_calibrated=0",
                            &lab, &caps));
                        assert(flippergotchi_lab_check_backend_admission(
                            FlipperGotchiActionKindLabTxArm, &caps, &lab, FLIPPERGOTCHI_LAB_SCOPE_STD_ALL, reason, sizeof(reason)));
                        if(is_rel) {{
                            assert(!flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindLabTxArm, &caps, &lab, FLIPPERGOTCHI_LAB_SCOPE_SDR_TX, reason, sizeof(reason)));
                            assert(!flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindLabTxArm, &caps, &lab, FLIPPERGOTCHI_LAB_SCOPE_WIFI_AP, reason, sizeof(reason)));
                            assert(!flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindLabTxArm, &caps, &lab, FLIPPERGOTCHI_LAB_SCOPE_ESPNOW, reason, sizeof(reason)));
                        }}
                        assert(!flippergotchi_lab_check_backend_admission(
                            FlipperGotchiActionKindBleLabGattServer, &caps, &lab, 0, reason, sizeof(reason)));

                        /* 5d. Armed with wrong scope (wifi_ap) -> deny GATT; SoftAP denied in release, allowed in dev. */
                        assert(flippergotchi_lab_parse_line(
                            "UTX_STATUS build_enabled=1 sdr_tx_enabled=0 gatt_enabled=1 armed=1 auto_arm=0 scope=wifi_ap scope_mask=0x20 remaining_ms=15000 rf_owner=IDLE reason=armed",
                            &lab, &caps));
                        if(is_rel) {{
                            assert(!flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindWifiLabSoftAp, &caps, &lab, 0, reason, sizeof(reason)));
                        }} else {{
                            assert(flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindWifiLabSoftAp, &caps, &lab, 0, reason, sizeof(reason)));
                        }}
                        assert(!flippergotchi_lab_check_backend_admission(
                            FlipperGotchiActionKindBleLabGattServer, &caps, &lab, 0, reason, sizeof(reason)));

                        /* 5d2. Armed with std_all -> qualified STA/GattSrv admitted; deferred SoftAP/GattCli/ESPNow denied in release. */
                        assert(flippergotchi_lab_parse_line(
                            "UTX_STATUS build_enabled=1 sdr_tx_enabled=0 gatt_enabled=1 armed=1 auto_arm=0 scope=std_all scope_mask=0x77 remaining_ms=15000 rf_owner=IDLE reason=armed",
                            &lab, &caps));
                        assert(flippergotchi_lab_check_backend_admission(
                            FlipperGotchiActionKindWifiLabSta, &caps, &lab, 0, reason, sizeof(reason)));
                        assert(flippergotchi_lab_check_backend_admission(
                            FlipperGotchiActionKindBleLabGattServer, &caps, &lab, 0, reason, sizeof(reason)));
                        if(is_rel) {{
                            assert(!flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindWifiLabSoftAp, &caps, &lab, 0, reason, sizeof(reason)));
                            assert(!flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindBleLabGattClient, &caps, &lab, 0, reason, sizeof(reason)));
                            assert(!flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindEspNowPeer, &caps, &lab, 0, reason, sizeof(reason)));
                        }} else {{
                            assert(flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindWifiLabSoftAp, &caps, &lab, 0, reason, sizeof(reason)));
                            assert(flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindBleLabGattClient, &caps, &lab, 0, reason, sizeof(reason)));
                            assert(flippergotchi_lab_check_backend_admission(
                                FlipperGotchiActionKindEspNowPeer, &caps, &lab, 0, reason, sizeof(reason)));
                        }}

                        /* 5e. Parse RC1-1 GATT PASSKEY & summary telemetry. */
                        assert(flippergotchi_lab_parse_line("UBLE_GATT_PASSKEY pin=482913", &lab, &caps));
                        assert(lab.gatt_passkey_seen && strcmp(lab.gatt_passkey, "482913") == 0);
                        assert(flippergotchi_lab_parse_line(
                            "UBLE_GATT_SRV ok=1 connected=1 authenticated=1 auth_mode=mitm unauth_rejects=2 lease_id=7 ms=5000 writes=3 reads=2 notifies=3 rx_pkts=3 tx_pkts=3 rx_bytes=48 tx_bytes=48 crc_err=0 integrity_ok=1 ble_pwr_dbm=-9 elapsed_us=5001234 guard_ok=1 step=ok stop_reason=completed rf_owner=IDLE tx_armed=1 err=0",
                            &lab, &caps));
                        assert(lab.last_op.valid && lab.last_op.ok && lab.last_op.connected);
                        assert(lab.last_op.authenticated && lab.last_op.unauth_rejects == 2);
                        assert(lab.last_op.writes == 3 && lab.last_op.notifies == 3 && lab.last_op.integrity_ok);
                        assert(lab.last_op.ble_pwr_dbm == -9 && strcmp(lab.last_op.stop_reason, "completed") == 0);

                        printf("C_ADMISSION_OK profile=%s\\n", flippergotchi_build_profile_name());
                        return 0;
                    }}
                    """
                ),
                encoding="utf-8",
            )

            exe = tmp_dir / f"test_rel_{public_release}"
            cmd = [
                cc,
                "-std=c11",
                "-Wall",
                "-Wextra",
                f"-DFLIPPERGOTCHI_PUBLIC_RELEASE={public_release}",
                f"-I{tmp_dir}",
                f"-I{SERVICES}",
                str(driver),
                str(SERVICES / "action_registry.c"),
                str(SERVICES / "action_outcome.c"),
                str(SERVICES / "agent_belief.c"),
                str(SERVICES / "auto_policy.c"),
                str(SERVICES / "capability_state.c"),
                str(SERVICES / "lab_radio.c"),
                str(SERVICES / "telemetry_parser.c"),
                "-o",
                str(exe),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, f"compile failed:\n{res.stdout}\n{res.stderr}")
            run = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0, f"C test failed:\n{run.stdout}\n{run.stderr}")
            expected = "public_release" if public_release else "dev"
            self.assertIn(f"C_ADMISSION_OK profile={expected}", run.stdout)

    def test_host_c_runtime_both_profiles_if_compiler_available(self) -> None:
        cc = self._find_cc()
        if cc is None:
            self.skipTest("No host C compiler installed (tested statically + via ARM ufbt)")
        self._run_c_profile_test(cc, public_release=1)
        self._run_c_profile_test(cc, public_release=0)


if __name__ == "__main__":
    unittest.main()
