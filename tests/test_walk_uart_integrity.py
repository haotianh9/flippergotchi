# SPDX-License-Identifier: LicenseRef-MITNC-1.0
"""Host regression tests for Walk Survey UART integrity fix & Stage 1 Flipper UI polish.

Covers:
1. Flipper UART link (`services/uart_link.{h,c}`): 4096 B RX stream buffer,
   full FIFO drain loop per IRQ, and single worker wakeup per IRQ.
2. Sector write-coalescing buffer (`services/storage_log.{h,c}`): 512 B buffer
   flushed on full, explicit `flippergotchi_storage_log_flush()`, and `close()`.
3. App shell (`flippergotchi.c`): non-blocking host-stream mirror on `FgUartRx`
   telemetry (blocking 30 ms wait kept for low-rate control/module/walk/window
   records), `storage_common_fs_info()` outside `fg_lock(app)`, `<= 10 Hz` RX
   GUI redraw throttling, locked `flippergotchi_write_radio_state_locked` in
   `flippergotchi_stop_run`, active Walk HUD (`MK:<n> DRP:<n> [Up:MK]`), help
   text (`Walk: Up=MARK`), outer-menu `<idx>/<total>` header, `LogsSession`
   last session + SD free MB, bounded `LabArm -> BLEAdv/WifiLabSta` lease
   preservation + live remaining seconds, and preserved `public_release`
   admission boundary.
4. Host C behavioral execution of `services/storage_log.c` and
   `services/uart_link.c` when a native C compiler (`gcc`/`clang`/`cc`) is
   available (runs automatically on Linux CI).
5. `analysis/audit_uart_diagnostics.py` and `analysis/verify_uart_stress.py`
   4096 B RX buffer support + backward compatibility with legacy 2048 B logs.
6. `docs/publication_privacy.md` §5 release metadata alignment (`v1.0.0-alpha.1`
   at `f4cd524`, no stale `68c1bd6` staged-draft comment).
"""

from __future__ import annotations

import importlib.util
import json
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


def _read_app(rel: str) -> str:
    return (APP / rel).read_text(encoding="utf-8")


def _load_analysis(name: str):
    path = ROOT / "analysis" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"fg_test_{name}", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _strip_c_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    text = re.sub(r"//[^\n]*", "", text)
    return text


def _extract_c_function(source: str, signature_prefix: str) -> str:
    pos = 0
    while True:
        start = source.index(signature_prefix, pos)
        # Skip forward declarations where ';' appears before the function body '{'.
        close_paren = source.index(")", start)
        tail = source[close_paren + 1 :].lstrip()
        if tail.startswith(";"):
            pos = close_paren + 1
            continue
        brace = source.index("{", close_paren)
        depth = 0
        for idx in range(brace, len(source)):
            ch = source[idx]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return source[start : idx + 1]
        raise AssertionError(f"Unbalanced braces for {signature_prefix}")


class TestUartLinkAndStorageLogContracts(unittest.TestCase):
    def test_uart_link_4096_stream_and_irq_fifo_drain(self) -> None:
        hdr = _strip_c_comments(_read_app("services/uart_link.h"))
        src = _strip_c_comments(_read_app("services/uart_link.c"))

        self.assertRegex(hdr, r"#define\s+FLIPPERGOTCHI_UART_STREAM_SIZE\s+\(4096U?\)")
        self.assertNotIn("FLIPPERGOTCHI_UART_STREAM_SIZE (2048)", src)

        irq_fn = _extract_c_function(src, "static void flippergotchi_uart_link_on_irq(")
        self.assertIn("while(furi_hal_serial_async_rx_available(handle))", irq_fn)
        # Worker signal must happen ONCE after draining the FIFO, not inside the while loop.
        loop_start = irq_fn.index("while(furi_hal_serial_async_rx_available(handle))")
        loop_body = _extract_c_function(irq_fn[loop_start:], "while(")
        self.assertNotIn("furi_thread_flags_set", loop_body)
        after_loop = irq_fn[loop_start + len(loop_body) :]
        self.assertIn("furi_thread_flags_set", after_loop)
        self.assertIn("FlipperGotchiUartWorkerEventRx", after_loop)

    def test_storage_log_512b_sector_coalescing_buffer(self) -> None:
        hdr = _strip_c_comments(_read_app("services/storage_log.h"))
        src = _strip_c_comments(_read_app("services/storage_log.c"))

        self.assertRegex(hdr, r"#define\s+FLIPPERGOTCHI_STORAGE_LOG_BUFFER_SIZE\s+\(512U?\)")
        self.assertIn("bool flippergotchi_storage_log_flush(FlipperGotchiStorageLog* log);", hdr)

        flush_fn = _extract_c_function(src, "bool flippergotchi_storage_log_flush(")
        self.assertIn("storage_file_write(log->file, log->write_buf", flush_fn)

        write_fn = _extract_c_function(src, "size_t flippergotchi_storage_log_write(")
        self.assertIn("FLIPPERGOTCHI_STORAGE_LOG_BUFFER_SIZE", write_fn)
        self.assertIn("flippergotchi_storage_log_flush(log)", write_fn)

        close_fn = _extract_c_function(src, "void flippergotchi_storage_log_close(")
        flush_idx = close_fn.index("flippergotchi_storage_log_flush(log);")
        sync_idx = close_fn.index("storage_file_sync(log->file);")
        self.assertLess(flush_idx, sync_idx, "close() must flush sector buffer before sync()")


class TestAppShellUartAndUiPolish(unittest.TestCase):
    def setUp(self) -> None:
        self.app_raw = _read_app("flippergotchi.c")
        self.app = _strip_c_comments(self.app_raw)

    def test_nonblocking_host_stream_for_telemetry_only(self) -> None:
        send_fn = _extract_c_function(self.app, "static void flippergotchi_host_stream_send_locked(")
        self.assertIn("flippergotchi_host_stream_send_line_wait(", send_fn)
        self.assertIn("flippergotchi_host_stream_send_line(", send_fn)

        telem_fn = _extract_c_function(
            self.app, "static FG_NOINLINE void flippergotchi_write_telemetry_locked("
        )
        self.assertIn("flippergotchi_write_json_and_stream_nowait(", telem_fn)
        self.assertNotIn("flippergotchi_write_json_and_stream(", telem_fn)

        # Low-rate control/window/walk/module writers retain blocking wait mirror.
        for fn_prefix in (
            "static void flippergotchi_write_radio_state_locked(",
            "static void flippergotchi_window_finish_locked(",
            "static void flippergotchi_write_module_metadata_locked(",
            "static FG_NOINLINE void flippergotchi_write_walk_event_locked(",
            "static FG_NOINLINE void flippergotchi_write_walk_window_locked(",
        ):
            fn = _extract_c_function(self.app, fn_prefix)
            self.assertIn("flippergotchi_write_json_and_stream(", fn)

    def test_fs_info_never_called_under_fg_lock(self) -> None:
        # storage_common_fs_info should only appear inside flippergotchi_query_sd_info.
        query_fn = _extract_c_function(self.app, "static bool flippergotchi_query_sd_info(")
        self.assertIn("storage_common_fs_info(", query_fn)
        outside = self.app.replace(query_fn, "")
        self.assertNotIn("storage_common_fs_info(", outside)

        # Walk event writer receives sd_total/sd_free from unlocked caller.
        walk_ev_fn = _extract_c_function(
            self.app, "static FG_NOINLINE void flippergotchi_write_walk_event_locked("
        )
        self.assertNotIn("flippergotchi_query_sd_info(", walk_ev_fn)
        self.assertNotIn("storage_common_fs_info(", walk_ev_fn)
        self.assertIn("flippergotchi_flush_all_logs_locked(app);", walk_ev_fn)

        # Record walk mark queries SD info BEFORE acquiring fg_lock.
        mark_fn = _extract_c_function(self.app, "static void flippergotchi_record_walk_mark(")
        self.assertLess(mark_fn.index("flippergotchi_query_sd_info("), mark_fn.index("fg_lock(app);"))

    def test_uart_rx_view_redraw_throttled_to_at_most_10hz(self) -> None:
        self.assertRegex(self.app, r"#define\s+FLIPPERGOTCHI_RX_VIEW_UPDATE_MIN_MS\s+\(100U?\)")
        rx_fn = _extract_c_function(self.app, "static void flippergotchi_uart_rx_callback(")
        self.assertIn("FLIPPERGOTCHI_RX_VIEW_UPDATE_MIN_MS", rx_fn)
        self.assertIn("if(!should_redraw)", rx_fn)
        self.assertLess(rx_fn.index("if(!should_redraw)"), rx_fn.index("with_view_model("))
        self.assertIn("model->uart_dropped = uart_stats.rx_dropped;", rx_fn)
        self.assertIn("model->walk_marks = walk_marks;", rx_fn)

    def test_stop_run_wraps_radio_state_write_with_fg_lock(self) -> None:
        stop_fn = _extract_c_function(self.app, "static void flippergotchi_stop_run(")
        stop_cmd_idx = stop_fn.index('"stop-command"')
        before = stop_fn[:stop_cmd_idx]
        after = stop_fn[stop_cmd_idx:]
        # Most recent lock call before "stop-command" must be fg_lock (after the earlier fg_unlock).
        self.assertGreater(before.rfind("fg_lock(app);"), before.rfind("fg_unlock(app);"))
        # And fg_unlock must follow before furi_thread_join.
        self.assertLess(after.index("fg_unlock(app);"), after.index("furi_thread_join("))

    def test_stress_sink_optional_fgstress_trigger_and_walk_4096_cap(self) -> None:
        parse_fn = _extract_c_function(
            self.app, "static FlipperGotchiLaunchConfig flippergotchi_parse_launch_config("
        )
        self.assertIn('"stress_rate"', parse_fn)
        self.assertIn('"stress_len"', parse_fn)

        worker_fn = _extract_c_function(
            self.app, "static int32_t flippergotchi_uart_stress_sink_worker("
        )
        self.assertIn("flippergotchi_action_effective_duration_ms(", worker_fn)
        self.assertIn('"fgstress rate=%lu len=%lu ms=%lu"', worker_fn)
        self.assertIn("flippergotchi_tx_line(app, stress_cmd);", worker_fn)

        walk_mod = _load_analysis("analyze_walk_survey")
        rel_new = walk_mod.reliability(
            [{"walk_event": "health", "uart_dropped": 0, "rx_queue_peak": 256}], []
        )
        self.assertEqual(rel_new["queue_cap_bytes"], 4096)
        self.assertFalse(rel_new["queue_cap_hit"])
        rel_legacy = walk_mod.reliability(
            [{"walk_event": "health", "uart_dropped": 120, "rx_queue_peak": 2048}], []
        )
        self.assertEqual(rel_legacy["queue_cap_bytes"], 2048)
        self.assertTrue(rel_legacy["queue_cap_hit"])

    def test_stage1_ui_polish_walk_hud_help_outer_header_logs_and_lab_lease(self) -> None:
        # 1. Active Walk HUD: MK:<n> DRP:<n> [Up:MK]
        draw_fn = _extract_c_function(self.app, "static void flippergotchi_draw_callback(")
        self.assertIn('"MK:%lu DRP:%lu [Up:MK]"', draw_fn)
        self.assertIn("model->walk_active", draw_fn)
        self.assertIn("model->walk_marks", draw_fn)
        self.assertIn("model->uart_dropped", draw_fn)

        # 2. Help text includes Walk: Up=MARK while preserving SDR snapshot note.
        self.assertIn('"Walk: Up=MARK\\n"', self.app_raw)
        self.assertIn('"IQ Snapshot: 2048 samples, CRC-checked\\n"', self.app_raw)

        # 3. Outer menu header shows <idx>/<total>.
        outer_fn = _extract_c_function(self.app, "static void flippergotchi_draw_outer_menu(")
        self.assertIn('"%u/%u"', outer_fn)
        self.assertIn("FlipperGotchiOuterModeCount", outer_fn)

        # 4. LogsSession shows last session index + SD free MB.
        start_sel_fn = _extract_c_function(
            self.app, "static void flippergotchi_start_selected_action("
        )
        self.assertIn("flippergotchi_storage_log_next_session_index(app->raw_log)", start_sel_fn)
        self.assertIn("flippergotchi_query_sd_info(", start_sel_fn)
        self.assertIn('"Last:#%lu SD:%luMB"', start_sel_fn)

        # 5. LabArm -> BLEAdv/WifiLabSta preserves bounded lease and surfaces remaining seconds.
        stop_fn = _extract_c_function(self.app, "static void flippergotchi_stop_run(")
        self.assertIn("FlipperGotchiActionKindLabTxArm", stop_fn)
        self.assertIn("FlipperGotchiActionKindLabTxStatus", stop_fn)
        self.assertIn("app->keep_otg_on_exit || app->skip_stopscan_on_exit", stop_fn)
        self.assertIn("flippergotchi_lab_remaining_sec_locked(app)", stop_fn)
        self.assertIn('"Armed %lus (%s)"', stop_fn)

        lab_fmt_fn = _extract_c_function(
            self.app, "static void flippergotchi_format_lab_lines_locked("
        )
        self.assertIn("flippergotchi_lab_remaining_sec_locked(app)", lab_fmt_fn)
        self.assertIn('"%s ARM %lus"', lab_fmt_fn)
        self.assertIn('"BLE:%ddBm %s %lus"', lab_fmt_fn)

        std_lab_fn = _extract_c_function(
            self.app, "FG_NOINLINE static int32_t flippergotchi_standard_lab_worker("
        )
        self.assertIn("flippergotchi_update_lab_view(app, NULL);", std_lab_fn)

    def test_publication_privacy_doc_matches_published_alpha1(self) -> None:
        doc = (ROOT / "docs" / "publication_privacy.md").read_text(encoding="utf-8")
        self.assertNotIn("staged draft pre-release (`ID 500097090`, targeting pre-rewrite `68c1bd6`)", doc)
        self.assertNotIn("Delete pre-rewrite staging draft", doc)
        self.assertIn("v1.0.0-alpha.1", doc)
        self.assertIn("f4cd524", doc)
        self.assertIn("500097090", doc)


class TestUartDiagnosticsAndStress4096Compatibility(unittest.TestCase):
    def _make_diag_bundle(
        self,
        root: Path,
        name: str,
        *,
        action: str,
        health: dict[str, int],
        run_info_extra: dict[str, object] | None = None,
        walk_event: bool = False,
    ) -> Path:
        bundle = root / name
        modules = bundle / "flippergotchi" / "modules"
        modules.mkdir(parents=True, exist_ok=True)
        info: dict[str, object] = {
            "action": action,
            "wait_seconds": 5,
            "channel": 6,
            "control_port": "COM5",
        }
        if run_info_extra:
            info.update(run_info_extra)
        (bundle / "run_info.json").write_text(json.dumps(info), encoding="utf-8")
        if walk_event:
            row = {"type": "action", "phase": "walk", "walk_event": "health", **health}
        else:
            row = {"type": "outcome", "health": health}
        (modules / "module_1.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
        return bundle

    def _make_stress_bundle(
        self,
        root: Path,
        name: str,
        *,
        frame_count: int,
        health: dict[str, int],
        nested_flippergotchi: bool = True,
        run_info: dict[str, object] | None = None,
    ) -> Path:
        bundle = root / name
        prefix = bundle / "flippergotchi" if nested_flippergotchi else bundle
        logs_dir = prefix / "logs"
        mods_dir = prefix / "modules"
        logs_dir.mkdir(parents=True, exist_ok=True)
        mods_dir.mkdir(parents=True, exist_ok=True)
        payload = "0123456789abcdef" * 4  # 64 B
        csum = sum(payload.encode("utf-8")) % 65521
        lines = ["FGSTRESS_START,8000,64,5000"]
        for seq in range(1, frame_count + 1):
            lines.append(f"FGSTRESS,{seq},64,{csum},{payload}")
        lines.append(f"FGSTRESS_END,{frame_count},5000000")
        (logs_dir / "session_1.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (mods_dir / "module_1.jsonl").write_text(
            json.dumps({"type": "outcome", "health": health}) + "\n", encoding="utf-8"
        )
        if run_info is not None:
            (bundle / "run_info.json").write_text(json.dumps(run_info), encoding="utf-8")
        return bundle

    def test_audit_uart_diagnostics_4096_and_legacy_2048_compat(self) -> None:
        tool = _load_analysis("audit_uart_diagnostics")
        self.assertEqual(tool.RX_BUFFER_BYTES, 4096)
        self.assertEqual(tool.LEGACY_RX_BUFFER_BYTES, 2048)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # 1. Current 4096 B buffer: peak 3100 with 0 drops and 3000 B residual is NOT a cap hit and IS conserved.
            b4096_ok = self._make_diag_bundle(
                base,
                "devrun_4096_ok",
                action="Beacon",
                health={
                    "rx_bytes": 30000,
                    "rx_consumed": 27000,
                    "uart_dropped": 0,
                    "rx_callbacks": 150,
                    "rx_queue_peak": 3100,
                    "rx_max_chunk": 256,
                    "parser_errors": 0,
                },
            )
            r4096_ok = tool.audit_bundle(b4096_ok)
            self.assertEqual(r4096_ok["rx_buffer_bytes"], 4096)
            self.assertFalse(r4096_ok["queue_hit_cap"])
            self.assertTrue(r4096_ok["conservation_ok"])

            # 2. Current 4096 B buffer hitting cap at 4096.
            b4096_cap = self._make_diag_bundle(
                base,
                "devrun_4096_cap",
                action="Packet",
                health={
                    "rx_bytes": 40000,
                    "rx_consumed": 38500,
                    "uart_dropped": 1400,
                    "rx_callbacks": 200,
                    "rx_queue_peak": 4096,
                    "rx_max_chunk": 256,
                    "parser_errors": 0,
                },
            )
            r4096_cap = tool.audit_bundle(b4096_cap)
            self.assertEqual(r4096_cap["rx_buffer_bytes"], 4096)
            self.assertTrue(r4096_cap["queue_hit_cap"])
            self.assertTrue(r4096_cap["conservation_ok"])

            # 3. Legacy 2048 B log auto-detection (historical peak=2051 with drops).
            b2048_legacy = self._make_diag_bundle(
                base,
                "devrun_2026-11-20_pkt",
                action="Packet",
                health={
                    "rx_bytes": 25000,
                    "rx_consumed": 23800,
                    "uart_dropped": 1165,
                    "rx_callbacks": 110,
                    "rx_queue_peak": 2051,
                    "rx_max_chunk": 256,
                    "parser_errors": 0,
                },
            )
            r2048 = tool.audit_bundle(b2048_legacy)
            self.assertEqual(r2048["rx_buffer_bytes"], 2048)
            self.assertTrue(r2048["queue_hit_cap"])
            self.assertTrue(r2048["conservation_ok"])

            # 4. Explicit override to 2048 rejects 3000 B residual.
            r_override = tool.audit_bundle(b4096_ok, rx_buffer_bytes=2048)
            self.assertEqual(r_override["rx_buffer_bytes"], 2048)
            self.assertTrue(r_override["queue_hit_cap"])
            self.assertFalse(r_override["conservation_ok"])

            # 5. Walk event health records are also parsed by load_final_health.
            b_walk = self._make_diag_bundle(
                base,
                "devrun_walk_health",
                action="Walk",
                walk_event=True,
                health={
                    "rx_bytes": 50000,
                    "rx_consumed": 50000,
                    "uart_dropped": 0,
                    "rx_callbacks": 300,
                    "rx_queue_peak": 1024,
                    "rx_max_chunk": 256,
                    "parser_errors": 0,
                },
            )
            r_walk = tool.audit_bundle(b_walk)
            self.assertEqual(r_walk["status"], "ok")
            self.assertEqual(r_walk["rx_buffer_bytes"], 4096)
            self.assertEqual(r_walk["health"]["rx_bytes"], 50000)

            # 6. Legacy batch report dynamically renders 2048 B when appropriate.
            legacy_summary = tool.summarise([r2048])
            legacy_verdict = tool.verdicts([r2048], legacy_summary)
            self.assertEqual(legacy_verdict["rx_buffer_bytes"], 2048)
            self.assertIn("2048-byte", legacy_verdict["interpretation"])

    def test_verify_uart_stress_4096_and_legacy_2048_compat(self) -> None:
        tool = _load_analysis("verify_uart_stress")
        self.assertEqual(tool.RX_BUFFER_BYTES, 4096)
        self.assertEqual(tool.LEGACY_RX_BUFFER_BYTES, 2048)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # 1. Clean 4096 B stress bundle (peak 2800, 0 drops -> complete, NOT cap hit).
            b4096 = self._make_stress_bundle(
                base,
                "stress_4096_clean",
                frame_count=10,
                health={"rx_bytes": 12000, "uart_dropped": 0, "rx_queue_peak": 2800},
            )
            rep4096 = tool.analyse(b4096)
            self.assertEqual(rep4096["verdict"], "complete")
            self.assertEqual(rep4096["rx_buffer_bytes"], 4096)
            self.assertFalse(rep4096["queue_hit_cap"])
            md4096 = tool.render_md(rep4096)
            self.assertIn("2800 / 4096", md4096)
            self.assertIn("4096-byte RX cap", md4096)

            # 2. Legacy 2048 B saturated bundle (peak 2051, dropped 900 -> auto-detected 2048 B cap).
            b2048 = self._make_stress_bundle(
                base,
                "stress_2048_legacy",
                frame_count=10,
                health={"rx_bytes": 12000, "uart_dropped": 900, "rx_queue_peak": 2051},
            )
            rep2048 = tool.analyse(b2048)
            self.assertEqual(rep2048["rx_buffer_bytes"], 2048)
            self.assertTrue(rep2048["queue_hit_cap"])
            md2048 = tool.render_md(rep2048)
            self.assertIn("2051 / 2048", md2048)
            self.assertIn("2048-byte RX cap", md2048)

            # 3. Direct devrun layout (logs/ and modules/ without flippergotchi/ prefix) + explicit override.
            b_flat = self._make_stress_bundle(
                base,
                "devrun_stress_flat",
                frame_count=5,
                nested_flippergotchi=False,
                health={"rx_bytes": 4000, "uart_dropped": 0, "rx_queue_peak": 2048},
            )
            rep_flat_4096 = tool.analyse(b_flat)
            self.assertEqual(rep_flat_4096["verdict"], "complete")
            self.assertEqual(rep_flat_4096["rx_buffer_bytes"], 4096)
            self.assertFalse(rep_flat_4096["queue_hit_cap"])

            rep_flat_2048 = tool.analyse(b_flat, rx_buffer_bytes=2048)
            self.assertEqual(rep_flat_2048["rx_buffer_bytes"], 2048)
            self.assertTrue(rep_flat_2048["queue_hit_cap"])


class TestHostCBehavioralUartAndStorageLog(unittest.TestCase):
    """Compile and run real `services/storage_log.c` and `services/uart_link.c`
    against minimal Furi mocks whenever a host C compiler is available.
    """

    def _find_cc(self) -> str | None:
        for candidate in ("gcc", "clang", "cc"):
            path = shutil.which(candidate)
            if path:
                return path
        return None

    def test_storage_log_coalescing_and_uart_irq_drain_c_behavioral(self) -> None:
        cc = self._find_cc()
        if not cc:
            self.skipTest("No host C compiler (gcc/clang/cc) available on PATH")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            storage_dir = tmp_dir / "storage"
            storage_dir.mkdir()

            # Minimal Furi + HAL + Storage mock headers for native compilation.
            (tmp_dir / "furi.h").write_text(
                textwrap.dedent(
                    """
                    #pragma once
                    #include <assert.h>
                    #include <stdbool.h>
                    #include <stddef.h>
                    #include <stdint.h>
                    #include <stdlib.h>
                    #include <string.h>

                    #define furi_assert(x) assert(x)
                    #define furi_check(x) assert(x)
                    #define FuriFlagWaitAny (0U)
                    #define FuriFlagError (1U << 31)
                    #define FuriWaitForever (0xFFFFFFFFU)

                    typedef struct FuriThread FuriThread;
                    typedef void* FuriThreadId;
                    typedef int32_t (*FuriThreadCallback)(void* context);

                    typedef struct {
                        uint8_t* data;
                        size_t cap;
                        size_t head;
                        size_t tail;
                        size_t len;
                    } FuriStreamBuffer;

                    FuriStreamBuffer* furi_stream_buffer_alloc(size_t size, size_t trigger_level);
                    void furi_stream_buffer_free(FuriStreamBuffer* sb);
                    size_t furi_stream_buffer_send(FuriStreamBuffer* sb, const void* data, size_t len, uint32_t timeout);
                    size_t furi_stream_buffer_receive(FuriStreamBuffer* sb, void* data, size_t len, uint32_t timeout);

                    FuriThread* furi_thread_alloc(void);
                    void furi_thread_free(FuriThread* t);
                    void furi_thread_set_name(FuriThread* t, const char* name);
                    void furi_thread_set_stack_size(FuriThread* t, size_t stack);
                    void furi_thread_set_context(FuriThread* t, void* ctx);
                    void furi_thread_set_callback(FuriThread* t, FuriThreadCallback cb);
                    void furi_thread_start(FuriThread* t);
                    void furi_thread_join(FuriThread* t);
                    FuriThreadId furi_thread_get_id(FuriThread* t);
                    uint32_t furi_thread_flags_set(FuriThreadId id, uint32_t flags);
                    uint32_t furi_thread_flags_wait(uint32_t flags, uint32_t opts, uint32_t timeout);
                    """
                ),
                encoding="utf-8",
            )
            (tmp_dir / "furi_hal.h").write_text(
                "#pragma once\n#include <furi.h>\n#include <furi_hal_serial.h>\n#include <furi_hal_serial_control.h>\n",
                encoding="utf-8",
            )
            (tmp_dir / "furi_hal_serial.h").write_text(
                textwrap.dedent(
                    """
                    #pragma once
                    #include <furi.h>
                    typedef enum { FuriHalSerialIdUsart = 0 } FuriHalSerialId;
                    typedef enum { FuriHalSerialRxEventData = (1U << 0) } FuriHalSerialRxEvent;
                    typedef struct FuriHalSerialHandle FuriHalSerialHandle;
                    typedef void (*FuriHalSerialAsyncRxCallback)(
                        FuriHalSerialHandle* handle, FuriHalSerialRxEvent event, void* context);
                    void furi_hal_serial_init(FuriHalSerialHandle* handle, uint32_t baud);
                    void furi_hal_serial_deinit(FuriHalSerialHandle* handle);
                    void furi_hal_serial_async_rx_start(
                        FuriHalSerialHandle* handle, FuriHalSerialAsyncRxCallback cb, void* ctx, bool report_err);
                    void furi_hal_serial_async_rx_stop(FuriHalSerialHandle* handle);
                    bool furi_hal_serial_async_rx_available(FuriHalSerialHandle* handle);
                    uint8_t furi_hal_serial_async_rx(FuriHalSerialHandle* handle);
                    void furi_hal_serial_tx(FuriHalSerialHandle* handle, const uint8_t* data, size_t len);
                    void furi_hal_serial_tx_wait_complete(FuriHalSerialHandle* handle);
                    """
                ),
                encoding="utf-8",
            )
            (tmp_dir / "furi_hal_serial_control.h").write_text(
                textwrap.dedent(
                    """
                    #pragma once
                    #include <furi_hal_serial.h>
                    FuriHalSerialHandle* furi_hal_serial_control_acquire(FuriHalSerialId id);
                    void furi_hal_serial_control_release(FuriHalSerialHandle* handle);
                    """
                ),
                encoding="utf-8",
            )
            (storage_dir / "storage.h").write_text(
                textwrap.dedent(
                    """
                    #pragma once
                    #include <stdbool.h>
                    #include <stddef.h>
                    #include <stdint.h>
                    #define EXT_PATH(x) "/ext/" x
                    #define FSAM_READ (1U)
                    #define FSAM_WRITE (2U)
                    #define FSOM_OPEN_EXISTING (1U)
                    #define FSOM_CREATE_ALWAYS (2U)
                    typedef struct Storage Storage;
                    typedef struct File File;
                    bool storage_simply_mkdir(Storage* s, const char* path);
                    bool storage_file_exists(Storage* s, const char* path);
                    File* storage_file_alloc(Storage* s);
                    void storage_file_free(File* f);
                    bool storage_file_open(File* f, const char* path, uint32_t acc, uint32_t mode);
                    bool storage_file_is_open(File* f);
                    size_t storage_file_read(File* f, void* buf, size_t len);
                    size_t storage_file_write(File* f, const void* buf, size_t len);
                    bool storage_file_sync(File* f);
                    bool storage_file_close(File* f);
                    """
                ),
                encoding="utf-8",
            )

            driver = tmp_dir / "driver.c"
            driver.write_text(
                textwrap.dedent(
                    """
                    #include <assert.h>
                    #include <stdio.h>
                    #include <stdlib.h>
                    #include <string.h>
                    #include "storage_log.h"
                    #include "uart_link.h"

                    /* ---- Mock Storage ---- */
                    struct Storage { int dummy; };
                    struct File {
                        bool open;
                        uint8_t sink[8192];
                        size_t sink_len;
                        size_t write_calls;
                        size_t last_write_sizes[64];
                        size_t sync_calls;
                        size_t synced_len;
                        size_t max_write_cap;
                    };
                    static struct File g_file;

                    bool storage_simply_mkdir(Storage* s, const char* path) { (void)s; (void)path; return true; }
                    bool storage_file_exists(Storage* s, const char* path) { (void)s; (void)path; return false; }
                    File* storage_file_alloc(Storage* s) {
                        (void)s;
                        memset(&g_file, 0, sizeof(g_file));
                        g_file.max_write_cap = sizeof(g_file.sink);
                        return &g_file;
                    }
                    void storage_file_free(File* f) { (void)f; }
                    bool storage_file_open(File* f, const char* path, uint32_t acc, uint32_t mode) {
                        (void)path; (void)acc; (void)mode;
                        f->open = true;
                        return true;
                    }
                    bool storage_file_is_open(File* f) { return f && f->open; }
                    size_t storage_file_read(File* f, void* buf, size_t len) { (void)f; (void)buf; (void)len; return 0; }
                    size_t storage_file_write(File* f, const void* buf, size_t len) {
                        if(!f || !f->open) return 0;
                        size_t avail = f->max_write_cap > f->sink_len ? (f->max_write_cap - f->sink_len) : 0;
                        size_t n = len < avail ? len : avail;
                        if(n > 0) {
                            memcpy(f->sink + f->sink_len, buf, n);
                            f->sink_len += n;
                        }
                        if(f->write_calls < 64) f->last_write_sizes[f->write_calls] = n;
                        f->write_calls++;
                        return n;
                    }
                    bool storage_file_sync(File* f) {
                        f->sync_calls++;
                        f->synced_len = f->sink_len;
                        return true;
                    }
                    bool storage_file_close(File* f) { f->open = false; return true; }

                    /* ---- Mock Furi StreamBuffer / Thread / Serial ---- */
                    struct FuriThread { int dummy; };
                    struct FuriHalSerialHandle {
                        const uint8_t* fifo;
                        size_t fifo_len;
                        size_t fifo_pos;
                        FuriHalSerialAsyncRxCallback cb;
                        void* ctx;
                    };
                    static struct FuriHalSerialHandle g_serial;
                    static uint32_t g_flag_set_calls = 0;
                    static size_t g_stream_alloc_size = 0;

                    FuriStreamBuffer* furi_stream_buffer_alloc(size_t size, size_t trigger_level) {
                        (void)trigger_level;
                        g_stream_alloc_size = size;
                        FuriStreamBuffer* sb = calloc(1, sizeof(*sb));
                        sb->data = malloc(size);
                        sb->cap = size;
                        return sb;
                    }
                    void furi_stream_buffer_free(FuriStreamBuffer* sb) {
                        if(!sb) return;
                        free(sb->data);
                        free(sb);
                    }
                    size_t furi_stream_buffer_send(FuriStreamBuffer* sb, const void* data, size_t len, uint32_t timeout) {
                        (void)timeout;
                        if(sb->len + len > sb->cap) return 0;
                        const uint8_t* src = data;
                        for(size_t i = 0; i < len; i++) {
                            sb->data[sb->tail] = src[i];
                            sb->tail = (sb->tail + 1U) % sb->cap;
                            sb->len++;
                        }
                        return len;
                    }
                    size_t furi_stream_buffer_receive(FuriStreamBuffer* sb, void* data, size_t len, uint32_t timeout) {
                        (void)timeout;
                        size_t n = len < sb->len ? len : sb->len;
                        uint8_t* dst = data;
                        for(size_t i = 0; i < n; i++) {
                            dst[i] = sb->data[sb->head];
                            sb->head = (sb->head + 1U) % sb->cap;
                            sb->len--;
                        }
                        return n;
                    }
                    FuriThread* furi_thread_alloc(void) { return calloc(1, sizeof(struct FuriThread)); }
                    void furi_thread_free(FuriThread* t) { free(t); }
                    void furi_thread_set_name(FuriThread* t, const char* name) { (void)t; (void)name; }
                    void furi_thread_set_stack_size(FuriThread* t, size_t stack) { (void)t; (void)stack; }
                    void furi_thread_set_context(FuriThread* t, void* ctx) { (void)t; (void)ctx; }
                    void furi_thread_set_callback(FuriThread* t, FuriThreadCallback cb) { (void)t; (void)cb; }
                    void furi_thread_start(FuriThread* t) { (void)t; }
                    void furi_thread_join(FuriThread* t) { (void)t; }
                    FuriThreadId furi_thread_get_id(FuriThread* t) { return (FuriThreadId)t; }
                    uint32_t furi_thread_flags_set(FuriThreadId id, uint32_t flags) {
                        (void)id; (void)flags;
                        g_flag_set_calls++;
                        return 0;
                    }
                    uint32_t furi_thread_flags_wait(uint32_t flags, uint32_t opts, uint32_t timeout) {
                        (void)flags; (void)opts; (void)timeout;
                        return 1U;
                    }
                    FuriHalSerialHandle* furi_hal_serial_control_acquire(FuriHalSerialId id) {
                        (void)id;
                        memset(&g_serial, 0, sizeof(g_serial));
                        return &g_serial;
                    }
                    void furi_hal_serial_control_release(FuriHalSerialHandle* handle) { (void)handle; }
                    void furi_hal_serial_init(FuriHalSerialHandle* handle, uint32_t baud) { (void)handle; (void)baud; }
                    void furi_hal_serial_deinit(FuriHalSerialHandle* handle) { (void)handle; }
                    void furi_hal_serial_async_rx_start(
                        FuriHalSerialHandle* handle, FuriHalSerialAsyncRxCallback cb, void* ctx, bool report_err) {
                        (void)report_err;
                        handle->cb = cb;
                        handle->ctx = ctx;
                    }
                    void furi_hal_serial_async_rx_stop(FuriHalSerialHandle* handle) { handle->cb = NULL; }
                    bool furi_hal_serial_async_rx_available(FuriHalSerialHandle* handle) {
                        return handle->fifo_pos < handle->fifo_len;
                    }
                    uint8_t furi_hal_serial_async_rx(FuriHalSerialHandle* handle) {
                        return handle->fifo[handle->fifo_pos++];
                    }
                    void furi_hal_serial_tx(FuriHalSerialHandle* handle, const uint8_t* data, size_t len) {
                        (void)handle; (void)data; (void)len;
                    }
                    void furi_hal_serial_tx_wait_complete(FuriHalSerialHandle* handle) { (void)handle; }

                    int main(void) {
                        /* 1. StorageLog 512 B sector write-coalescing test. */
                        struct Storage st = {0};
                        FlipperGotchiStorageLog* log = flippergotchi_storage_log_alloc(&st);
                        assert(log != NULL);
                        assert(flippergotchi_storage_log_open_at(log, "/ext/logs", "session", "log", 1));

                        uint8_t expected[4096];
                        size_t exp_len = 0;

                        /* 19 x 26 B = 494 B: 0 SD writes, bytes_written tracks accepted bytes. */
                        for(int i = 0; i < 19; i++) {
                            uint8_t chunk[26];
                            for(int j = 0; j < 26; j++) chunk[j] = (uint8_t)((i * 26 + j) & 0xFF);
                            assert(flippergotchi_storage_log_write(log, chunk, sizeof(chunk)) == 26);
                            memcpy(expected + exp_len, chunk, sizeof(chunk));
                            exp_len += sizeof(chunk);
                        }
                        assert(g_file.write_calls == 0);
                        assert(flippergotchi_storage_log_bytes_written(log) == 494);

                        /* 20th x 26 B crosses 512 B -> 1 exact 512 B sector write, 8 B left buffered. */
                        uint8_t chunk20[26];
                        for(int j = 0; j < 26; j++) chunk20[j] = (uint8_t)(0xA0 + j);
                        assert(flippergotchi_storage_log_write(log, chunk20, sizeof(chunk20)) == 26);
                        memcpy(expected + exp_len, chunk20, sizeof(chunk20));
                        exp_len += sizeof(chunk20);
                        assert(g_file.write_calls == 1);
                        assert(g_file.last_write_sizes[0] == 512);
                        assert(g_file.sink_len == 512);
                        assert(flippergotchi_storage_log_bytes_written(log) == 520);

                        /* Explicit flush drains remaining 8 B. */
                        assert(flippergotchi_storage_log_flush(log));
                        assert(g_file.write_calls == 2);
                        assert(g_file.last_write_sizes[1] == 8);
                        assert(g_file.sink_len == 520);

                        /* Large 1100 B write when buffer empty -> single 1100 B write directly. */
                        uint8_t big[1100];
                        for(size_t i = 0; i < sizeof(big); i++) big[i] = (uint8_t)((i * 7) & 0xFF);
                        assert(flippergotchi_storage_log_write(log, big, sizeof(big)) == sizeof(big));
                        memcpy(expected + exp_len, big, sizeof(big));
                        exp_len += sizeof(big);
                        assert(g_file.write_calls == 3);
                        assert(g_file.last_write_sizes[2] == 1100);

                        /* Small tail + close() must flush BEFORE storage_file_sync(). */
                        const uint8_t tail[] = "TAIL_MARKER\\n";
                        assert(flippergotchi_storage_log_write(log, tail, sizeof(tail) - 1) == sizeof(tail) - 1);
                        memcpy(expected + exp_len, tail, sizeof(tail) - 1);
                        exp_len += sizeof(tail) - 1;
                        assert(g_file.write_calls == 3);

                        flippergotchi_storage_log_close(log);
                        assert(g_file.write_calls == 4);
                        assert(g_file.sync_calls == 1);
                        assert(g_file.synced_len == exp_len);
                        assert(g_file.sink_len == exp_len);
                        assert(memcmp(g_file.sink, expected, exp_len) == 0);
                        assert(flippergotchi_storage_log_bytes_written(log) == exp_len);
                        flippergotchi_storage_log_free(log);

                        /* 2. UartLink 4096 B stream + multi-byte FIFO drain + single signal per IRQ. */
                        assert(FLIPPERGOTCHI_UART_STREAM_SIZE == 4096);
                        FlipperGotchiUartLink* uart = flippergotchi_uart_link_alloc(FuriHalSerialIdUsart, 115200);
                        assert(uart != NULL);
                        assert(g_stream_alloc_size == 4096);

                        g_flag_set_calls = 0;
                        const uint8_t burst12[] = {
                            'H', 'E', 'L', 'L', 'O', '_', 'B', 'U', 'R', 'S', 'T', '!'
                        };
                        g_serial.fifo = burst12;
                        g_serial.fifo_len = sizeof(burst12);
                        g_serial.fifo_pos = 0;
                        g_serial.cb(&g_serial, FuriHalSerialRxEventData, g_serial.ctx);

                        FlipperGotchiUartStats ust;
                        flippergotchi_uart_link_get_stats(uart, &ust);
                        assert(ust.rx_bytes == 12);
                        assert(ust.rx_dropped == 0);
                        assert(ust.rx_queue_high_watermark == 12);
                        assert(g_flag_set_calls == 1); /* Signaled once for all 12 bytes! */

                        /* Push 4100 more bytes (total 4112 -> 4096 fit, 16 dropped) in one IRQ. */
                        uint8_t big_burst[4100];
                        memset(big_burst, 'X', sizeof(big_burst));
                        g_serial.fifo = big_burst;
                        g_serial.fifo_len = sizeof(big_burst);
                        g_serial.fifo_pos = 0;
                        g_serial.cb(&g_serial, FuriHalSerialRxEventData, g_serial.ctx);

                        flippergotchi_uart_link_get_stats(uart, &ust);
                        assert(ust.rx_bytes == 4112);
                        assert(ust.rx_dropped == 16);
                        assert(ust.rx_queue_high_watermark == 4096);
                        assert(g_flag_set_calls == 2); /* One wakeup per IRQ! */

                        flippergotchi_uart_link_free(uart);
                        printf("OK: storage_log + uart_link behavioral tests passed\\n");
                        return 0;
                    }
                    """
                ),
                encoding="utf-8",
            )

            exe = tmp_dir / "test_uart_storage"
            cmd = [
                cc,
                "-Wall",
                "-Wextra",
                "-Werror",
                f"-I{tmp_dir}",
                f"-I{SERVICES}",
                str(driver),
                str(SERVICES / "storage_log.c"),
                str(SERVICES / "uart_link.c"),
                "-o",
                str(exe),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, f"Compile failed:\n{res.stdout}\n{res.stderr}")
            run_res = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
            self.assertEqual(run_res.returncode, 0, f"Test failed:\n{run_res.stdout}\n{run_res.stderr}")
            self.assertIn("OK: storage_log + uart_link behavioral tests passed", run_res.stdout)


if __name__ == "__main__":
    unittest.main()
