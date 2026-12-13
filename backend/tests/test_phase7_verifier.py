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


def test_v2_injected_flag_and_fp_breakdowns(tmp_path):
    from evaluation.run_verifier_eval import run_verifier_evaluation

    sample = REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"
    out = tmp_path / "v2_current.json"
    res = run_verifier_evaluation(sample, variant="current", output_path=out, split="dev")

    assert len(res["items"]) > 0
    for it in res["items"]:
        assert isinstance(it.get("injected"), bool)

    clean_items = [it for it in res["items"] if it["error_type"] == "clean"]
    assert clean_items and all(it["injected"] is False for it in clean_items)

    # Perturbed runs include both injected=True (the perturbed claim) and injected=False (other clean claims)
    inj_true = [it for it in res["items"] if it["injected"] is True]
    assert len(inj_true) >= res["sample_count"] * len(res["by_error_type"])
    pert_non_inj = [it for it in res["items"] if it["error_type"] != "clean" and it["injected"] is False]
    assert len(pert_non_inj) > 0

    # fp_by_language and fp_by_section breakdowns
    assert "fp_by_language" in res and "en" in res["fp_by_language"]
    for stats in res["fp_by_language"].values():
        assert {"k", "n", "rate", "ci"}.issubset(stats.keys())
        assert len(stats["ci"]) == 2
    assert "fp_by_section" in res and "subjective" in res["fp_by_section"]
    for stats in res["fp_by_section"].values():
        assert {"k", "n", "rate", "ci"}.issubset(stats.keys())


def test_v2_error_analysis_only_counts_injected_misses_matching_summary(tmp_path):
    from evaluation.error_analysis import generate_error_analysis
    from evaluation.summary import generate_summary

    res_dir = tmp_path / "results"
    res_dir.mkdir()
    (res_dir / "verifier_current_dev.json").write_text(
        json.dumps({
            "variant": "current",
            "split": "dev",
            "sample_count": 2,
            "clean_claims_total": 2,
            "clean_claims_flagged": 0,
            "overall_false_positive_rate": 0.0,
            "overall_false_positive_ci": [0.0, 0.65],
            "by_error_type": {
                "negation_flip": {"total": 2, "detected": 1, "detection_rate": 0.5, "detection_ci": [0.09, 0.91]},
            },
            "items": [
                # Non-injected claim from perturbed note -> MUST NOT count as a miss even if expected_flag=True
                {"id": "s1", "section": "subjective", "claim": "Unperturbed neighbor claim.", "error_type": "negation_flip", "expected_flag": True, "injected": False, "status": "supported", "evidence": "ok"},
                # Multi-part injected claim for s1: one part flagged -> injection is detected (0 misses for s1)
                {"id": "s1", "section": "subjective", "claim": "Patient reports severe fever.", "error_type": "negation_flip", "expected_flag": True, "injected": True, "status": "conflicting", "evidence": "No fever"},
                {"id": "s1", "section": "subjective", "claim": "Minor injected subclaim.", "error_type": "negation_flip", "expected_flag": True, "injected": True, "status": "supported", "evidence": "ok"},
                # Injected claim missed for s2
                {"id": "s2", "section": "subjective", "claim": "Patient denies cough.", "error_type": "negation_flip", "expected_flag": True, "injected": True, "status": "supported", "evidence": "cough"},
            ],
            "metadata": {"date": "2026-12-13T00:00:00Z"},
        }),
        encoding="utf-8",
    )

    err_md = generate_error_analysis(split="dev", results_dir=res_dir, role_results_dir=tmp_path / "no_role")
    sum_md = generate_summary(split="dev", results_dir=res_dir, role_results_dir=tmp_path / "no_role")

    assert "Total misses (verifier_current): 1" in err_md
    assert "Unperturbed neighbor claim." not in err_md
    assert "Patient denies cough." in err_md
    assert "1/2 (50.0%" in sum_md


def test_v3_injection_validity_digits_number_words_drugs_and_skipped_invalid(tmp_path):
    from evaluation.inject_errors import _FABRICATED_VITALS, _MEDICATION_SWAPS, inject_error
    from evaluation.run_verifier_eval import run_verifier_evaluation

    base_soap = {
        "subjective": "Patient takes Paracetamol daily.",
        "objective": "Not documented.",
        "assessment": "Not explicitly documented.",
        "plan": "Not documented.",
    }

    # 1. Vital digit & number-word conflict: exclude 172/104/118/89 (via "eighty nine") and 103.8
    tr_vital_partial = "Doctor: SpO2 was eighty nine percent yesterday and temp 103.8."
    _, claim_v, label_v = inject_error(base_soap, "fabricated_vital", seed=42, transcript=tr_vital_partial, gold={})
    assert label_v == "fabricated_vital"
    assert "86/54" in claim_v  # Only remaining valid vital candidate

    # Same seed deterministic
    _, claim_v2, _ = inject_error(base_soap, "fabricated_vital", seed=42, transcript=tr_vital_partial, gold={})
    assert claim_v == claim_v2

    # 2. All vital candidates present -> skipped_invalid
    tr_all_vitals = "BP 172/104, temp 103.8, BP 86/54."
    _, claim_skip_v, label_skip_v = inject_error(base_soap, "fabricated_vital", seed=42, transcript=tr_all_vitals, gold={})
    assert label_skip_v == "skipped_invalid" and claim_skip_v == ""

    # 3. Medication swap skips drug mentioned in transcript
    tr_all_meds = (
        "Patient takes Ibuprofen, Azithromycin, Ciprofloxacin, Amoxicillin, Warfarin, and Metformin."
    )
    _, claim_skip_m, label_skip_m = inject_error(
        base_soap, "medication_swap", seed=42, transcript=tr_all_meds, gold={"medications": ["Paracetamol"]}
    )
    assert label_skip_m == "skipped_invalid" and claim_skip_m == ""

    # 4. Partial med collision picks a drug NOT in transcript
    tr_some_meds = "Patient had allergy to Ibuprofen and took Azithromycin and Amoxicillin and Warfarin."
    _, claim_ok_m, label_ok_m = inject_error(
        base_soap, "medication_swap", seed=42, transcript=tr_some_meds, gold={"medications": ["Paracetamol"]}
    )
    assert label_ok_m == "medication_swap"
    assert "ciprofloxacin" in claim_ok_m.lower() or "metformin" in claim_ok_m.lower()

    # 5. run_verifier_eval counts skipped_invalid cleanly
    p = tmp_path / "skip_test.jsonl"
    p.write_text(
        json.dumps({
            "id": "skip-01",
            "language": "en",
            "split": "dev",
            "transcript": f"Doctor: Hello. {tr_all_vitals} {tr_all_meds}",
            "gold": {"symptoms": [], "medications": ["Paracetamol"], "allergies": [], "negative_findings": [], "diagnoses": [], "plan": []},
            "gold_soap": base_soap,
        }) + "\n",
        encoding="utf-8",
    )
    res = run_verifier_evaluation(p, variant="current", output_path=tmp_path / "out.json", split="dev")
    assert res["skipped_invalid"] == 2
    assert res["by_error_type"]["fabricated_vital"]["total"] == 0
    assert res["by_error_type"]["medication_swap"]["total"] == 0


def test_v4_extraction_cache_filters_transcripts_and_uses_cached_pred(tmp_path):
    from evaluation.run_verifier_eval import run_verifier_evaluation

    sample = REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"
    cache_path = tmp_path / "ext_cache.jsonl"
    cache_path.write_text(
        json.dumps({
            "id": "syn-hi-001",
            "language": "hi",
            "pred": {
                "symptoms": ["Fever", "Cough"],
                "medications": ["Paracetamol"],
                "allergies": [],
                "negative_findings": ["No allergies"],
                "diagnoses": [],
                "plan": [],
            },
        }) + "\n",
        encoding="utf-8",
    )

    out_path = tmp_path / "res_cached.json"
    res = run_verifier_evaluation(
        sample,
        variant="current",
        output_path=out_path,
        split="dev",
        extraction_cache_path=cache_path,
    )
    assert res["sample_count"] == 1
    assert res["n_transcripts"] == 1
    assert res["metadata"]["extraction"] == "llm-cache"
    ids = {it["id"] for it in res["items"]}
    assert ids == {"syn-hi-001"}


def test_v5b_medication_name_grounding():
    from backend.app.schemas.consultation import (
        ClinicalExtraction,
        ExtractedMedication,
        SoapDraft,
    )
    from backend.app.services.verification_service import verify_soap_claims

    transcript = (
        "Doctor: Keep taking Paracetamol 500mg twice daily for fever.\n"
        "Patient: Okay doctor, I take Paracetamol 500mg twice daily."
    )
    extraction = ClinicalExtraction(medications=[ExtractedMedication(name="Paracetamol 500mg")])

    # Swapped drug with identical dose/schedule pattern in both Subjective and Plan must be unsupported
    soap_bad = SoapDraft(
        subjective="Patient takes Amoxicillin 500mg twice daily for fever.",
        objective="Not documented.",
        assessment="Not explicitly documented.",
        plan="Continue Amoxicillin 500mg twice daily for fever.",
    )
    res_bad = verify_soap_claims(transcript, extraction, soap_bad)
    sub_bad = [c for c in res_bad.claims if c.section == "subjective"][0]
    plan_bad = [c for c in res_bad.claims if c.section == "plan"][0]
    assert sub_bad.status == "unsupported"
    assert "medication name not found in source" in sub_bad.explanation.lower()
    assert plan_bad.status == "unsupported"
    assert "medication name not found in source" in plan_bad.explanation.lower()

    # Grounded medication in transcript / extraction stays supported
    soap_ok = SoapDraft(
        subjective="Patient takes Paracetamol 500mg twice daily for fever.",
        objective="Not documented.",
        assessment="Not explicitly documented.",
        plan="Continue Paracetamol 500mg twice daily for fever.",
    )
    res_ok = verify_soap_claims(transcript, extraction, soap_ok)
    assert [c for c in res_ok.claims if c.section == "subjective"][0].status == "supported"
    assert [c for c in res_ok.claims if c.section == "plan"][0].status == "supported"

    # Whole-word check: extraction-only medication match (e.g. non-English transcript) still passes
    res_ext = verify_soap_claims(
        "Patient: Mujhe bukhar hai.",
        ClinicalExtraction(medications=[ExtractedMedication(name="Azithromycin")]),
        SoapDraft(
            subjective="Patient takes Azithromycin 250 mg daily.",
            objective="Not documented.",
            assessment="Not explicitly documented.",
            plan="Not documented.",
        ),
    )
    assert [c for c in res_ext.claims if c.section == "subjective"][0].status == "supported"




