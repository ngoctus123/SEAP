"""SEAP Contextual Voice Decision (CVD) - CLI Evaluation Tool.

Usage:
    python tools/cvd/cli.py --audio sample.wav --lang en --output result.json
    python tools/cvd/cli.py --audio sample.wav --lang vi --glossary "sương mù,thời tiết"
"""

import argparse
import json
import sys
import os
import tempfile
import math

from seap.voice.contracts import CVDInput, LiveASRAuthorization
from seap.voice.groq_adapter import GroqAdapter
from seap.voice.runner import CVDRunner
from seap.voice.provider_budget import ProviderCallBudget


def validate_cli_consent_manifest(consent_data: object) -> bool:
    """Strict schema validation for CLI live-ASR consent manifest.
    
    Rules:
    - Must be a non-empty dictionary.
    - 'consent' must be strict boolean True (data.get('consent') is True).
    - 'scope' must be strictly 'live_asr' (data.get('scope') == 'live_asr').
    
    Rejects: empty dict, arbitrary JSON, string 'true', integer 1, false, or other scopes.
    """
    if not isinstance(consent_data, dict) or not consent_data:
        return False
    if consent_data.get("consent") is not True:
        return False
    if consent_data.get("scope") != "live_asr":
        return False
    return True


def is_same_file(p1: str, p2: str) -> bool:
    if not p1 or not p2:
        return False
    norm1 = os.path.normcase(os.path.realpath(os.path.abspath(p1)))
    norm2 = os.path.normcase(os.path.realpath(os.path.abspath(p2)))
    if norm1 == norm2:
        return True
    try:
        if os.path.exists(p1) and os.path.exists(p2):
            return os.path.samefile(p1, p2)
    except (OSError, ValueError):
        pass
    return False


def main():
    parser = argparse.ArgumentParser(description="SEAP Contextual Voice Decision (CVD) CLI")
    parser.add_argument("--audio", required=True, help="Path to input audio file (16-bit PCM WAV)")
    parser.add_argument("--lang", default="auto", help="Language code (e.g. 'en', 'vi', 'auto')")
    parser.add_argument("--prompt", default=None, help="Initial prompt context")
    parser.add_argument("--glossary", default="", help="Comma-separated glossary terms")
    parser.add_argument("--mock-fixture", default=None, help="Path to offline JSON fixture (enforces simulation mode)")
    parser.add_argument("--output", default=None, help="Path to output JSON file")
    parser.add_argument("--force", action="store_true", help="Overwrite existing output file")
    parser.add_argument("--live", action="store_true", help="Enable live transcription")
    parser.add_argument("--consent", default=None, help="Path to explicit live-ASR consent manifest")
    parser.add_argument("--budget", type=float, default=None, help="Session request or audio-seconds budget")

    args = parser.parse_args()

    audio_abs = os.path.abspath(args.audio)
    if not os.path.isfile(audio_abs):
        print(f"Error: Audio file not found: {args.audio}", file=sys.stderr)
        sys.exit(1)

    # Output preservation guard: output cannot be the audio or mock fixture file!
    if args.output:
        if is_same_file(args.output, args.audio):
            print("Error: Output path cannot overwrite the input audio file!", file=sys.stderr)
            sys.exit(1)
        if args.mock_fixture and is_same_file(args.output, args.mock_fixture):
            print("Error: Output path cannot overwrite the fixture file!", file=sys.stderr)
            sys.exit(1)
        out_abs = os.path.abspath(args.output)
        if os.path.exists(out_abs) and not args.force:
            print(f"Error: Output file already exists: {args.output}. Use --force to overwrite.", file=sys.stderr)
            sys.exit(1)

    # Live network guard: require --live or --mock-fixture
    if not args.mock_fixture and not args.live:
        print("Error: Live transcription requires explicit --live flag or an offline --mock-fixture.", file=sys.stderr)
        sys.exit(2)

    session_budget_calls = None
    live_auth = False

    # Consent & Budget guard for live mode (P1-03)
    if args.live:
        if not args.consent or not args.budget:
            print("Error: --live requires explicit --consent manifest and session --budget manifest.", file=sys.stderr)
            sys.exit(2)

        # 1. Validate Consent Manifest
        consent_path = os.path.abspath(args.consent)
        if not os.path.isfile(consent_path):
            print(f"Error: Consent manifest file not found: {args.consent}", file=sys.stderr)
            sys.exit(2)

        try:
            with open(consent_path, "r", encoding="utf-8") as f:
                consent_data = json.load(f)
        except Exception as e:
            print(f"Error: Failed to parse consent manifest: {e}", file=sys.stderr)
            sys.exit(2)

        if not validate_cli_consent_manifest(consent_data):
            print("Error: Invalid consent manifest. Requires JSON object with strictly {'consent': true, 'scope': 'live_asr'}.", file=sys.stderr)
            sys.exit(2)

        # 2. Validate Budget
        try:
            b_val = float(args.budget)
            if math.isnan(b_val) or math.isinf(b_val) or b_val <= 0:
                print(f"Error: Budget must be a finite positive number, got {args.budget}", file=sys.stderr)
                sys.exit(2)
            session_budget_calls = int(b_val)
            if session_budget_calls <= 0:
                print(f"Error: Budget call count must be >= 1, got {session_budget_calls}", file=sys.stderr)
                sys.exit(2)
        except (ValueError, TypeError):
            print(f"Error: Invalid budget format: {args.budget}", file=sys.stderr)
            sys.exit(2)

        live_auth = True

    glossary = [g.strip() for g in args.glossary.split(",") if g.strip()]

    fixtures = None
    offline_mode = False
    if args.mock_fixture:
        fixture_path = os.path.abspath(args.mock_fixture)
        if not os.path.isfile(fixture_path):
            print(f"Error: Mock fixture file not found: {args.mock_fixture}", file=sys.stderr)
            sys.exit(1)
        with open(fixture_path, "r", encoding="utf-8") as f:
            fixtures = json.load(f)
        offline_mode = True  # Guarantee simulation mode, network blocked

    session_budget = None
    if offline_mode:
        auth = None
    elif live_auth:
        session_budget = ProviderCallBudget(initial_budget=session_budget_calls)
        auth = LiveASRAuthorization(
            consent_granted=True,
            provider_allowed=True,
            budget_reserved=True,
            budget_remaining=session_budget_calls,
            reason="CLI user explicit authorization with budget"
        )
    else:
        auth = None

    adapter = GroqAdapter(offline_mode=offline_mode, fixture_responses=fixtures, authorization=auth, budget=session_budget)
    runner = CVDRunner(adapter=adapter)

    # Determine shadow mode: default True (live transcription defaults to shadow mode)
    is_shadow = True

    cvd_input = CVDInput(
        utterance_id=os.path.splitext(os.path.basename(args.audio))[0],
        audio_path=args.audio,
        language=args.lang,
        prompt_context=args.prompt,
        glossary=glossary,
        is_shadow=is_shadow,
        session_budget_calls=session_budget_calls
    )

    result = runner.process(cvd_input)
    res_dict = result.to_dict()

    # Wrap in versioned container matching schema
    wrapped = {
        "version": "1.0.0",
        "cvd_result": res_dict
    }

    print(json.dumps(wrapped, indent=2, ensure_ascii=False))

    if args.output:
        out_abs = os.path.abspath(args.output)
        # Atomic write: write to temp file then replace
        out_dir = os.path.dirname(out_abs) or "."
        os.makedirs(out_dir, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=out_dir, delete=False, encoding="utf-8") as tf:
            json.dump(wrapped, tf, indent=2, ensure_ascii=False)
            temp_path = tf.name
        os.replace(temp_path, out_abs)
        print(f"\nResult saved safely to {args.output}")

    if result.pipeline_status.value in ("FAILED", "REJECTED_AUDIO"):
        sys.exit(2)
    elif result.pipeline_status.value == "DEGRADED":
        sys.exit(3)
    sys.exit(0)


if __name__ == "__main__":
    main()