"""Tests for Phase 7 verifier tooling and Verifier v2 improvements (V1-V7)."""

import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_v1_frozen_verifier_exists_and_run_verifier_supports_v1(tmp_path):
    from evaluation.legacy.verification_v1 import verify_soap_claims as v1_verify
    from evaluation.run_verifier_eval import run_verifier_evaluation

    v1_path = REPO_ROOT / "evaluation" / "legacy" / "verification_v1.py"
    assert v1_path.exists()
    first_line = v1_path.read_text(encoding="utf-8").splitlines()[0]
    assert first_line == "# Frozen copy of the verifier before Phase 7. Used only by evaluation scripts. Do not edit."
    assert callable(v1_verify)

    sample = REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"
    out = tmp_path / "verifier_v1_dev.json"
    res = run_verifier_evaluation(sample, variant="v1", output_path=out, split="dev")
    assert res["variant"] == "v1"
    assert out.exists()
