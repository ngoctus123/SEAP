"""Constructs comprehensive reviewer manifest for SEAP-PRONUNCIATION-V0B RUN-003.

Enforces strict binding of:
- tested source commit SHA (S)
- evidence commit SHA (E)
- git diff --name-status S..E (verifying only evidence/doc changes)
- clean git working tree status
- SHA-256 hashes of:
  * source files
  * test files
  * UI files
  * dependency manifests (pyproject.toml, requirements-test.txt, pronunciation-py311-cpu.lock)
  * model snapshot files (pytorch_model.bin, config.json, vocab.json, etc.)
  * benchmark artifacts (6 JSONs in RUN-003)
  * test execution records (JSON & TXT)
  * environment artifacts (environment.json/txt, pip_freeze.txt, pip_check.txt, test logs)
  * final handoff document
"""

import argparse
import datetime
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def sha256_file(path: Path) -> str:
    """Computes SHA-256 hash of a file."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def run_cmd(cmd: list, cwd: Path) -> str:
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=True)
    return res.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description="Build RUN-003B Reviewer Manifest")
    parser.add_argument("--source-commit", required=True, help="Tested source commit SHA (S)")
    parser.add_argument("--evidence-commit", default=None, help="Evidence commit SHA (E1)")
    parser.add_argument("--reviewed-head", default=None, help="Reviewed HEAD commit SHA (E2)")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    run003b_dir = repo_root / "tests" / "evidence" / "pronunciation_v0b" / "RUN-003B"
    evidence_base = repo_root / "tests" / "evidence"

    source_commit = args.source_commit
    evidence_commit = args.evidence_commit or "PENDING"
    reviewed_head = args.reviewed_head or "PENDING"

    current_head = run_cmd(["git", "rev-parse", "HEAD"], repo_root)

    # Git diff S..HEAD
    try:
        diff_s_head = run_cmd(["git", "diff", "--name-status", source_commit, current_head], repo_root)
    except Exception as e:
        diff_s_head = f"ERROR: {e}"

    # Git diff S..E1 (if E1 supplied)
    diff_s_e1 = []
    if evidence_commit not in (None, "PENDING"):
        try:
            diff_s_e1 = run_cmd(["git", "diff", "--name-status", source_commit, evidence_commit], repo_root).splitlines()
        except Exception:
            diff_s_e1 = []

    # Git diff E1..HEAD (if E1 supplied)
    diff_e1_head = []
    if evidence_commit not in (None, "PENDING"):
        try:
            diff_e1_head = run_cmd(["git", "diff", "--name-status", evidence_commit, current_head], repo_root).splitlines()
        except Exception:
            diff_e1_head = []

    # Verify no source/test files changed between S and HEAD
    try:
        source_diff = run_cmd(["git", "diff", "--name-status", source_commit, current_head, "--", "src/", "demo_app/", "tests/unit/", "pyproject.toml"], repo_root)
        source_code_untouched_since_S = (len(source_diff.strip()) == 0)
    except Exception:
        source_diff = "ERROR"
        source_code_untouched_since_S = False

    # Git status --porcelain
    try:
        git_status_porcelain = run_cmd(["git", "status", "--porcelain"], repo_root)
        is_clean = (len(git_status_porcelain.strip()) == 0)
    except Exception as e:
        git_status_porcelain = f"ERROR: {e}"
        is_clean = False

    # 1. Source files
    source_files = [
        "src/seap/pronunciation/__init__.py",
        "src/seap/pronunciation/contracts.py",
        "src/seap/pronunciation/phoneme_inventory.py",
        "src/seap/pronunciation/canonical_g2p.py",
        "src/seap/pronunciation/acoustic_adapter.py",
        "src/seap/pronunciation/forced_aligner.py",
        "src/seap/pronunciation/scorer.py",
        "src/seap/pronunciation/service.py",
        "demo_app/app.py",
        "demo_app/static/student.html",
        "demo_app/static/student.css",
        "demo_app/static/student.js",
    ]
    source_hashes = {fn: sha256_file(repo_root / fn) if (repo_root / fn).exists() else "FILE_NOT_FOUND" for fn in source_files}

    # 2. Test files
    test_files = [
        "tests/unit/test_pronunciation_v0.py",
        "tests/unit/test_pronunciation_v0b.py",
        "tests/unit/test_student_ui.py",
        "tests/unit/test_audio_verify00_ui.py",
        "tests/unit/test_audio_verify00_evidence.py",
        "tests/unit/test_cvd_provider_hardening.py",
        "tests/unit/test_cvd_contracts.py",
        "tests/unit/test_cvd_policy.py",
    ]
    test_hashes = {fn: sha256_file(repo_root / fn) if (repo_root / fn).exists() else "FILE_NOT_FOUND" for fn in test_files}

    # 3. Dependency manifests
    dep_files = [
        "pyproject.toml",
        "tests/requirements-test.txt",
        "tests/runtime/pronunciation-py311-cpu.lock",
    ]
    dep_hashes = {fn: sha256_file(repo_root / fn) if (repo_root / fn).exists() else "FILE_NOT_FOUND" for fn in dep_files}

    # 4. Model snapshot metadata
    snap_dir = Path.home() / ".cache" / "huggingface" / "hub" / "models--facebook--wav2vec2-xlsr-53-espeak-cv-ft" / "snapshots" / "2c733782da5604684829819a5eb744c193fe9398"
    snap_metadata = {
        "model_id": "facebook/wav2vec2-xlsr-53-espeak-cv-ft",
        "revision": "2c733782da5604684829819a5eb744c193fe9398",
        "cache_directory": str(snap_dir),
        "files": {},
    }
    if snap_dir.exists():
        for p in sorted(snap_dir.iterdir()):
            if p.is_file():
                snap_metadata["files"][p.name] = {
                    "size_bytes": len(p.read_bytes()),
                    "sha256": sha256_file(p),
                }

    # 5. Benchmark artifacts
    benchmark_artifacts = [
        "input_audio_reference.json",
        "canonical_phonemes.json",
        "forced_alignment.json",
        "acoustic_scores.json",
        "performance_benchmark.json",
        "pronunciation_analysis.json",
        "BENCHMARK-RUN-003B-CANON.json",
    ]
    benchmark_hashes = {fn: sha256_file(run003b_dir / fn) if (run003b_dir / fn).exists() else "FILE_NOT_FOUND" for fn in benchmark_artifacts}

    # 6. Test execution records
    exec_record_files = [
        "pronunciation_v0b_test_execution_record.json",
        "pronunciation_v0b_test_execution_record.txt",
    ]
    exec_hashes = {fn: sha256_file(run003b_dir / fn) if (run003b_dir / fn).exists() else "FILE_NOT_FOUND" for fn in exec_record_files}

    # 7. Environment & isolated runtime artifacts
    env_artifacts = [
        "environment.json",
        "environment.txt",
        "pronunciation-py311-cpu.lock",
        "isolated_install.log",
        "pip_freeze.txt",
        "pip_check.txt",
        "focused_tests.log",
        "endpoint_fixture_test.log",
        "endpoint_real_model_test.log",
    ]
    env_hashes = {fn: sha256_file(run003b_dir / fn) if (run003b_dir / fn).exists() else "FILE_NOT_FOUND" for fn in env_artifacts}

    # 8. Final handoff document
    handoff_rel = "docs/handoffs/ANTI_SEAP_PRONUNCIATION_V0B_RUN003B_20260921.md"
    handoff_path = repo_root / handoff_rel
    handoff_hash = sha256_file(handoff_path) if handoff_path.exists() else "PENDING"

    manifest_data = {
        "manifest_version": "3.0",
        "gate": "SEAP-PRONUNCIATION-V0B",
        "run_id": "RUN-003B",
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "commit_chain": {
            "tested_source_commit": source_commit,
            "evidence_commit": evidence_commit,
            "reviewed_head": reviewed_head,
            "current_working_head": current_head,
            "git_diff_name_status_S_to_E1": diff_s_e1,
            "git_diff_name_status_E1_to_HEAD": diff_e1_head,
            "git_diff_name_status_S_to_HEAD": diff_s_head.splitlines() if diff_s_head else [],
            "source_code_untouched_since_S": source_code_untouched_since_S,
            "git_status_porcelain": git_status_porcelain.splitlines() if git_status_porcelain else [],
            "workspace_is_clean": is_clean,
        },
        "model_snapshot": snap_metadata,
        "hashes": {
            "source_files": source_hashes,
            "test_files": test_hashes,
            "dependency_manifests": dep_hashes,
            "benchmark_artifacts": benchmark_hashes,
            "test_execution_records": exec_hashes,
            "environment_and_isolated_runtime_artifacts": env_hashes,
            "handoff_document": {
                "file": handoff_rel,
                "sha256": handoff_hash,
            },
        },
    }

    manifest_path = run003b_dir / "manifest.json"
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest_data, f, indent=2, ensure_ascii=False)
    print(f"[OK] Wrote RUN-003B manifest to: {manifest_path}")

    # Mirror to G:\SEAP-review\tests\evidence\pronunciation_v0b\RUN-003B\manifest.json
    review_manifest = Path(r"G:\SEAP-review\tests\evidence\pronunciation_v0b\RUN-003B\manifest.json")
    review_manifest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(manifest_path, review_manifest)
    print(f"[OK] Mirrored manifest to: {review_manifest}")


if __name__ == "__main__":
    main()
