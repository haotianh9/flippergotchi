---
name: audit-own-network
description: Review authorized owned-network teaching evidence and synthetic offline verification fixtures.
---

# Audit Own Network

Follow [AGENTS.md](../../../AGENTS.md) for the shared workflow and approval rules.

Use [the owned-link lesson](../../../learning/notes/c2_owned_link/owned_link.md) and [evidence policy](../../../docs/evidence_policy.md). Restrict work to the operator's own equipment and approved retained or synthetic data. Keep credentials, raw captures and identifiers local.

The existing offline self-test checks the analyzer against known-answer vectors:

```bash
python analysis/audit_handshake.py --self-test
```

Distinguish format parsing, input validity and verified cryptographic results in the report. Preserve failed checks and the source of each fixture. Public release actions follow the [first-release scope](../../../docs/first_public_release.md); legacy private experiments do not authorize a new active operation.
