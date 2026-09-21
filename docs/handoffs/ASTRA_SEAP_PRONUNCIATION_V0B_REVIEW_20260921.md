# Astra review — SEAP-PRONUNCIATION-V0B

Date: 2026-09-21

Verdict: **REQUEST CHANGES.** `SEAP-PRONUNCIATION-V0B` is not accepted. It is a meaningful improvement over V0 and its focused suite passes, but the acceptance claims are not reproducible and the provenance/UI boundary remains incomplete.

## Evidence checked

- Reviewed commit `060b4efd6116fcfd111aae203b1ded17669b929a`, source, the submitted Anti handoff, and the V0B focused tests.
- Independent command: `$env:PYTHONIOENCODING='utf-8'; .\\.venv\\Scripts\\python.exe -m unittest -v tests/unit/test_pronunciation_v0b.py`.
- Result: **15/15 PASS**, including a local real-model fixture run. This is unit/integration evidence only; it does not prove pedagogical accuracy, calibration, or end-user acceptance.
- The default `python` is 3.14 and lacks `torch`; the same suite fails at import outside `.venv`. The passing run therefore depends on an already-prepared local environment.

## P1 — provenance contract is not enforced

`src/seap/pronunciation/service.py:102-104` detects a declared source hash that differs from the bytes actually analyzed, then executes `pass`. An independent offline probe supplied a source hash of 64 zeroes and valid WAV bytes; it returned two analyzed words while recording the false source hash beside the actual canonical hash.

This is not a valid source-to-canonical check: source audio may legitimately differ from canonical WAV after transcoding. The current code neither validates a declared canonical hash nor binds the source hash/ref through a trusted canonicalization result. The student endpoint also omits all source/canonical refs and hashes when calling `PronunciationService` (`demo_app/app.py:807-812`), despite `ASROrchestrationResult` exposing store refs.

**Anti must:** define separate source and canonical hash/reference fields; require/verify the canonical hash for analyzed bytes; carry the source provenance from the trusted ASR/canonicalization result; reject or emit an explicit non-publishable provenance failure on mismatch. Add regression cases for (a) valid non-identity source→canonical conversion, (b) forged source hash/ref, (c) wrong canonical hash, and (d) endpoint propagation.

## P1 — simulated acoustic evidence can be presented as completed analysis

For simulated requests the endpoint chooses `FixtureAcousticAdapter` (`demo_app/app.py:801-805`), then converts its scores to `PRONUNCIATION_CANDIDATE` objects and returns `pronunciation.status = COMPLETED` (`:813-816`). The response does not expose a pronunciation execution mode, fixture model identity, or simulated flag. This can make deterministic fixture output appear to be a real acoustic result in the normal student correction flow.

**Anti must:** preserve an explicit pronunciation execution mode/model provenance into the API response and UI; fixture/simulation results must be visibly simulation-only and must not enter a user-facing acoustic-assessment/correction claim unless the UI makes that state unambiguous. Add an endpoint-level regression for fixture mode and one for local real-model mode.

## P1 — model dependencies and offline availability are undeclared

V0B imports `torch` and `transformers` directly, but neither is declared in `pyproject.toml`, `deploy/requirements.lock`, nor `tests/requirements-test.txt`. `LocalPretrainedWav2Vec2Adapter._ensure_loaded()` may fall back to `from_pretrained(model_id)` when the local snapshot is absent, so a clean installation can neither reproduce the test nor guarantee local-only operation.

**Anti must:** declare the model runtime as a deliberate optional extra or a separately pinned test/runtime manifest, including compatible CPU wheel strategy and the exact model revision/cache acquisition procedure. Make offline behavior explicit and fail closed when the pinned local snapshot is unavailable; do not silently fetch during a demo. Supply a clean-environment evidence run on the project-supported Python 3.11 runtime.

## P2 — submitted evidence is not bound to the reviewed commit

The handoff and two execution-record files are untracked after commit `060b4ef`, although the handoff says all artifacts were committed. No reviewer hash manifest binds these documents to the source. Correct this claim and provide a new evidence directory with source/artifact hashes. Do not overwrite the submitted record.

## Next handoff requirements

Return one new revision with: clean-tree commit SHA; requirement→code→test→evidence matrix; new immutable evidence directory; the focused suite plus the new endpoint/provenance regressions; Python 3.11 environment and dependency snapshot; and an honest statement that threshold calibration, tone scoring, and pronunciation accuracy remain unverified.

Do not open CVD-2/CVD-3, G1.5, or claim production/pedagogical acceptance in this remediation.
