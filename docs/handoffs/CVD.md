# SEAP Contextual Voice Decision (CVD) - Master Architectural Handoff (Run 05)

**Revision**: 5.0.0 (Run 05 - Generalized Guard Hardening, Boundary Authorization & Multi-Suite Linux Verification)  
**Date**: 2026-09-16  
**Engineers**: Backend Architect, Test Automation Engineer, Voice AI Integration Engineer  
**Status**: CVD-0 & CVD-1 Prototype Fully Remediated & Verified on Native Linux Debian WSL2 (Python 3.11.2, jsonschema==4.26.0) — 27/27 Unit Tests PASS (0 skips, 0 failures), 21/21 Applicable Flow Probes PASS (0 failed, 1 not applicable on case-sensitive Linux; 22/22 PASS on Windows), 9/9 Extended Review Probes PASS (0 failed), 8/8 Generalization Probes PASS (0 failed) | Awaiting Reviewer Approval | Cloud accuracy unverified (offline mock/synthetic isolation)

---

## 1. Executive Summary & Review Remediation (Run 05)

Following the Astra Run 04 Review (`ASTRA_CVD_RUN04_REVIEW_20260916.md`), all findings (P1-01 through P2-05) have been systematically remediated and verified under native Linux Python 3.11.2 and Windows:

### Key Invariants Enforced in Run 05

1. **Elimination of Structural Auto-Select Workarounds (P1-01)**:
   - In `src/seap/voice/policy.py`, Rule 3 strictly abstains (`NEEDS_REVIEW`) whenever acoustic confidence evidence (`confidence_delta`) is missing or `None`.
   - Removed all structural exceptions: attached punctuation (`has_attached_punct`) and repeated tokens (`is_repeated`) no longer substitute for acoustic evidence. Token structure is orthogonal to acoustic evidence.
   - Decoupled test fixtures per Astra directive: regression invariant probes verify that punctuation and repetition abstain when confidence is absent, while apply-edit formatting tests (e.g. punctuation and spacing preservation) use explicit valid acoustic evidence (`confidence_delta >= 0.15`) to authorize replacements.

2. **Boundary Authorization Verification (P1-02)**:
   - Removed the literal string blacklist (`tenant_id == "unverified-tenant"`) from `src/seap/voice/runner.py`.
   - Established an explicit authorization boundary: `CVDRunner` accepts an optional `tenant_verifier` protocol. If a caller specifies a `tenant_id` without an authorized verifier verifying asset ownership, the runner fails closed (`PipelineStatus.FAILED`, 0 ASR calls) before invoking any ASR adapters.
   - All unverified tenants (`unverified-tenant`, `unverified-tenant-2`, `tenant-other`) receive identical fail-closed security handling.

3. **Boundary Enforcement of Consent Manifest & Session Budget (P1-03)**:
   - In `tools/cvd/cli.py`, the `--consent` manifest path is strictly verified: the file must exist, contain a valid non-empty JSON object, and lack revocation flags (`revoked: false`), or CLI exits with code 2 and 0 transport calls.
   - The `--budget` argument is validated as a finite positive number, converting to discrete `session_budget_calls`.
   - In `src/seap/voice/groq_adapter.py`, completely eliminated the `SEAP_LIVE_OPT_IN` environment variable bypass. Live transport strictly requires explicit `live_authorized=True` passed at initialization.
   - In `src/seap/voice/runner.py`, candidate challenger evaluations are bounded by session budget: `max_challengers = min(MAX_CHALLENGER_CALLS, max(0, cvd_input.session_budget_calls - 1))`.
   - CLI default for live execution is shadow mode (`is_shadow = True`), requiring explicit opting in for transcript substitution.

4. **Unified Spatial Overlap & Challenger Text Validation (P1-04)**:
   - In `src/seap/voice/runner.py`, candidate spatial overlap filtering is unified across single-word and multi-word challenger candidates: strictly positive interval overlap `min(cw_end, target_end_crop) - max(cw_start, target_start_crop) > 0.0`.
   - Timestamps are normalized between utterance timeline and crop-relative timeline. Candidates outside the target interval or crop duration are rejected.
   - Challenger `text` field is strictly validated: non-string or `null` challenger text degrades the pipeline (`PipelineStatus.DEGRADED`), retains the baseline text, and abstains from replacement.

5. **Honest Traceability & Contract Scope (P2-05)**:
   - Explicit subrequirement tracking distinguishes between implemented/tested core contracts and deferred milestones (multi-tenant database migrations, cloud accuracy evaluation, and corpus collection).

---

## 2. Requirement Traceability Matrix

| Finding ID | Requirement / Rule | Implementation File | Verification Test / Probe | Status |
| :--- | :--- | :--- | :--- | :--- |
| **P1-01** | Zero structural auto-select; strict abstinence on missing confidence; decoupled test evidence | `src/seap/voice/policy.py`, `tests/unit/test_cvd_runner_offline.py` | Probes `punctuation_not_acoustic_evidence`, `repetition_not_acoustic_evidence`, `preserve_punctuation_and_spacing_on_edit` | **RESOLVED** |
| **P1-02** | Boundary authorization verifier; elimination of literal tenant blacklist | `src/seap/voice/runner.py` | Probes `tenant_verification_not_literal_blacklist`, `missing_provenance_rejected_before_asr` | **RESOLVED** |
| **P1-03** | Validated consent manifest; finite positive budget calls; removal of env bypass | `tools/cvd/cli.py`, `src/seap/voice/groq_adapter.py`, `runner.py` | Probes `consent_manifest_must_exist_and_be_valid`, `budget_one_cannot_allow_four_calls`, `environment_optin_still_requires_manifest_budget` | **RESOLVED** |
| **P1-04** | Unified spatial overlap check; timestamp normalization; strict challenger text validation | `src/seap/voice/runner.py` | Probes `single_neighbor_also_requires_target_alignment`, `malformed_challenger_text_degrades` | **RESOLVED** |
| **P2-05** | Contract boundaries; honest status reporting; multi-suite evidence | `docs/handoffs/CVD.md`, `launch.py` | Full Run 05 verification suite under Linux Debian WSL2 (Python 3.11.2) | **RESOLVED** |

---

## 3. Subrequirement Implementation & Scope Status

| Subrequirement | Description | Scope Level | Status | Details |
| :--- | :--- | :--- | :--- | :--- |
| **CVD-0 / Contracts** | Data models, serialization, runtime bounds validation, JSON schema | Core CVD | **IMPLEMENTED & TESTED** | `src/seap/voice/contracts.py`, `docs/cvd/contracts_schema.json` |
| **CVD-0 / Quality Gate** | Audio header validation, duration, clipping, near-silence, RMS | Core CVD | **IMPLEMENTED & TESTED** | `src/seap/voice/quality.py`, 7 quality unit tests |
| **CVD-1 / Uncertainty** | Homophone dictionary lookup (EN/VI), low-confidence span detection | Core CVD | **IMPLEMENTED & TESTED** | `src/seap/voice/uncertainty.py` |
| **CVD-1 / Context Crop** | Spoken context prompting, immutable in-memory audio cropping | Core CVD | **IMPLEMENTED & TESTED** | `src/seap/voice/context.py` |
| **CVD-1 / Policy Engine** | Rule-based arbitration, protected token negation guard, delta threshold | Core CVD | **IMPLEMENTED & TESTED** | `src/seap/voice/policy.py`, 6 policy unit tests |
| **CVD-1 / Runner Engine** | Offline & mock orchestration, budget caps, overlap filtering, degradation | Core CVD | **IMPLEMENTED & TESTED** | `src/seap/voice/runner.py`, 10 runner unit tests |
| **CVD-1 / Boundary Gate** | Consent manifest validation, session budget reservation, no env bypass | CLI & Adapter | **IMPLEMENTED & TESTED** | `tools/cvd/cli.py`, `src/seap/voice/groq_adapter.py` |
| **CVD-2 / Corpus Pilot** | 16 speakers, 160 segments, dual-labeling annotation protocol | Milestone G1.5 | **DOCUMENTED PROTOCOL** | Offline isolation only; cloud accuracy unverified |
| **Tenant Provenance DB** | Multi-tenant database schema, asset cryptographic ownership | Milestone G1.5 | **DEFERRED / OUT OF SCOPE** | Handled via in-memory verifier boundary in prototype |

---

## 4. Evidence Manifest (Run 05)

All official Run 05 artifacts are recorded in `docs/handoffs/evidence/cvd/run05-20260916/`:
- `launch.py`: Linux Python 3.11 harness with hash verification, 4-suite execution, and offline network mock block.
- `environment.json`: Execution runtime snapshot (Linux Debian WSL2 kernel 5.10.16.3, Python 3.11.2, jsonschema==4.26.0).
- `unit_tests.log`: Full execution log of 27 unit tests running on Python 3.11.2 (27 PASS, 0 failures, 0 errors, 0 skips).
- `probes.json`: Unit runner & contract verification summary.
- `flow_probes.json`: Flow probes output (21 PASS, 0 FAILED, 1 not_applicable on case-sensitive Linux; 22 PASS on Windows).
- `extended_probes.json`: Extended review probes output (9 PASS, 0 FAILED).
- `generalization_probes.json`: Generalization probes output (8 PASS, 0 FAILED).
- `summary.json`: Unified pass/fail validation report (27 unit PASS, 21 flow PASS, 9 extended PASS, 8 generalization PASS).
- `verification.json`: Reviewer-ready verification package with complete source and artifact hashes.
- `handoff_hash_check.json`: 15/15 source files verified against on-disk hashes.

### SHA-256 Hash Table (Run 05 Source Files)

| Component / Artifact | Path | SHA-256 Checksum |
| :--- | :--- | :--- |
| **Contracts Schema** | `docs/cvd/contracts_schema.json` | `35DE348F43A57BA86D19570574E8CA49D4E0E80CC9EF95FE1A5FCE59E07134FA` |
| **Contracts Model** | `src/seap/voice/contracts.py` | `525DB4CF9E5F8B1DAAAEE1454348C8A7FFB1864A1C4F74EF416B656A56261C24` |
| **Quality Gatekeeper** | `src/seap/voice/quality.py` | `2672E5AB0646FDD75C25F11F296DC8B05C282618A4E61325685D3EEB7644137B` |
| **Uncertainty Detector** | `src/seap/voice/uncertainty.py` | `0A3FA72A4384E0A4B714AC09567DC71EB045A1A8DAEC1E9166C9362CE4B2760A` |
| **Spoken Context & Crop** | `src/seap/voice/context.py` | `A5DADAFAE8EACCA646D73F1AF1D9224AC6B068B64A21A220032CA77FAAC48859` |
| **Policy Engine** | `src/seap/voice/policy.py` | `36AD614DEA1107AD6A630F2C553492EF55FC07A0C2A5103DABD0194BDB266852` |
| **Groq Adapter** | `src/seap/voice/groq_adapter.py` | `0BBCD4143B80C250ACECFBB8E017C4DDB24F4A3BE709DFF08AFEFCF3EC59ED66` |
| **Runner Orchestrator** | `src/seap/voice/runner.py` | `F980B5CDD14596ED5123E2F19EDB7F6D0986261B8425C0F25A5F62C59D75B93D` |
| **Voice Package Init** | `src/seap/voice/__init__.py` | `BC82794880363A869CFAE8A9C93FC2A8D84270437CCF66FB4BB76A42BA06AEFA` |
| **CLI Entrypoint** | `tools/cvd/cli.py` | `F50B0A0E626F5B15F4F33B1709A0ECBE505DCFB9243D16A53DDFDEF78A7BE52A` |
| **Tools Init** | `tools/cvd/__init__.py` | `0260E20B103BA2D26FC43902EEEC1D7ED6DC1AD54AF1E209559C2D4C7028FEA3` |
| **Contracts Unit Suite** | `tests/unit/test_cvd_contracts.py` | `9B58C830E1D2D8AB0EF3CF4588C6401CD09078ABB5C4604EEB6A25E362312306` |
| **Policy Unit Suite** | `tests/unit/test_cvd_policy.py` | `0D7A3DDA25E4503663E1EF4828822CB9DA0A3B5B29180E1C7754D66CE58E07A8` |
| **Quality Unit Suite** | `tests/unit/test_cvd_quality.py` | `A12A27C6DF8AD1AA9C31236812B7DB2FE091F5CD2C479C6D087FBBB731E12E71` |
| **Offline Runner Unit Suite**| `tests/unit/test_cvd_runner_offline.py` | `84E16715ACD23490708635D6317DF92BAACF7B24B9135C5FEF1FD70E0B4AB1E6` |

---

## 4. Test Dependencies

Test-specific dependencies are defined in `tests/requirements-test.txt` to keep `deploy/requirements.lock` completely clean and isolated:
```
jsonschema==4.26.0
```

---

## 5. Corrected CVD-2 Pilot Corpus Protocol

In alignment with the Astra assignment specification, the CVD-2 pilot corpus requirements are restored to the intended experimental protocol:
1. **Corpus Size & Diversity**:
   - 16 distinct speakers (balanced gender and regional accents).
   - 160 free-speech audio segments (10 segments per speaker).
   - Split across balanced conversational and topical domains.
   - Includes both clean studio audio and authentic noisy / acoustic ambiguous conditions.
2. **Annotation Protocol**:
   - Dual labeling per segment: `heard_transcript` (consensus of two independent verbatim human annotators with adjudication of any discrepancies; baseline ASR is strictly an evaluation subject, never ground truth) and `intended_transcript` (ground truth utterance confirmed directly by the original speaker).
   - Marked confusion spans and target disambiguation tokens.
3. **Consent & Governance**:
   - Standard academic research consent authorizing cloud ASR evaluation.
   - Bounded API budget manifest before executing live Groq pilot runs.
