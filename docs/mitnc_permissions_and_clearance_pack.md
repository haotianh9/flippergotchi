# MITNC-preserving RC7 — minimum distribution checklist

**Owner decision (2026-12-28):** keep [MITNC-1.0](../LICENSE) on rights-cleared original material. Do not send permission or counsel inquiry emails; prior letter templates and GPL conversion proposals are superseded, not approved actions. No extensive rewrite just to meet a release date. Keep the existing repository private until the actual distribution boundary is resolved.

The detailed technical findings, exact pins, linkage inventory and source comparisons remain in the [forensic dossier](rc7_licensing_provenance_dossier.md), [third-party notices](../THIRD_PARTY_NOTICES.md) and [SBOM](sbom_rc1.spdx.json). They are evidence, not legal clearance. See [minimum release checklist](first_public_release.md).

## 1. Gate G1 — FAP

Review existing applicable SDK/license terms and actual source/linkage. The previous audit found 149 named undefined SDK symbols; this is linkage evidence, not a dispositive legal judgment. If adequate MITNC-compatible distribution basis is not established, hold affected source and binary, not just the prebuilt FAP. No external permission emails, GPL conversion, or source-only/renamed-repository workaround.

## 2. Gate G2 — SDR and historical overlay

The referenced NoModem SDR files carry GPL-3.0-or-later notices. Review actual expressive reuse, independent material and applicable licenses in RX, TX and historical S2 overlay. Functional hardware facts and copyright-protected expression are distinct. If adequate distribution rights are not established, withhold affected source/binary and public history; preserve complete original private/local work. Do not count renamed constants, reduced token overlap or removed gitlinks as a cure. No new clean-room redevelopment is mandatory for this minimum release; it can remain later work.

## 3. Gates G4 and G5

- G4: assign accurate file-level SPDX/copyright notices only where rights are established. Preserve third-party terms. Hold unresolved files.
- G5: M26 host import decoupling passed (0/95 Python files); no need to repeat unless changed.
- G3: Apache-2.0 election for applicable dual-licensed SDK components retained.

## 4. Optional vendor references

The nine gitlinks are reference-only for the main build, uninitialized in clean CI. Keep them unchanged unless actual project-layout needs justify link-only conversion. [Reference pins and roles](../vendor/README.md) and original notices are preserved. Removing gitlinks does not remove copyright or linkage obligations.

## 5. Closing decision

| Gate | Minimum outcome |
| --- | --- |
| G1 / G2 | Existing rights established, or explicit distribution hold/exclusion |
| G4 | Accurate original/third-party notices for actual released material |
| G5 | Passed on M26 |
| RC7 | Remains NO-GO until the actual intended public source/history/assets are cleared |

If a core component must be withheld, prepare one clearly described minimal rights-cleared source/tool/firmware subset for owner scope approval. If full paired product cannot be cleared and reduced scope is not approved, retain private staging. No public visibility change and no claim that deleting optional references makes the full product license-compatible.
