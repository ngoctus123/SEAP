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
from seap.audio.canonicalize import canonicalize_audio
from seap.voice.quality import analyze_audio_bytes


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


def cmd_run_phase(args: argparse.Namespace, store: AudioVerifyStore) -> None:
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

    # Save to local evidence store
    evidence_store_dir = _REPO_ROOT / "demo_app" / "evidence_store"
    evidence_store_dir.mkdir(parents=True, exist_ok=True)
    raw_hash = canon.provenance.canonical_sha256
    evidence_file = evidence_store_dir / f"{raw_hash}.raw"
    if not evidence_file.exists():
        evidence_file.write_bytes(canon.canonical_bytes)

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
        print("[*] Calling Groq Whisper Large-v3-Turbo...")
        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=10,
            reason="Human Lead CLI Audio Verify00 execution"
        )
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

    # Persist artifacts into audio_verify00
    run_info = store.store_phase_run(
        case_id=case_id,
        phase=phase,
        audio_bytes=audio_bytes,
        raw_provider_resp=raw_resp,
        qa_report=qa,
        provenance=canon.provenance,
        provider_round_trip_ms=round_trip_ms,
        provider=provider_label,
        filename=filename,
        evidence_store_ref=f"demo_app/evidence_store/{raw_hash}.raw",
        force=args.force
    )

    print(f"[OK] Run artifacts stored successfully:")
    print(f"     Run ID: {run_info['run_id']}")
    print(f"     Audio SHA-256: {run_info['audio_sha256']}")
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

    res = store.store_human_verbatim(
        case_id=case_id,
        phase=phase,
        transcript=transcript,
        reviewer_alias=reviewer,
        uncertain_spans=uncertain_spans,
        notes=args.notes.strip()
    )
    print(f"[OK] Stored human verbatim for {case_id} [{phase}]: \"{res['transcript']}\"")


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

    res = store.store_reviewer_feedback(
        case_id=case_id,
        reviewer_alias=reviewer,
        classification=classification,
        feedback_to_speaker=feedback,
        disputed_spans=disputed,
        notes=args.notes.strip()
    )
    print(f"[OK] Stored reviewer assessment for {case_id}: classification={res['overall_classification']}")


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
    print("SEAP Audio 2 Verification Wizard (VERIFY00B)")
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

        # Call run_phase
        ns = argparse.Namespace(
            case_id=case_id,
            phase="BEFORE",
            audio_file=audio_file,
            simulate=False,
            mock_text="",
            force=False
        )
        cmd_run_phase(ns, store)

    # Step 3: Human Verbatim for BEFORE
    before_human_path = case_dir / "before" / "human_verbatim.json"
    if not before_human_path.exists():
        print(f"\n--- Step 3: Enter Human Verbatim for BEFORE ---")
        transcript = input("What did the speaker actually say (verbatim heard)? ").strip()
        uncertain_note = input("Any uncertain span note (leave empty if none): ").strip()
        uncertain_spans = []
        if uncertain_note:
            uncertain_spans.append({
                "status": "UNCERTAIN",
                "human_note": uncertain_note
            })
        store.store_human_verbatim(
            case_id=case_id,
            phase="BEFORE",
            transcript=transcript,
            reviewer_alias="Human Lead",
            uncertain_spans=uncertain_spans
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

        ns = argparse.Namespace(
            case_id=case_id,
            phase="AFTER",
            audio_file=audio_file,
            simulate=False,
            mock_text="",
            force=False
        )
        cmd_run_phase(ns, store)

    # Step 6: Human Verbatim for AFTER
    after_human_path = case_dir / "after" / "human_verbatim.json"
    if not after_human_path.exists():
        print(f"\n--- Step 6: Enter Human Verbatim for AFTER ---")
        transcript = input("What did the speaker say in Take 02 (verbatim heard)? ").strip()
        uncertain_note = input("Any uncertain span note (leave empty if none): ").strip()
        uncertain_spans = []
        if uncertain_note:
            uncertain_spans.append({
                "status": "UNCERTAIN",
                "human_note": uncertain_note
            })
        store.store_human_verbatim(
            case_id=case_id,
            phase="AFTER",
            transcript=transcript,
            reviewer_alias="Human Lead",
            uncertain_spans=uncertain_spans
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
    p_run.add_argument("--phase", required=True, choices=["before", "after", "BEFORE", "AFTER"], help="BEFORE or AFTER")
    p_run.add_argument("--audio-file", required=True, help="Path to input audio file")
    p_run.add_argument("--simulate", action="store_true", help="Run in simulation mode without provider")
    p_run.add_argument("--mock-text", default="", help="Mock text for simulation")
    p_run.add_argument("--force", action="store_true", help="Force overwrite existing phase run")

    # enter-human
    p_human = subparsers.add_parser("enter-human", help="Record human verbatim transcript")
    p_human.add_argument("--case-id", required=True, help="e.g. CASE-002")
    p_human.add_argument("--phase", required=True, choices=["before", "after", "BEFORE", "AFTER"], help="BEFORE or AFTER")
    p_human.add_argument("--transcript", required=True, help="Verbatim human transcript")
    p_human.add_argument("--reviewer", default="Human Lead", help="Reviewer alias")
    p_human.add_argument("--uncertain-spans", default="", help="JSON array of uncertain spans")
    p_human.add_argument("--notes", default="", help="Review notes")

    # enter-feedback
    p_fb = subparsers.add_parser("enter-feedback", help="Record reviewer assessment & speaker feedback")
    p_fb.add_argument("--case-id", required=True, help="e.g. CASE-002")
    p_fb.add_argument("--classification", required=True, help="SPEAKER_ERROR, ASR_ERROR, BOTH_POSSIBLE, UNCERTAIN, NO_ERROR")
    p_fb.add_argument("--feedback", default="", help="Feedback given to speaker before Take 02")
    p_fb.add_argument("--reviewer", default="Human Lead", help="Reviewer alias")
    p_fb.add_argument("--disputed-spans", default="", help="JSON array of disputed spans")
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
