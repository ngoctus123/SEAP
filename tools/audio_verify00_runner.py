#!/usr/bin/env python3
"""SEAP Audio 2 Evidence Runner & Verification CLI (VERIFY00B).

Provides a single-command automated tool for the Human Lead to execute:
1. Initialize CASE-XXX with intended script and target spans.
2. Record/run BEFORE audio -> Auto-transcribe -> Auto-save all evidence artifacts.
3. Enter Human Verbatim transcript and UNCERTAIN spans.
4. Record Reviewer Assessment & Feedback to Speaker.
5. Record/run AFTER audio -> Auto-transcribe -> Auto-save all evidence artifacts.
6. Enter Human Verbatim transcript for TAKE-02.
7. Auto-generate paired BEFORE/AFTER comparison artifact.

Usage:
  python tools/audio_verify00_runner.py interactive
  python tools/audio_verify00_runner.py init-case --case-id CASE-002 --script "I am a student..."
  python tools/audio_verify00_runner.py run-phase --case-id CASE-002 --phase before --audio-file path/to/take01.wav
  python tools/audio_verify00_runner.py enter-human --case-id CASE-002 --phase before --transcript "I am student..."
  python tools/audio_verify00_runner.py enter-feedback --case-id CASE-002 --classification SPEAKER_ERROR --feedback "Speak 'a' clearly"
  python tools/audio_verify00_runner.py run-phase --case-id CASE-002 --phase after --audio-file path/to/take02.wav
  python tools/audio_verify00_runner.py enter-human --case-id CASE-002 --phase after --transcript "I am a student..."
  python tools/audio_verify00_runner.py compare --case-id CASE-002
"""

from __future__ import annotations

import os
import sys
import json
import time
import argparse
from pathlib import Path
from typing import Optional, List, Dict, Any

# Bootstrap repo paths
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "src"))
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from seap.voice.audio_verify_store import (
    AudioVerifyStore,
    ScientificClassification,
    VALID_CLASSIFICATIONS
)
from seap.voice.groq_adapter import GroqAdapter, GroqASRError
from seap.voice.contracts import LiveASRAuthorization
from seap.voice.provider_budget import ProviderCallBudget, PersistentProviderBudget
from seap.audio.canonicalize import canonicalize_audio
from seap.voice.quality import analyze_audio_bytes
import hashlib


def resolve_external_budget(args: argparse.Namespace) -> Optional[ProviderCallBudget]:
    """Resolve authoritative external provider call budget.

    Checks:
    1. args.budget_file (CLI argument)
    2. SEAP_LIVE_ASR_BUDGET_FILE (environment variable)

    Returns PersistentProviderBudget if file path is specified and valid, otherwise None.
    NEVER fabricates positive quota or defaults to positive budget.
    """
    budget_file = getattr(args, "budget_file", None)
    if not budget_file:
        budget_file = os.environ.get("SEAP_LIVE_ASR_BUDGET_FILE")

    if not budget_file:
        return None

    path = Path(budget_file)
    if not path.exists():
        return None

    return PersistentProviderBudget(path)


def resolve_api_key() -> str:
    """Resolve GROQ_API_KEY from environment or Windows User registry."""
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key and sys.platform.startswith("win"):
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Environment") as rkey:
                val, _ = winreg.QueryValueEx(rkey, "GROQ_API_KEY")
                if val:
                    key = str(val).strip()
        except Exception:
            pass
    return key


def cmd_init_case(args: argparse.Namespace, store: AudioVerifyStore) -> None:
    case_id = args.case_id.strip()
    script = args.script.strip()
    spans = [s.strip() for s in args.target_spans.split(",") if s.strip()] if args.target_spans else []
    speaker_group = args.speaker_group.strip() or "PILOT-LEAD"
    notes = args.notes.strip()

    case_dir = store.init_case(
        case_id=case_id,
        intended_script=script,
        target_spans=spans,
        speaker_group_id=speaker_group,
        notes=notes
    )
    print(f"[OK] Initialized case {case_id} at: {case_dir}")


def cmd_run_phase(args: argparse.Namespace, store: AudioVerifyStore, budget: Optional[ProviderCallBudget] = None) -> None:
    case_id = args.case_id.strip()
    phase = args.phase.strip().upper()
    audio_path = Path(args.audio_file)

    if not audio_path.exists():
        print(f"[ERROR] Audio file not found: {audio_path}", file=sys.stderr)
        sys.exit(1)

    audio_bytes = audio_path.read_bytes()
    filename = audio_path.name
    print(f"[*] Loaded {len(audio_bytes)} bytes from {audio_path.name}")

    # Canonicalize
    canon = canonicalize_audio(audio_bytes, filename=filename)
    if not canon.success:
        print(f"[ERROR] Canonicalization failed: {canon.error_message}", file=sys.stderr)
        sys.exit(1)

    # Audio QA
    qa = analyze_audio_bytes(canon.canonical_bytes, filename=filename)
    print(f"[*] Audio QA Status: {qa.quality_status} (SNR: {qa.estimated_snr_db} dB, RMS: {qa.rms_dbfs:.1f} dBFS)")
    if qa.quality_status == "REJECT":
        print(f"[WARN] Audio QA REJECT issues: {qa.issues}")

    # Save to local evidence store (P1-01: separate source and canonical bytes)
    evidence_store_dir = _REPO_ROOT / "demo_app" / "evidence_store"
    evidence_store_dir.mkdir(parents=True, exist_ok=True)

    source_hash = hashlib.sha256(audio_bytes).hexdigest()
    canon_hash = canon.provenance.canonical_sha256 if canon.provenance else hashlib.sha256(canon.canonical_bytes).hexdigest()

    source_file = evidence_store_dir / f"{source_hash}.raw"
    if not source_file.exists():
        source_file.write_bytes(audio_bytes)

    canon_file = evidence_store_dir / f"{canon_hash}.raw"
    if not canon_file.exists():
        canon_file.write_bytes(canon.canonical_bytes)

    source_store_ref = f"demo_app/evidence_store/{source_hash}.raw"
    canon_store_ref = f"demo_app/evidence_store/{canon_hash}.raw"

    # Call ASR
    api_key = resolve_api_key()
    if not api_key and not args.simulate:
        print("[ERROR] GROQ_API_KEY not configured in environment or registry. Use --simulate for fixture testing.", file=sys.stderr)
        sys.exit(1)

    if args.simulate:
        print("[*] Running in SIMULATION mode...")
        raw_resp = {
            "text": args.mock_text or "I am student today.",
            "language": "en",
            "duration": 5.0,
            "segments": [
                {
                    "id": 0,
                    "start": 0.0,
                    "end": 5.0,
                    "text": args.mock_text or "I am student today.",
                    "avg_logprob": -0.20,
                    "no_speech_prob": 0.01
                }
            ]
        }
        round_trip_ms = 150
        provider_label = "Simulation Fixture"
    else:
        # P0-01: Explicit user consent verification
        consent_granted = bool(getattr(args, "consent_live_cloud", False))
        if not consent_granted:
            print("[ERROR] UNAUTHORIZED: Live cloud ASR requires explicit user consent (--consent-live-cloud). Fail closed.", file=sys.stderr)
            sys.exit(1)

        # P0-01: Authoritative server policy verification
        server_policy_allowed = os.environ.get("SEAP_ENABLE_LIVE_ASR", "false").lower() in ("true", "1", "yes")
        if not server_policy_allowed:
            print("[ERROR] UNAUTHORIZED: Server policy disables live cloud ASR transport (SEAP_ENABLE_LIVE_ASR=false). Fail closed.", file=sys.stderr)
            sys.exit(1)

        # D-01: Authoritative external budget verification (no self-issuance)
        if budget is None:
            budget = resolve_external_budget(args)

        if budget is None:
            print("[ERROR] UNAUTHORIZED: No authoritative provider budget supplied (--budget-file or SEAP_LIVE_ASR_BUDGET_FILE). Self-issued budget is disallowed. Fail closed.", file=sys.stderr)
            sys.exit(1)

        reserved = budget.reserve_call()
        if not reserved:
            print("[ERROR] BUDGET_EXHAUSTED: Zero remaining provider transport calls in authoritative budget. Fail closed.", file=sys.stderr)
            sys.exit(1)

        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=budget.get_remaining(),
            reason="Explicit operator consent (--consent-live-cloud), SEAP_ENABLE_LIVE_ASR=true, and authoritative budget atomically reserved."
        )

        print("[*] Calling Groq Whisper Large-v3-Turbo...")
        adapter = GroqAdapter(api_key=api_key, authorization=auth)
        start_t = time.time()
        try:
            raw_resp = adapter.transcribe(canon.canonical_bytes, filename="canonical_audio.wav")
            round_trip_ms = int((time.time() - start_t) * 1000)
            provider_label = "Groq Cloud LPU (Whisper Large-v3-Turbo)"
        except GroqASRError as e:
            print(f"[ERROR] Groq API call failed: {e}", file=sys.stderr)
            sys.exit(1)

    print(f"[OK] ASR Response ({round_trip_ms} ms):")
    print(f"     Transcript: \"{raw_resp.get('text', '')}\"")

    # Persist artifacts into audio_verify00 (P1-01 & P1-03)
    try:
        run_info = store.store_phase_run(
            case_id=case_id,
            phase=phase,
            audio_bytes=audio_bytes,
            canonical_audio_bytes=canon.canonical_bytes,
            raw_provider_resp=raw_resp,
            qa_report=qa,
            provenance=canon.provenance,
            provider_round_trip_ms=round_trip_ms,
            provider=provider_label,
            filename=filename,
            source_audio_store_ref=source_store_ref,
            canonical_audio_store_ref=canon_store_ref,
            force=args.force
        )
    except FileExistsError as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        sys.exit(1)

    print(f"[OK] Run artifacts stored successfully:")
    print(f"     Run ID: {run_info['run_id']}")
    print(f"     Source Audio SHA-256: {run_info['source_audio_sha256']}")
    print(f"     Canonical Audio SHA-256: {run_info['canonical_audio_sha256']}")
    print(f"     Git HEAD: {run_info['git_head']} (dirty={run_info['git_dirty']})")
    print(f"     Word Probability Present: {run_info['word_probability_present']}")


def cmd_enter_human(args: argparse.Namespace, store: AudioVerifyStore) -> None:
    case_id = args.case_id.strip()
    phase = args.phase.strip().upper()
    transcript = args.transcript.strip()
    reviewer = args.reviewer.strip() or "Human Lead"

    uncertain_spans = []
    if args.uncertain_spans:
        try:
            uncertain_spans = json.loads(args.uncertain_spans)
        except Exception as e:
            print(f"[ERROR] Failed to parse uncertain_spans JSON: {e}", file=sys.stderr)
            sys.exit(1)

    unresolved_notes = []
    if getattr(args, "unresolved_notes", None):
        try:
            unresolved_notes = json.loads(args.unresolved_notes)
        except Exception as e:
            print(f"[ERROR] Failed to parse unresolved_notes JSON: {e}", file=sys.stderr)
            sys.exit(1)

    revision = getattr(args, "revision", None)
    try:
        res = store.store_human_verbatim(
            case_id=case_id,
            phase=phase,
            transcript=transcript,
            reviewer_alias=reviewer,
            uncertain_spans=uncertain_spans,
            unresolved_notes=unresolved_notes,
            notes=args.notes.strip(),
            revision=revision
        )
        print(f"[OK] Stored human verbatim for {case_id} [{phase}]: \"{res['transcript']}\"")
    except (ValueError, TypeError, FileExistsError) as e:
        print(f"[ERROR] Failed to store human verbatim: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_enter_feedback(args: argparse.Namespace, store: AudioVerifyStore) -> None:
    case_id = args.case_id.strip()
    reviewer = args.reviewer.strip() or "Human Lead"
    classification = args.classification.strip().upper()
    feedback = args.feedback.strip()

    disputed = []
    if args.disputed_spans:
        try:
            disputed = json.loads(args.disputed_spans)
        except Exception as e:
            print(f"[ERROR] Failed to parse disputed_spans JSON: {e}", file=sys.stderr)
            sys.exit(1)

    revision = getattr(args, "revision", None)
    try:
        res = store.store_reviewer_feedback(
            case_id=case_id,
            reviewer_alias=reviewer,
            classification=classification,
            feedback_to_speaker=feedback,
            disputed_spans=disputed,
            notes=args.notes.strip(),
            revision=revision
        )
        print(f"[OK] Stored reviewer assessment for {case_id}: classification={res['overall_classification']}")
    except (ValueError, TypeError, FileExistsError) as e:
        print(f"[ERROR] Failed to store reviewer assessment: {e}", file=sys.stderr)
        sys.exit(1)


def cmd_compare(args: argparse.Namespace, store: AudioVerifyStore) -> None:
    case_id = args.case_id.strip()
    comp = store.build_comparison(case_id=case_id, notes=args.notes.strip())
    print(f"[OK] Generated before_after_comparison.json for {case_id}:")
    print(f"     Before Run: {comp['before_run_id']}")
    print(f"     After Run:  {comp['after_run_id']}")
    print(f"     Before Human: \"{comp['before_human_verbatim']}\"")
    print(f"     Before ASR:   \"{comp['before_asr']}\"")
    print(f"     After Human:  \"{comp['after_human_verbatim']}\"")
    print(f"     After ASR:    \"{comp['after_asr']}\"")
    print(f"     Target Outcomes: {json.dumps(comp['target_span_outcomes'], indent=2)}")


def cmd_interactive(store: AudioVerifyStore) -> None:
    """Guided step-by-step interactive wizard for Human Lead."""
    print("=" * 70)
    print("SEAP Audio 2 Verification Wizard (VERIFY00C)")
    print("=" * 70)

    # Step 1: Case ID
    default_case = "CASE-002"
    case_input = input(f"Enter Case ID [{default_case}]: ").strip()
    case_id = case_input or default_case

    case_dir = store.get_case_dir(case_id)
    if not case_dir.exists():
        print(f"\n--- Initializing New Case: {case_id} ---")
        script = input("Enter Intended Script: ").strip()
        spans_raw = input("Enter Target Spans (comma-separated, e.g. 'I am a student, technology'): ").strip()
        spans = [s.strip() for s in spans_raw.split(",") if s.strip()]
        store.init_case(case_id=case_id, intended_script=script, target_spans=spans)
        print(f"[OK] Case {case_id} created.")
    else:
        print(f"[INFO] Using existing case {case_id}")

    # Step 2: BEFORE Phase
    before_run_path = case_dir / "before" / "run.json"
    if not before_run_path.exists():
        print(f"\n--- Step 2: Run BEFORE Phase (Take 01) ---")
        audio_file = input("Enter path to BEFORE audio file (.wav/.raw/.webm): ").strip()
        while not os.path.exists(audio_file):
            audio_file = input("File not found! Please enter valid path: ").strip()

        consent_ans = input("Grant explicit consent for live cloud ASR transport? (yes/no) [no]: ").strip().lower()
        consent_granted = consent_ans in ("yes", "y")

        ns = argparse.Namespace(
            case_id=case_id,
            phase="BEFORE",
            audio_file=audio_file,
            simulate=False,
            mock_text="",
            consent_live_cloud=consent_granted,
            budget_file=os.environ.get("SEAP_LIVE_ASR_BUDGET_FILE"),
            force=False
        )
        cmd_run_phase(ns, store)

    # Step 3: Human Verbatim for BEFORE
    before_human_path = case_dir / "before" / "human_verbatim.json"
    if not before_human_path.exists():
        print(f"\n--- Step 3: Enter Human Verbatim for BEFORE ---")
        transcript = input("What did the speaker actually say (verbatim heard)? ").strip()
        uncertain_ans = input("Any uncertain/ambiguous acoustic spans heard? (yes/no) [no]: ").strip().lower()
        uncertain_spans = []
        unresolved_notes = []
        if uncertain_ans in ("yes", "y"):
            knows_time = input("Do you know the exact start and end timestamps in seconds? (yes/no) [no]: ").strip().lower() in ("yes", "y")
            if knows_time:
                try:
                    s_sec = float(input("Enter start timestamp in seconds (e.g. 14.5): ").strip())
                    e_sec = float(input("Enter end timestamp in seconds (e.g. 16.0): ").strip())
                    note = input("Enter description of uncertainty: ").strip()
                    uncertain_spans.append({
                        "status": "UNCERTAIN",
                        "start_sec": s_sec,
                        "end_sec": e_sec,
                        "human_note": note
                    })
                except ValueError as ve:
                    print(f"[WARN] Invalid timestamp ({ve}); storing as unresolved note.")
                    note = input("Enter description of uncertainty: ").strip()
                    if note:
                        unresolved_notes.append({"note": note, "source": "HUMAN_OBSERVATION"})
            else:
                note = input("Enter human observation note describing the unclear audio: ").strip()
                if note:
                    unresolved_notes.append({"note": note, "source": "HUMAN_OBSERVATION"})

        store.store_human_verbatim(
            case_id=case_id,
            phase="BEFORE",
            transcript=transcript,
            reviewer_alias="Human Lead",
            uncertain_spans=uncertain_spans,
            unresolved_notes=unresolved_notes
        )
        print("[OK] BEFORE human verbatim saved.")

    # Step 4: Feedback & Classification
    feedback_path = case_dir / "feedback" / "reviewer_assessment.json"
    if not feedback_path.exists():
        print(f"\n--- Step 4: Reviewer Assessment & Feedback ---")
        print(f"Available classifications: {', '.join(sorted(VALID_CLASSIFICATIONS))}")
        cls_input = input("Classification [SPEAKER_ERROR]: ").strip().upper() or "SPEAKER_ERROR"
        feedback = input("Feedback given to speaker before Take 02: ").strip()
        store.store_reviewer_feedback(
            case_id=case_id,
            reviewer_alias="Human Lead",
            classification=cls_input,
            feedback_to_speaker=feedback
        )
        print("[OK] Reviewer assessment saved.")

    # Step 5: AFTER Phase
    after_run_path = case_dir / "after" / "run.json"
    if not after_run_path.exists():
        print(f"\n--- Step 5: Run AFTER Phase (Take 02) ---")
        audio_file = input("Enter path to AFTER audio file (.wav/.raw/.webm): ").strip()
        while not os.path.exists(audio_file):
            audio_file = input("File not found! Please enter valid path: ").strip()

        consent_ans = input("Grant explicit consent for live cloud ASR transport? (yes/no) [no]: ").strip().lower()
        consent_granted = consent_ans in ("yes", "y")

        ns = argparse.Namespace(
            case_id=case_id,
            phase="AFTER",
            audio_file=audio_file,
            simulate=False,
            mock_text="",
            consent_live_cloud=consent_granted,
            budget_file=os.environ.get("SEAP_LIVE_ASR_BUDGET_FILE"),
            force=False
        )
        cmd_run_phase(ns, store)

    # Step 6: Human Verbatim for AFTER
    after_human_path = case_dir / "after" / "human_verbatim.json"
    if not after_human_path.exists():
        print(f"\n--- Step 6: Enter Human Verbatim for AFTER ---")
        transcript = input("What did the speaker say in Take 02 (verbatim heard)? ").strip()
        uncertain_ans = input("Any uncertain/ambiguous acoustic spans heard? (yes/no) [no]: ").strip().lower()
        uncertain_spans = []
        unresolved_notes = []
        if uncertain_ans in ("yes", "y"):
            knows_time = input("Do you know the exact start and end timestamps in seconds? (yes/no) [no]: ").strip().lower() in ("yes", "y")
            if knows_time:
                try:
                    s_sec = float(input("Enter start timestamp in seconds (e.g. 14.5): ").strip())
                    e_sec = float(input("Enter end timestamp in seconds (e.g. 16.0): ").strip())
                    note = input("Enter description of uncertainty: ").strip()
                    uncertain_spans.append({
                        "status": "UNCERTAIN",
                        "start_sec": s_sec,
                        "end_sec": e_sec,
                        "human_note": note
                    })
                except ValueError as ve:
                    print(f"[WARN] Invalid timestamp ({ve}); storing as unresolved note.")
                    note = input("Enter description of uncertainty: ").strip()
                    if note:
                        unresolved_notes.append({"note": note, "source": "HUMAN_OBSERVATION"})
            else:
                note = input("Enter human observation note describing the unclear audio: ").strip()
                if note:
                    unresolved_notes.append({"note": note, "source": "HUMAN_OBSERVATION"})

        store.store_human_verbatim(
            case_id=case_id,
            phase="AFTER",
            transcript=transcript,
            reviewer_alias="Human Lead",
            uncertain_spans=uncertain_spans,
            unresolved_notes=unresolved_notes
        )
        print("[OK] AFTER human verbatim saved.")

    # Step 7: Build Comparison
    print(f"\n--- Step 7: Building Comparison ---")
    comp = store.build_comparison(case_id=case_id)
    print("[OK] Paired BEFORE/AFTER comparison completed successfully!")
    print(f"Artifact location: {case_dir / 'comparison' / 'before_after_comparison.json'}")
    print("=" * 70)


def main() -> None:
    parser = argparse.ArgumentParser(description="SEAP Audio Verify00 CLI & Wizard")
    subparsers = parser.add_subparsers(dest="command")

    # init-case
    p_init = subparsers.add_parser("init-case", help="Initialize a new test case")
    p_init.add_argument("--case-id", required=True, help="e.g. CASE-002")
    p_init.add_argument("--script", required=True, help="Intended speech script")
    p_init.add_argument("--target-spans", default="", help="Comma-separated target spans")
    p_init.add_argument("--speaker-group", default="PILOT-LEAD", help="Speaker group id")
    p_init.add_argument("--notes", default="", help="Case notes")

    # run-phase
    p_run = subparsers.add_parser("run-phase", help="Run ASR for a phase and store evidence")
    p_run.add_argument("--case-id", required=True, help="e.g. CASE-002")
    p_run.add_argument("--phase", required=True, help="BEFORE, AFTER, or retake like BEFORE-R2")
    p_run.add_argument("--audio-file", required=True, help="Path to input audio file")
    p_run.add_argument("--simulate", action="store_true", help="Run in simulation mode without provider")
    p_run.add_argument("--mock-text", default="", help="Mock text for simulation")
    p_run.add_argument("--consent-live-cloud", action="store_true", default=False, help="Explicit user consent for live cloud ASR transport")
    p_run.add_argument("--budget-file", default=None, help="Path to authoritative persistent budget state file")
    p_run.add_argument("--force", action="store_true", help="Deprecated; evidence is append-only and immutable")

    # enter-human
    p_human = subparsers.add_parser("enter-human", help="Record human verbatim transcript")
    p_human.add_argument("--case-id", required=True, help="e.g. CASE-002")
    p_human.add_argument("--phase", required=True, help="BEFORE, AFTER, or retake like BEFORE-R2")
    p_human.add_argument("--transcript", required=True, help="Verbatim human transcript")
    p_human.add_argument("--reviewer", default="Human Lead", help="Reviewer alias")
    p_human.add_argument("--uncertain-spans", default="", help="JSON array of uncertain spans with start_sec and end_sec")
    p_human.add_argument("--unresolved-notes", default="", help="JSON array of unresolved notes without timestamps")
    p_human.add_argument("--revision", type=int, default=None, help="Revision number for append-only revision (e.g. 2 for human_verbatim-r2.json)")
    p_human.add_argument("--notes", default="", help="Review notes")

    # enter-feedback
    p_fb = subparsers.add_parser("enter-feedback", help="Record reviewer assessment & speaker feedback")
    p_fb.add_argument("--case-id", required=True, help="e.g. CASE-002")
    p_fb.add_argument("--classification", required=True, help="SPEAKER_ERROR, ASR_ERROR, BOTH_POSSIBLE, UNCERTAIN, NO_ERROR")
    p_fb.add_argument("--feedback", default="", help="Feedback given to speaker before Take 02")
    p_fb.add_argument("--reviewer", default="Human Lead", help="Reviewer alias")
    p_fb.add_argument("--disputed-spans", default="", help="JSON array of disputed spans")
    p_fb.add_argument("--revision", type=int, default=None, help="Revision number for append-only revision (e.g. 2 for reviewer_assessment-r2.json)")
    p_fb.add_argument("--notes", default="", help="Assessment notes")

    # compare
    p_comp = subparsers.add_parser("compare", help="Build before_after_comparison.json")
    p_comp.add_argument("--case-id", required=True, help="e.g. CASE-002")
    p_comp.add_argument("--notes", default="", help="Comparison notes")

    # interactive
    subparsers.add_parser("interactive", help="Guided interactive wizard")

    args = parser.parse_args()
    store = AudioVerifyStore()

    if args.command == "init-case":
        cmd_init_case(args, store)
    elif args.command == "run-phase":
        cmd_run_phase(args, store)
    elif args.command == "enter-human":
        cmd_enter_human(args, store)
    elif args.command == "enter-feedback":
        cmd_enter_feedback(args, store)
    elif args.command == "compare":
        cmd_compare(args, store)
    elif args.command == "interactive":
        cmd_interactive(store)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
