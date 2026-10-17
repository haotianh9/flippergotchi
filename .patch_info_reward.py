"""One-shot patch: information-gain reward in channel_scheduler.c."""
from pathlib import Path

p = Path(__file__).resolve().parent
target = p.parent / "firmware" / "flipper_app" / "services" / "channel_scheduler.c"
s = target.read_text(encoding="utf-8")
E = "\r\n" if "\r\n" in s else "\n"
L = []
a = L.append

a("    breakdown.rssi_x100 = ((uint32_t)rssi_strength * 100U) / 60U;")
a("")
a("    /* Information gain, expressed per second of dwell.")
a("     *")
a("     * discovery  - APs never seen before this session: entropy reduction on the")
a("     *               AP set, the rarest and most valuable term")
a("     * refinement - APs known to the session but newly active in this window: they")
a("     *               refine where and when an entity appears, so they carry")
a("     *               information even though the AP itself is not new")
a("     * diversity  - distinct stations seen in the window. Station-level entities are")
a("     *               the most numerous and, on the retained evidence, the largest")
a("     *               single information carrier")
a("     * coverage   - distinct APs observed in the window, a coarse coverage proxy")
a("     *")
a("     * new_in_session <= new_in_window by construction, but clamp anyway so a")
a("     * malformed record cannot underflow.")
a("     */")
a("    uint32_t refinement_count = window->new_in_window;")
a("    if(refinement_count > window->new_in_session) {")
a("        refinement_count -= window->new_in_session;")
a("    } else {")
a("        refinement_count = 0;")
a("    }")
a("")
a("    breakdown.discovery_x100 = (1000U * window->new_in_session) / dwell_s;")
a("    breakdown.refinement_x100 = (400U * refinement_count) / dwell_s;")
a("    breakdown.diversity_x100 =")
a("        (60U * (window->unique_transmitter_count + window->unique_receiver_count)) /")
a("        dwell_s;")
a("    breakdown.coverage_info_x100 = (25U * window->aps_seen) / dwell_s;")
a("    breakdown.novelty_x100 = breakdown.discovery_x100 + breakdown.refinement_x100 +")
a("                             breakdown.diversity_x100 + breakdown.coverage_info_x100;")
a("")
a("    /* Throughput, demoted to a tie-breaker. See")
a("     * FLIPPERGOTCHI_SCHEDULER_THROUGHPUT_WEIGHT_PCT for the measurement. */")
a("    breakdown.yield_x100 =")
a("        ((100U * window->beacons + 100U * window->probes + 60U * window->mgmt_frames +")
a("          40U * window->ctrl_frames + 100U * window->data_frames + 150U * window->eapol) *")
a("         FLIPPERGOTCHI_SCHEDULER_THROUGHPUT_WEIGHT_PCT) /")
a("        (100U * dwell_s);")
a("    breakdown.repeat_penalty_x100 = (window->known_repeat * 10U) / dwell_s;")
new_block = E.join(L)

old_lines = [
    "    breakdown.rssi_x100 = ((uint32_t)rssi_strength * 100U) / 60U;",
    "    breakdown.novelty_x100 =",
    "        (225U * window->new_in_session + 100U * window->new_in_window +",
    "         25U * window->aps_seen) /",
    "        dwell_s;",
    "    breakdown.yield_x100 =",
    "        (100U * window->beacons + 100U * window->probes + 60U * window->mgmt_frames +",
    "         40U * window->ctrl_frames + 100U * window->data_frames + 150U * window->eapol +",
    "         20U * (window->unique_transmitter_count + window->unique_receiver_count)) /",
    "        dwell_s;",
    "    breakdown.repeat_penalty_x100 = (window->known_repeat * 10U) / dwell_s;",
]
old_block = E.join(old_lines)

if old_block not in s:
    raise SystemExit("ERROR: score block anchor not found; file may already be patched")
s = s.replace(old_block, new_block, 1)

old_tot = [
    "    breakdown.total_x100 = breakdown.yield_x100 + breakdown.novelty_x100 +",
    "                           ((50U * breakdown.rssi_x100) / 100U) +",
    "                           breakdown.exploration_x100 + breakdown.coverage_x100;",
]
new_tot = [
    "    breakdown.total_x100 = breakdown.novelty_x100 + breakdown.yield_x100 +",
    "                           ((50U * breakdown.rssi_x100) / 100U) +",
    "                           breakdown.exploration_x100 + breakdown.coverage_x100;",
]
ot, nt = E.join(old_tot), E.join(new_tot)
if ot not in s:
    raise SystemExit("ERROR: total anchor not found")
s = s.replace(ot, nt, 1)

if '#include "app_config.h"' not in s:
    s = s.replace(
        "#include <string.h>" + E,
        "#include <string.h>" + E + E + '#include "app_config.h"' + E,
        1,
    )

target.write_text(s, encoding="utf-8", newline="")
print("patched:", target)
