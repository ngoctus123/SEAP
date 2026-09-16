# ADR 001: Contextual Voice Decision (CVD) Architecture for Homophone and Acoustic Disambiguation

- **Status**: Proposed (Awaiting Reviewer Approval)
- **Date**: 2026-09-15
- **Deciders**: SEAP Architecture Team (agency-ai-engineer, agency-backend-architect, agency-voice-ai-integration-engineer)
- **Consulted**: Astra Guidelines (`ASTRA_CVD_PLAN_AND_ANTI_ASSIGNMENT_20260915.md`, `ASTRA_CVD_RUN01_REVIEW_20260915.md`), G1 Architecture Team
- **Milestone Scope**: CVD-0 & CVD-1 Offline Prototype (G1.4 compatibility retained, G1.5 decoupled)

---

## 1. Context and Problem Statement

In spoken audio evaluation (specifically Vietnamese and English free-speech audio), standard automatic speech recognition (ASR) engines frequently misrecognize words that are phonetically identical or near-identical (homophones and near-homophones). Common failure modes include:
- English: `mine` vs `my`, `seat` vs `sit`, `their` vs `there` / `they're`, `accept` vs `except`.
- Vietnamese: `sương` vs `xương`, `dành` vs `giành`, `chính sự` vs `chín sự`, regional tone/initial consonant mergers (`s/x`, `d/gi/r`, `ch/tr`).

When isolated acoustic evidence is ambiguous, human listeners disambiguate meaning using **immediate spoken context** (the syntactic and semantic context of adjacent phrases) combined with targeted acoustic re-inspection.

However, naive post-processing via large language models (LLMs) creates severe architectural hazards:
1. **Hallucinated Transcripts**: Pure text LLMs alter valid spoken phrasing to match written literary norms, erasing spoken disfluencies or changing words the user never uttered.
2. **Timing Desynchronization**: Text edits destroy word-level timestamp alignment required for pronunciation scoring and audio segment playback.
3. **Prompt Injection & Drift**: External text prompts can inject instructions into the evaluation pipeline.
4. **Provider Constraints**: Production providers (such as Groq's `whisper-large-v3` / `whisper-large-v3-turbo`) provide transcript text, segment timestamps, and word-level timestamps, but **do not expose acoustic lattice representations, N-best token graphs, or phonetic logprobs**. Fabricating phoneme probabilities without engine support violates auditability and scientific integrity.

---

## 2. Decision Drivers

1. **Acoustic Grounding**: Decisions must rely on acoustic re-decoding with targeted spoken context, never pure ungrounded text rewriting.
2. **Provider Realism**: Must work within real Groq STT capabilities (token budget <= 150 tokens for prompts, word timestamps, segment logprobs) without assuming non-existent lattice APIs.
3. **Timestamp Integrity**: Never invent word timestamps by linear interpolation. If challenger crops do not yield precise word boundaries, retain segment bounds and flag timing status (`NEEDS_MANUAL_ALIGNMENT`).
4. **Baseline Immutability**: The primary ASR transcript remains immutable. CVD produces an auditable revision with explicit provenance, confidence deltas, and rationale. Shadow mode (`SEAP_CVD_ENABLED=false`) is the default.
5. **Token-Level Occurrence Alignment**: Edits must target exact token positions, never global text replacement or substring matches.
6. **Budget Guardrails**: Maximum 3 challenger evaluations per utterance (1 baseline + 3 challengers cap).
7. **Fail-Closed & Graceful Degradation**: Audio defects or provider errors (429, timeout) must cleanly degrade to baseline preservation (`NEEDS_REVIEW`), never crashing or fabricating results.
8. **Protected Classes**: Critical semantic tokens (negations like *not/không*, numerical quantities) must never be auto-substituted by the automated policy.

---

## 3. Architecture & Considered Options

### Option A: Pure Text LLM Post-Correction (Rejected)
Feed raw transcript to an LLM to "fix homophones".
- *Disadvantages*: Destroys timestamps, prone to hallucination, erases genuine grammar errors made by learners, vulnerable to prompt injection.

### Option B: Local Lattice / Phoneme Forced Aligner (Deferred to CVD-3)
Run local Kaldi/Wav2Vec2 phoneme aligner and CTC lattice rescoring.
- *Disadvantages*: Violates lightweight deployment constraints, introduces heavy C++ / CUDA dependencies, exceeds MVP scope.

### Option C: Contextual Voice Decision Pipeline (Chosen)
A multi-stage deterministic pipeline:
1. **Audio QA Gatekeeper**: Validates 16-bit PCM WAV headers, duration (0.5s-180s), sample rate (8k-48k), clipping ratio (>2% threshold), and near-silence before API dispatch. Rejects FLAC, 24-bit, and malformed files.
2. **Baseline ASR**: Executes baseline transcription with word timestamps (or fail-closed on missing key).
3. **Acoustic & Semantic Uncertainty Detector**: Scans for low-confidence spans and registered homophone confusion sets (`mine/my`, `sương/xương`, etc.).
4. **Spoken Context & Crop Builder**: Isolates the disputed audio span (bounded <= 5.0s with padding) and constructs a sanitized context prompt (<= 150 tokens).
5. **Budgeted Challenger Re-decoding**: Calls Groq STT (max 3 calls) on the targeted audio crop conditioned on spoken context.
6. **Policy Engine**: Applies strict rules (confidence threshold, token-level confusion membership, protected entity guard) to decide:
   - `KEEP_BASELINE`: Baseline is preserved.
   - `SELECT_ALTERNATIVE`: High-confidence contextual alternative accepted with explicit provenance.
   - `NEEDS_REVIEW`: Ambiguity remains; flagged for human-in-the-loop review.
7. **Shadow / Live Publication**: If shadow mode (default), resolved transcript equals baseline; proposals are logged for review.

---

## 4. Consequences and Verification Status

- **Status**: Proposed (Awaiting Reviewer Approval)
- **Accuracy Claim**: Unverified in live conditions. Accuracy will be evaluated on the consented 160-segment free-speech corpus during CVD-2.
- **Verification**: 27 unit tests pass offline with zero network calls and 100% schema validation.