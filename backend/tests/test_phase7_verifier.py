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


def test_v6_patient_mode_attempts_and_default_single_attempt(tmp_path, monkeypatch):
    import httpx
    from backend.app.core.config import settings
    from evaluation import run_ablation, run_diarization_eval, run_extraction_eval, run_llm_judge_eval

    sample = REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"
    monkeypatch.setattr(settings, "GROQ_API_KEY", "test-key-v6")
    monkeypatch.setattr("backend.app.services.llm_client.time.sleep", lambda s: None)

    valid_extraction_json = json.dumps({
        "symptoms": [], "medical_history": [], "medications": [],
        "allergies": [], "observations": [], "diagnoses": [], "plan": [],
        "negative_findings": [],
    })

    def _make_post(fail_count: int):
        calls = {"n": 0}
        def _fake_post(self, url, headers=None, **kwargs):
            calls["n"] += 1
            if calls["n"] <= fail_count:
                return httpx.Response(
                    429,
                    json={"error": {"message": "Rate limit reached, try again in 0.25s."}},
                    request=httpx.Request("POST", url),
                )
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": valid_extraction_json}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                },
                request=httpx.Request("POST", url),
            )
        return _fake_post, calls

    # 1. Default mode (no --patient): single attempt, stops cleanly on 1st 429
    fake_post_1, calls_1 = _make_post(1)
    monkeypatch.setattr(httpx.Client, "post", fake_post_1)
    monkeypatch.setattr(
        sys, "argv",
        [
            "run_extraction_eval.py",
            "--data", str(sample), "--split", "dev", "--limit", "1",
            "--cache", str(tmp_path / "c1.jsonl"),
            "--output", str(tmp_path / "o1.json"),
            "--yes",
        ],
    )
    rc_default = run_extraction_eval.main()
    assert rc_default == 1
    assert calls_1["n"] == 1
    out1 = json.loads((tmp_path / "o1.json").read_text(encoding="utf-8"))
    assert out1["stopped_on_429"] is True
    assert out1["completed_samples"] == 0

    # 2. --patient mode: allows up to 8 attempts (7x 429 then 1x 200 succeeds)
    fake_post_7, calls_7 = _make_post(7)
    monkeypatch.setattr(httpx.Client, "post", fake_post_7)
    monkeypatch.setattr(
        sys, "argv",
        [
            "run_extraction_eval.py",
            "--data", str(sample), "--split", "dev", "--limit", "1",
            "--cache", str(tmp_path / "c2.jsonl"),
            "--output", str(tmp_path / "o2.json"),
            "--yes", "--patient",
        ],
    )
    rc_patient = run_extraction_eval.main()
    assert rc_patient == 0
    assert calls_7["n"] == 8
    out2 = json.loads((tmp_path / "o2.json").read_text(encoding="utf-8"))
    assert out2["stopped_on_429"] is False
    assert out2["completed_samples"] == 1

    # 3. Verify --patient flag is accepted by run_ablation, run_llm_judge_eval, and run_diarization_eval
    for mod, extra in [
        (run_ablation, ["--data", str(sample), "--dry-run", "--patient"]),
        (run_llm_judge_eval, ["--data", str(sample), "--dry-run", "--patient"]),
        (run_diarization_eval, ["--audio-dir", str(tmp_path), "--dry-run", "--patient"]),
    ]:
        monkeypatch.setattr(sys, "argv", [mod.__name__, *extra])
        assert mod.main() == 0


def test_v6_role_labeling_cache_patient_and_sample_warning(tmp_path, monkeypatch, capsys):
    import httpx
    from backend.app.core.config import settings
    from scripts import eval_role_labeling

    monkeypatch.setattr(settings, "GROQ_API_KEY", "test-key-v6")
    monkeypatch.setattr("backend.app.services.llm_client.time.sleep", lambda s: None)

    sample_gold = tmp_path / "role_labeling_gold.sample.jsonl"
    recs = [
        {
            "id": "rl-01",
            "language": "hi-Latn",
            "split": "dev",
            "segments": [
                {"i": 0, "start": 0.0, "end": 2.0, "text": "Kya dikkat hai?", "gold_role": "doctor"},
                {"i": 1, "start": 2.5, "end": 4.5, "text": "Bukhar hai", "gold_role": "patient"},
            ],
        },
        {
            "id": "rl-02",
            "language": "hi-Latn",
            "split": "dev",
            "segments": [
                {"i": 0, "start": 0.0, "end": 2.0, "text": "Kab se hai?", "gold_role": "doctor"},
                {"i": 1, "start": 2.5, "end": 4.5, "text": "Do din se", "gold_role": "patient"},
            ],
        },
    ]
    sample_gold.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")

    # 1. Sample warning printed for *sample.jsonl in --dry-run
    monkeypatch.setattr(
        sys, "argv",
        ["eval_role_labeling.py", "--gold-path", str(sample_gold), "--dry-run", "--patient"],
    )
    eval_role_labeling.main()
    out_warn = capsys.readouterr().out
    assert "USING SAMPLE FILE, NOT THE GOLD FILE" in out_warn

    # 2. Resumable cache keyed by gold path hash + split + languages + limit; 429 on 2nd stops cleanly
    out_dir = tmp_path / "res"
    call_counter = {"n": 0}
    role_json = json.dumps([{"i": 0, "role": "doctor"}, {"i": 1, "role": "patient"}])

    def _post_fail_second(self, url, headers=None, **kwargs):
        call_counter["n"] += 1
        if call_counter["n"] == 2:
            return httpx.Response(
                429,
                json={"error": {"message": "Rate limit, try again in 0.1s"}},
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": role_json}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 4, "total_tokens": 12},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.Client, "post", _post_fail_second)
    monkeypatch.setattr(eval_role_labeling, "assign_roles_text_llm", lambda segs, language="en": ["doctor", "patient"])

    eval_role_labeling.run_evaluation(
        str(sample_gold),
        str(out_dir),
        live=True,
        split="dev",
        languages=["hi-Latn"],
        limit=2,
        patient=False,
    )
    cache_files = list(out_dir.glob("role_labeling_cache_*.jsonl"))
    assert len(cache_files) == 1
    assert "dev" in cache_files[0].name and "limit2" in cache_files[0].name
    cached_lines = [l for l in cache_files[0].read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(cached_lines) == 1

    # Re-run: dialogue 1 skipped from cache; only dialogue 2 calls LLM (even with 1 transient 429 under patient=True)
    call_counter["n"] = 0
    retry_counter = {"n": 0}

    def _post_retry_once(self, url, headers=None, **kwargs):
        retry_counter["n"] += 1
        if retry_counter["n"] == 1:
            return httpx.Response(
                429,
                json={"error": {"message": "Rate limit, try again in 0.1s"}},
                request=httpx.Request("POST", url),
            )
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": role_json}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 4, "total_tokens": 12},
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx.Client, "post", _post_retry_once)
    eval_role_labeling.run_evaluation(
        str(sample_gold),
        str(out_dir),
        live=True,
        split="dev",
        languages=["hi-Latn"],
        limit=2,
        patient=True,
    )
    # 2nd dialogue retried once after 429 and succeeded (2 HTTP calls total, 0 for dialogue 1)
    assert retry_counter["n"] == 2
    cached_lines_after = [l for l in cache_files[0].read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(cached_lines_after) == 2


def test_v7_summary_lists_v1_external_variants_and_fp_breakdown(tmp_path):
    from evaluation.summary import generate_summary

    res_dir = tmp_path / "results"
    res_dir.mkdir()

    def _verifier_payload(variant: str, fp_k: int, fp_n: int):
        rate = fp_k / fp_n if fp_n else 0.0
        return {
            "variant": variant,
            "split": "dev",
            "sample_count": 2,
            "clean_claims_flagged": fp_k,
            "clean_claims_total": fp_n,
            "overall_false_positive_rate": rate,
            "overall_false_positive_ci": [0.05, 0.35],
            "fp_by_language": {
                "en": {"k": fp_k, "n": fp_n, "rate": rate, "ci": [0.05, 0.35]},
            },
            "fp_by_section": {
                "subjective": {"k": fp_k, "n": fp_n, "rate": rate, "ci": [0.05, 0.35]},
            },
            "by_error_type": {
                "medication_swap": {"detected": 2, "total": 2, "detection_rate": 1.0, "detection_ci": [0.34, 1.0]},
            },
            "metadata": {"model_id": None, "date": "2026-12-13"},
        }

    (res_dir / "verifier_baseline_dev.json").write_text(json.dumps(_verifier_payload("baseline", 2, 10)), encoding="utf-8")
    (res_dir / "verifier_v1_dev.json").write_text(json.dumps(_verifier_payload("v1", 1, 10)), encoding="utf-8")
    (res_dir / "verifier_current_dev.json").write_text(json.dumps(_verifier_payload("current", 1, 10)), encoding="utf-8")
    (res_dir / "external_aci_v1.json").write_text(json.dumps(_verifier_payload("v1", 3, 20)), encoding="utf-8")

    out_md = res_dir / "summary_dev.md"
    txt = generate_summary(split="dev", results_dir=res_dir, role_results_dir=tmp_path / "none", output_path=out_md)

    assert "Verifier Baseline" in txt
    assert "Verifier v1" in txt
    assert "Verifier Current" in txt
    assert "External ACI-Bench v1" in txt
    assert "External ACI-Bench Baseline: not run yet" in txt
    assert "External ACI-Bench Current: not run yet" in txt
    assert "fp_by_language" in txt
    assert "fp_by_section" in txt
    assert "en=" in txt and "subjective=" in txt






