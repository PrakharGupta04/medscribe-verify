"""
Offline tests for the Phase 3 evaluation harness (T3).
Does NOT import any LIVE evaluation scripts (run_extraction_eval, run_ablation, run_llm_judge_eval).
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_loader_rejects_duplicate_ids_and_missing_fields(tmp_path):
    from evaluation.loader import load_transcripts

    dup_file = tmp_path / "dup.jsonl"
    rec = {
        "id": "rec-1",
        "language": "en",
        "transcript": "Doctor: Hi. Patient: Fever.",
        "gold": {
            "symptoms": ["Fever"],
            "medications": [],
            "allergies": [],
            "negative_findings": [],
            "diagnoses": [],
            "plan": [],
        },
        "gold_soap": {
            "subjective": "Fever.",
            "objective": "Not documented.",
            "assessment": "Not explicitly documented.",
            "plan": "Not documented.",
        },
    }
    dup_file.write_text(json.dumps(rec) + "\n" + json.dumps(rec) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        load_transcripts(dup_file)

    missing_file = tmp_path / "missing.jsonl"
    bad_rec = {"id": "rec-2", "language": "en"}
    missing_file.write_text(json.dumps(bad_rec) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Missing"):
        load_transcripts(missing_file)


def test_sample_transcripts_loads_3_synthetic_examples():
    from evaluation.loader import load_transcripts

    sample_path = REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"
    records = load_transcripts(sample_path)
    assert len(records) == 3
    assert {r["language"] for r in records} == {"en", "hi", "hinglish"}
    assert all(r.get("synthetic") is True for r in records)


def test_metrics_normalize_prf1_and_rates():
    from evaluation.metrics import (
        normalize_term,
        prf1,
        micro_prf1,
        detection_rate,
        false_positive_rate,
        role_accuracy,
    )

    assert normalize_term("  Paracetamol  500mg! ") == "paracetamol 500mg"

    res = prf1({"Fever", "Headache"}, {"fever", "Cough"})
    assert res["tp"] == 1
    assert res["fp"] == 1
    assert res["fn"] == 1
    assert res["precision"] == pytest.approx(0.5)
    assert res["recall"] == pytest.approx(0.5)
    assert res["f1"] == pytest.approx(0.5)

    micro = micro_prf1([
        ({"a", "b"}, {"a"}),
        ({"c"}, {"c", "d"}),
    ])
    # tp=2, fp=1, fn=1 -> P=2/3, R=2/3, F1=2/3
    assert micro["tp"] == 2
    assert micro["fp"] == 1
    assert micro["fn"] == 1
    assert micro["f1"] == pytest.approx(2 / 3, abs=1e-4)

    assert detection_rate(3, 4) == pytest.approx(0.75)
    assert detection_rate(0, 0) == 0.0
    assert false_positive_rate(1, 5) == pytest.approx(0.2)
    assert false_positive_rate(0, 0) == 0.0
    assert role_accuracy(["doctor", "patient", "doctor"], ["doctor", "unknown", "doctor"]) == pytest.approx(2 / 3, abs=1e-4)


def test_rttm_parser_and_der_known_answer():
    from evaluation.metrics import parse_rttm, compute_der

    ref_rttm = (
        "SPEAKER conv1 1 0.00 2.00 <NA> <NA> SPK_A <NA> <NA>\n"
        "SPEAKER conv1 1 2.00 2.00 <NA> <NA> SPK_B <NA> <NA>\n"
    )
    hyp_rttm = (
        "SPEAKER conv1 1 0.00 1.50 <NA> <NA> S1 <NA> <NA>\n"
        "SPEAKER conv1 1 2.00 1.00 <NA> <NA> S2 <NA> <NA>\n"
        "SPEAKER conv1 1 3.00 1.00 <NA> <NA> S1 <NA> <NA>\n"
        "SPEAKER conv1 1 4.00 0.50 <NA> <NA> S2 <NA> <NA>\n"
    )
    # Total ref speech = 4.0s (400 frames of 10ms)
    # 0.0-1.5: S1->SPK_A match (1.5s)
    # 1.5-2.0: no hyp -> 0.5s miss (50 frames)
    # 2.0-3.0: S2->SPK_B match (1.0s)
    # 3.0-4.0: S1 active when SPK_B speaks -> 1.0s confusion (100 frames)
    # 4.0-4.5: S2 active when no ref speaks -> 0.5s false_alarm (50 frames)
    # Expected: miss=0.5/4.0=0.125, false_alarm=0.5/4.0=0.125, confusion=1.0/4.0=0.25, der=0.5
    ref_turns = parse_rttm(ref_rttm)
    hyp_turns = parse_rttm(hyp_rttm)
    assert len(ref_turns) == 2
    assert len(hyp_turns) == 4

    der = compute_der(ref_turns, hyp_turns)
    assert der["miss"] == pytest.approx(0.125, abs=1e-6)
    assert der["false_alarm"] == pytest.approx(0.125, abs=1e-6)
    assert der["confusion"] == pytest.approx(0.25, abs=1e-6)
    assert der["der"] == pytest.approx(0.5, abs=1e-6)


def test_error_injection_determinism_and_types():
    from evaluation.inject_errors import ERROR_TYPES, inject_error

    gold_soap = {
        "subjective": "Patient reports fever for 3 days. Patient denies nausea.",
        "objective": "Not documented.",
        "assessment": "Not explicitly documented.",
        "plan": "Not documented.",
    }
    gold = {
        "symptoms": ["Fever"],
        "medications": ["Paracetamol"],
        "allergies": [],
        "negative_findings": ["No nausea"],
        "diagnoses": [],
        "plan": [],
    }
    transcript = "Patient: I have fever for 3 days. No nausea at all."

    assert len(ERROR_TYPES) == 6
    for etype in ERROR_TYPES:
        out1 = inject_error(gold_soap, etype, seed=123, transcript=transcript, gold=gold)
        out2 = inject_error(gold_soap, etype, seed=123, transcript=transcript, gold=gold)
        assert out1 == out2
        perturbed, claim, returned_type = out1
        assert returned_type == etype
        assert isinstance(claim, str) and len(claim) > 0
        assert perturbed != gold_soap


def test_frozen_baselines_exist_and_work():
    from evaluation.legacy.baseline_verification import verify_soap_claims as baseline_verify
    from evaluation.legacy.baseline_normalization_detect import is_hindi_or_hinglish as baseline_detect

    assert callable(baseline_verify)
    # In baseline-100-tests, English "Affects me" matched "me"
    assert baseline_detect("It affects me a lot") is True


def test_run_verifier_eval_both_variants_on_synthetic(tmp_path):
    from evaluation.run_verifier_eval import run_verifier_evaluation

    sample_path = REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"
    for variant in ("baseline", "current"):
        out_path = tmp_path / f"verifier_{variant}.json"
        res = run_verifier_evaluation(
            data_path=sample_path,
            variant=variant,
            output_path=out_path,
            seed=42,
        )
        assert out_path.exists()
        assert res["variant"] == variant
        assert "metadata" in res
        assert "overall_false_positive_rate" in res
        assert "by_error_type" in res
        assert len(res["by_error_type"]) == 6


def test_run_hinglish_detection_eval_on_synthetic(tmp_path):
    from evaluation.run_hinglish_detection_eval import run_hinglish_detection

    en_path = REPO_ROOT / "evaluation" / "data" / "sample_english_sentences.txt"
    hi_path = REPO_ROOT / "evaluation" / "data" / "sample_hinglish_sentences.txt"
    out_path = tmp_path / "hinglish_detection.json"

    res = run_hinglish_detection(en_path=en_path, hi_path=hi_path, output_path=out_path)
    assert out_path.exists()
    assert "frozen" in res and "current" in res
    assert res["frozen"]["english_count"] == 5
    assert res["current"]["english_count"] == 5
    assert res["current"]["hinglish_count"] == 5


def test_make_tables_on_handmade_results(tmp_path):
    from evaluation.make_tables import generate_tables

    results_dir = tmp_path / "results"
    results_dir.mkdir()
    (results_dir / "verifier_baseline.json").write_text(
        json.dumps({
            "variant": "baseline",
            "overall_false_positive_rate": 0.1,
            "by_error_type": {
                "fabricated_vital": {"total": 3, "detected": 2, "detection_rate": 0.6667},
                "fabricated_diagnosis": {"total": 3, "detected": 2, "detection_rate": 0.6667},
                "negation_flip": {"total": 3, "detected": 1, "detection_rate": 0.3333},
                "fabricated_plan": {"total": 3, "detected": 2, "detection_rate": 0.6667},
                "medication_swap": {"total": 3, "detected": 2, "detection_rate": 0.6667},
                "unrelated_sentence": {"total": 3, "detected": 3, "detection_rate": 1.0},
            },
        }),
        encoding="utf-8",
    )
    (results_dir / "verifier_current.json").write_text(
        json.dumps({
            "variant": "current",
            "overall_false_positive_rate": 0.0,
            "by_error_type": {
                "fabricated_vital": {"total": 3, "detected": 3, "detection_rate": 1.0},
                "fabricated_diagnosis": {"total": 3, "detected": 3, "detection_rate": 1.0},
                "negation_flip": {"total": 3, "detected": 3, "detection_rate": 1.0},
                "fabricated_plan": {"total": 3, "detected": 3, "detection_rate": 1.0},
                "medication_swap": {"total": 3, "detected": 3, "detection_rate": 1.0},
                "unrelated_sentence": {"total": 3, "detected": 3, "detection_rate": 1.0},
            },
        }),
        encoding="utf-8",
    )

    tables_dir = results_dir / "tables"
    generated = generate_tables(results_dir=results_dir, tables_dir=tables_dir)
    verifier_tex = tables_dir / "verifier.tex"
    assert verifier_tex.exists()
    content = verifier_tex.read_text(encoding="utf-8")
    assert "\\begin{tabular}" in content
    assert "fabricated\\_vital" in content or "fabricated_vital" in content
    assert len(generated) >= 1


def test_live_eval_scripts_support_dry_run_without_api_calls():
    for script in [
        "evaluation/run_extraction_eval.py",
        "evaluation/run_ablation.py",
        "evaluation/run_llm_judge_eval.py",
    ]:
        proc = subprocess.run(
            [sys.executable, str(REPO_ROOT / script), "--dry-run"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{script} --dry-run failed: {proc.stderr}"
        assert "Estimated" in proc.stdout
