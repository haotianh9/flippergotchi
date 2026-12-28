---
name: run-action
description: Run an approved supported FlipperGotchi measurement and collect complete session evidence.
---

# Run Action

Follow [AGENTS.md](../../../AGENTS.md) for the shared workflow and approval rules.

1. Use [hardware-connect](../hardware-connect/SKILL.md) to verify device identity and capability. Check the [action contract](../../../docs/agent_action_contract.md) and the current [release scope](../../../docs/first_public_release.md).
2. For an approved passive CSI summary measurement, the host runner supports:

```bash
python tools/run_flippergotchi_action.py --action CSIPSum --wait-seconds 20 --capture-stream
```

Use the tool help and [tool index](../../../tools/README.md) for other supported options. Confirm actual profile admission before launching any action. Standard laboratory communication requires explicit bounded authorization and the operator's own compatible peer.
3. Keep live capture on the host-stream CDC through teardown. Record the actual action result, timeout or error, device uptime, UART loss, parser errors and resource restoration. Verify a final idle/disarmed state.
4. Keep raw sessions under ignored local paths. Save a sanitized manifest and relevant quantitative report; preserve failures. See [evidence policy](../../../docs/evidence_policy.md).

For endurance, use the existing `tools/run_rc1_endurance.py` and the [M26 report](../../../experiments/sdr_integration/rc1_2_live_qualification_2026-12-28.md). Walk Survey and scientific policy comparisons follow their own documented experiment requirements.
