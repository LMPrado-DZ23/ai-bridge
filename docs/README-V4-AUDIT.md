# README V4 — audit and claim ledger

Date: 2026-12-12
Branch: codex/professional-v2
HEAD: 16fd9fab62c5d44525dc86bd83d5ee176f6f0415

## Claim status

| Claim | Status | Evidence |
|---|---|---|
| Local proxy and three client protocols exist | COMPROVADO_NESTE_HEAD | tests/test_proxy*.py, docs/engineering/ARCHITECTURE.md |
| Provider/model catalog and diagnostics exist | COMPROVADO_NESTE_HEAD | ai_bridge/provider_catalog.py, tests/test_provider_catalog.py |
| Agent discovery is automatic and non-executing by default | COMPROVADO_NESTE_HEAD | scripts/agents_screen_e2e.py, docs/engineering/HOMOLOGATION.md |
| Execution is safe by default | COMPROVADO_NESTE_HEAD | ai_bridge/execution_policy.py, focused security suite |
| OAuth works for every listed client/provider | NAO_HOMOLOGADO | no claim in README; see compatibility matrix |
| First real inference succeeds for every API | NAO_HOMOLOGADO | live credentials/cost policy not used |
| Native desktop window is homologated on every OS | PARCIAL | Windows smoke only; Linux/macOS NOT_RUN |
| Public downloads match this HEAD | INEXATO if stated | public latest is older; README separates it |
| Historical gallery is from the current HEAD | PARCIAL | five gallery PNGs are from c309397; the cover is an operator capture from 2026-12-12 |

## Editorial checks

- Portuguese and English READMEs distinguish public release, branch candidate and local evidence.
- No “best”, “universal OAuth”, “all providers”, “100%”, Cowork or Computer Use claim is used
  as a verified feature.
- Links to OAuth, audit, architecture, compatibility and release documents were checked against
  files in this tree.
- Old SVG/PDF assets remain because the test contract and document history reference them; no
  deletion was necessary.
- Relative-link check: 0 missing targets across both READMEs, executed 2026-12-12 with
  PowerShell Select-String/Test-Path.

## Current limitations

Live client/provider execution, clean external Windows installation, signatures/SmartScreen,
other desktop operating systems and release publication remain outside the evidence of this
branch. The documentation outcome is DOCUMENTATION_READY after the redaction and stale-claim
corrections in this working tree; it is not RELEASE_READY.
