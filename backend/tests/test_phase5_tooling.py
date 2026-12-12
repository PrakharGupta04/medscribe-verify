"""Unit tests for Phase 5 experiment tooling (T0-T8)."""

import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_lenient_match_qualifier_rule():
    from evaluation.metrics import lenient_match

    # Allowed extra modifiers / dosing details
    assert lenient_match("pharyngitis", "acute pharyngitis") is True
    assert lenient_match("paracetamol", "paracetamol 500 mg twice daily") is True
    assert lenient_match("cough", "dry cough") is True
    assert lenient_match("bronchitis", "chronic bronchitis") is True

    # Blocked anatomical and severity qualifiers
    assert lenient_match("rash", "skin rash") is False
    assert lenient_match("pain", "chest pain") is False
    assert lenient_match("headache", "severe headache") is False
    assert lenient_match("fever", "high fever") is False

    # Unrelated
    assert lenient_match("fever", "headache") is False

    # Symmetry check
    assert lenient_match("chest pain", "pain") is False
    assert lenient_match("acute pharyngitis", "pharyngitis") is True


def test_filter_and_limit_records_balanced_and_stable():
    from evaluation.common import filter_and_limit_records, parse_languages_arg, subset_suffix

    records = [
        {"id": "hinglish-02", "language": "hinglish"},
        {"id": "en-02", "language": "en"},
        {"id": "hi-02", "language": "hi"},
        {"id": "en-01", "language": "en"},
        {"id": "hinglish-01", "language": "hinglish"},
        {"id": "hi-01", "language": "hi"},
    ]

    langs = parse_languages_arg("en, hi, hinglish")
    assert langs == ["en", "hi", "hinglish"]

    # Limit 3 picks 1 per language in sorted id order
    picked3 = filter_and_limit_records(records, languages=langs, limit=3)
    assert [r["id"] for r in picked3] == ["en-01", "hi-01", "hinglish-01"]

    # Limit 4 stays balanced then takes next round
    picked4 = filter_and_limit_records(records, languages=langs, limit=4)
    assert [r["id"] for r in picked4] == ["en-01", "hi-01", "hinglish-01", "en-02"]

    # Language subset then limit
    picked_sub = filter_and_limit_records(records, languages=["hi", "hinglish"], limit=2)
    assert [r["id"] for r in picked_sub] == ["hi-01", "hinglish-01"]

    # No limit returns all remaining records
    picked_all = filter_and_limit_records(records, languages=None, limit=None)
    assert len(picked_all) == 6
    assert {r["id"] for r in picked_all} == {r["id"] for r in records}

    assert subset_suffix("dev", None, None) == "dev"
    assert subset_suffix("dev", ["hi", "en"], 6) == "dev_en-hi_limit6"


def test_t1_scripts_dry_run_accept_limit_and_languages():
    import subprocess

    cases = [
        (["evaluation/run_extraction_eval.py", "--split", "dev", "--languages", "en,hi", "--limit", "4", "--dry-run"], "Estimated Groq LLM API calls: 4"),
        (["evaluation/run_ablation.py", "--split", "dev", "--languages", "en,hi", "--limit", "2", "--dry-run"], "languages="),
        (["evaluation/run_llm_judge_eval.py", "--split", "dev", "--languages", "en", "--limit", "2", "--dry-run"], "limit=2"),
        (["scripts/eval_role_labeling.py", "--split", "dev", "--languages", "hi,hi-Latn", "--limit", "2", "--gold-path", "scripts/data/role_labeling_gold.sample.jsonl"], "Loaded 2 dialogue"),
    ]
    for cmd_args, expected_snippet in cases:
        proc = subprocess.run(
            [sys.executable, *cmd_args],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"{cmd_args} failed: {proc.stderr}\n{proc.stdout}"
        assert expected_snippet in proc.stdout, f"Missing {expected_snippet!r} in:\n{proc.stdout}"


def test_llm_client_token_usage_accumulator_with_and_without_usage():
    from unittest.mock import MagicMock, patch
    from backend.app.core.config import settings
    from backend.app.services import llm_client

    llm_client.reset()
    assert llm_client.snapshot() == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    resp_with_usage = MagicMock()
    resp_with_usage.status_code = 200
    resp_with_usage.json.return_value = {
        "choices": [{"message": {"content": "ok"}}],
        "usage": {"prompt_tokens": 120, "completion_tokens": 30, "total_tokens": 150},
    }

    resp_without_usage = MagicMock()
    resp_without_usage.status_code = 200
    resp_without_usage.json.return_value = {
        "choices": [{"message": {"content": "ok"}}],
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", side_effect=[resp_with_usage, resp_with_usage, resp_without_usage]):
            llm_client.chat_completion({"messages": []})
            llm_client.chat_completion({"messages": []})
            llm_client.chat_completion({"messages": []})

    assert llm_client.snapshot() == {"prompt_tokens": 240, "completion_tokens": 60, "total_tokens": 300}
    llm_client.reset()
    assert llm_client.snapshot() == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


def test_t2_dry_run_prints_token_estimate_and_mocked_live_writes_token_usage(tmp_path):
    import json
    import subprocess
    from unittest.mock import MagicMock, patch
    from backend.app.core.config import settings
    import evaluation.run_extraction_eval as rex

    # Dry-run token estimate check
    proc = subprocess.run(
        [sys.executable, "evaluation/run_extraction_eval.py", "--split", "dev", "--limit", "2", "--dry-run"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Estimated tokens" in proc.stdout

    # Mocked live run writes token_usage into output JSON
    out_json = tmp_path / "ext_out.json"
    cache_jsonl = tmp_path / "ext_cache.jsonl"
    sample_data = REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"

    fake_resp = MagicMock()
    fake_resp.status_code = 200
    fake_resp.json.return_value = {
        "choices": [{
            "message": {
                "content": json.dumps({
                    "symptoms": [],
                    "medications": [],
                    "allergies": [],
                    "negative_findings": [],
                    "diagnoses": [],
                    "plan": [],
                })
            }
        }],
        "usage": {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100},
    }

    argv = [
        "run_extraction_eval.py",
        "--data", str(sample_data),
        "--split", "dev",
        "--limit", "1",
        "--cache", str(cache_jsonl),
        "--output", str(out_json),
        "--yes",
    ]
    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=fake_resp):
            with patch.object(sys, "argv", argv):
                rc = rex.main()

    assert rc == 0
    saved = json.loads(out_json.read_text(encoding="utf-8"))
    assert saved["token_usage"] == {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100}


def test_wilson_interval_and_ci_in_results_and_tables(tmp_path):
    from evaluation.metrics import wilson_interval
    from evaluation.run_verifier_eval import run_verifier_evaluation
    from evaluation.run_hinglish_detection_eval import run_hinglish_detection
    from evaluation.make_tables import generate_tables
    from scripts.eval_role_labeling import compute_metrics

    lo, hi = wilson_interval(8, 10)
    assert abs(lo - 0.49) <= 0.01
    assert abs(hi - 0.94) <= 0.01

    lo0, hi0 = wilson_interval(0, 10)
    assert lo0 == 0.0 and 0.0 < hi0 < 0.4

    lo1, hi1 = wilson_interval(10, 10)
    assert 0.6 < lo1 < 1.0 and hi1 == 1.0

    assert wilson_interval(0, 0) == (0.0, 0.0)

    # Role labeling compute_metrics includes accuracy_ci
    rm = compute_metrics(["doctor", "patient", "doctor"], ["doctor", "doctor", "doctor"])
    assert rm["accuracy"] == 0.6667
    assert "accuracy_ci" in rm and len(rm["accuracy_ci"]) == 2

    # Verifier & Hinglish offline runs populate CIs and make_tables renders k/n (xx.x%, [lo, hi])
    res_dir = tmp_path / "results"
    tables_dir = res_dir / "tables"
    v_res = run_verifier_evaluation(
        data_path=REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl",
        variant="current",
        output_path=res_dir / "verifier_current_dev.json",
        split="dev",
    )
    assert "overall_false_positive_ci" in v_res
    first_et = next(iter(v_res["by_error_type"].values()))
    assert "detection_ci" in first_et

    h_res = run_hinglish_detection(
        en_path=REPO_ROOT / "evaluation" / "data" / "sample_english_sentences.txt",
        hi_path=REPO_ROOT / "evaluation" / "data" / "sample_hinglish_sentences.txt",
        output_path=res_dir / "hinglish_detection.json",
    )
    assert "english_false_positive_ci" in h_res["current"]
    assert "hinglish_recall_ci" in h_res["current"]

    generate_tables(results_dir=res_dir, tables_dir=tables_dir, split="dev")
    v_tex = (tables_dir / "verifier.tex").read_text(encoding="utf-8")
    h_tex = (tables_dir / "hinglish.tex").read_text(encoding="utf-8")
    assert "/" in v_tex and "[" in v_tex and "]" in v_tex
    assert "5/5 (" in h_tex


def test_t4_items_recorded_in_offline_and_mocked_scripts(tmp_path):
    from unittest.mock import MagicMock, patch
    from backend.app.core.config import settings
    from evaluation.run_verifier_eval import run_verifier_evaluation
    from evaluation.run_hinglish_detection_eval import run_hinglish_detection
    import evaluation.run_extraction_eval as rex
    import evaluation.run_ablation as rab
    import evaluation.run_llm_judge_eval as rlj

    sample_data = REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"

    # 1. Verifier items
    v_res = run_verifier_evaluation(
        data_path=sample_data,
        variant="current",
        output_path=tmp_path / "v.json",
        split="dev",
    )
    assert isinstance(v_res.get("items"), list) and len(v_res["items"]) > 0
    for key in ("id", "section", "claim", "error_type", "expected_flag", "status", "evidence"):
        assert key in v_res["items"][0]

    # 2. Hinglish items
    h_res = run_hinglish_detection(
        en_path=REPO_ROOT / "evaluation" / "data" / "sample_english_sentences.txt",
        hi_path=REPO_ROOT / "evaluation" / "data" / "sample_hinglish_sentences.txt",
        output_path=tmp_path / "h.json",
    )
    assert isinstance(h_res.get("items"), list) and len(h_res["items"]) == 10
    assert {"sentence", "label", "frozen_pred", "current_pred"}.issubset(h_res["items"][0].keys())

    # 3. Extraction items (mocked)
    ext_out = tmp_path / "ext.json"
    fake_ext_resp = MagicMock()
    fake_ext_resp.status_code = 200
    fake_ext_resp.json.return_value = {
        "choices": [{
            "message": {
                "content": json.dumps({
                    "symptoms": [{"name": "Fever"}],
                    "medications": [],
                    "allergies": [],
                    "negative_findings": [],
                    "diagnoses": [],
                    "plan": [],
                })
            }
        }]
    }
    with patch.object(settings, "GROQ_API_KEY", "test-key"), patch("httpx.Client.post", return_value=fake_ext_resp):
        with patch.object(sys, "argv", ["run_extraction_eval.py", "--data", str(sample_data), "--limit", "1", "--cache", str(tmp_path / "ec.jsonl"), "--output", str(ext_out), "--yes"]):
            assert rex.main() == 0
    ext_saved = json.loads(ext_out.read_text(encoding="utf-8"))
    assert isinstance(ext_saved.get("items"), list) and len(ext_saved["items"]) == 6
    assert {"id", "language", "category", "gold", "predicted", "strict_tp", "strict_fp", "strict_fn"}.issubset(ext_saved["items"][0].keys())

    # 4. Ablation items (mocked)
    abl_out = tmp_path / "abl.json"
    fake_abl_resp = MagicMock()
    fake_abl_resp.status_code = 200
    fake_abl_resp.json.return_value = {
        "choices": [{
            "message": {
                "content": json.dumps({
                    "subjective": "Fever.",
                    "objective": "Not documented.",
                    "assessment": "Not explicitly documented.",
                    "plan": "Not documented.",
                })
            }
        }]
    }
    with patch.object(settings, "GROQ_API_KEY", "test-key"), patch("httpx.Client.post", return_value=fake_abl_resp):
        with patch.object(sys, "argv", ["run_ablation.py", "--data", str(sample_data), "--limit", "1", "--cache", str(tmp_path / "ac.jsonl"), "--output", str(abl_out), "--yes"]):
            assert rab.main() == 0
    abl_saved = json.loads(abl_out.read_text(encoding="utf-8"))
    assert isinstance(abl_saved.get("items"), list) and len(abl_saved["items"]) > 0
    assert {"id", "section", "output", "is_sentinel", "variant"}.issubset(abl_saved["items"][0].keys())

    # 5. Judge items (mocked)
    j_out = tmp_path / "judge.json"
    fake_j_resp = MagicMock()
    fake_j_resp.status_code = 200
    fake_j_resp.json.return_value = {"choices": [{"message": {"content": "SUPPORTED"}}]}
    with patch.object(settings, "GROQ_API_KEY", "test-key"), patch("httpx.Client.post", return_value=fake_j_resp):
        with patch.object(sys, "argv", ["run_llm_judge_eval.py", "--data", str(sample_data), "--limit", "1", "--max-claims", "2", "--cache", str(tmp_path / "jc.jsonl"), "--output", str(j_out), "--yes"]):
            assert rlj.main() == 0
    j_saved = json.loads(j_out.read_text(encoding="utf-8"))
    assert isinstance(j_saved.get("items"), list) and len(j_saved["items"]) == 2
    assert {"id", "claim", "error_type", "answer"}.issubset(j_saved["items"][0].keys())

    # 6. Role labeling items (mocked)
    import scripts.eval_role_labeling as erl

    role_out_dir = tmp_path / "role_out"
    fake_role_resp = MagicMock()
    fake_role_resp.status_code = 200
    fake_role_resp.json.return_value = {
        "choices": [{
            "message": {
                "content": json.dumps([
                    {"i": 0, "role": "doctor", "confidence": 0.9},
                    {"i": 1, "role": "patient", "confidence": 0.9},
                    {"i": 2, "role": "patient", "confidence": 0.9},
                    {"i": 3, "role": "doctor", "confidence": 0.9},
                    {"i": 4, "role": "patient", "confidence": 0.9},
                    {"i": 5, "role": "doctor", "confidence": 0.9},
                ])
            }
        }]
    }
    with patch.object(settings, "GROQ_API_KEY", "test-key"), patch("httpx.Client.post", return_value=fake_role_resp):
        erl.run_evaluation(
            gold_path=str(REPO_ROOT / "scripts" / "data" / "role_labeling_gold.sample.jsonl"),
            output_dir=str(role_out_dir),
            live=True,
            split="dev",
            limit=1,
        )
    role_files = list(role_out_dir.glob("role_labeling_*.json"))
    assert len(role_files) == 1
    role_saved = json.loads(role_files[0].read_text(encoding="utf-8"))
    assert isinstance(role_saved.get("items"), list) and len(role_saved["items"]) > 0
    assert {"dialogue_id", "i", "text", "gold_role", "pred_old", "pred_new"}.issubset(role_saved["items"][0].keys())

    # 7. Diarization items (mocked propose_diarization)
    from types import SimpleNamespace
    import evaluation.run_diarization_eval as rde

    audio_dir = tmp_path / "aud"
    audio_dir.mkdir()
    (audio_dir / "s1.wav").write_bytes(b"RIFF" + b"\x00" * 40)
    (audio_dir / "s1.rttm").write_text("SPEAKER s1 1 0.00 1.50 <NA> <NA> doctor <NA> <NA>\n", encoding="utf-8")
    diar_out = tmp_path / "diar.json"
    fake_prop = SimpleNamespace(
        method="text_llm",
        segments=[SimpleNamespace(id="seg1", start=0.0, end=1.5, text="Hello", speaker_label="SPEAKER_00", role="doctor", confidence=0.9)],
        warnings=[],
    )
    with patch.object(rde, "propose_diarization", return_value=fake_prop):
        with patch.object(sys, "argv", ["run_diarization_eval.py", "--audio-dir", str(audio_dir), "--backend", "text_llm", "--output", str(diar_out), "--yes"]):
            assert rde.main() == 0
    diar_saved = json.loads(diar_out.read_text(encoding="utf-8"))
    assert isinstance(diar_saved.get("items"), list) and len(diar_saved["items"]) == 1


def test_t5_summary_on_handmade_results_and_missing_files(tmp_path):
    from evaluation.summary import generate_summary

    res_dir = tmp_path / "results"
    res_dir.mkdir()
    (res_dir / "verifier_current_dev.json").write_text(
        json.dumps({
            "variant": "current",
            "split": "dev",
            "sample_count": 4,
            "clean_claims_total": 10,
            "clean_claims_flagged": 1,
            "overall_false_positive_rate": 0.1,
            "overall_false_positive_ci": [0.02, 0.40],
            "by_error_type": {
                "fabricated_vital": {"total": 4, "detected": 4, "detection_rate": 1.0, "detection_ci": [0.51, 1.0]}
            },
            "metadata": {"date": "2026-12-12T00:00:00Z"},
        }),
        encoding="utf-8",
    )
    (res_dir / "extraction_dev.json").write_text(
        json.dumps({
            "split": "dev",
            "completed_samples": 4,
            "overall": {"tp": 8, "fp": 2, "fn": 2, "precision": 0.8, "recall": 0.8, "f1": 0.8},
            "lenient_overall": {"tp": 9, "fp": 1, "fn": 1, "precision": 0.9, "recall": 0.9, "f1": 0.9},
            "token_usage": {"prompt_tokens": 500, "completion_tokens": 100, "total_tokens": 600},
            "metadata": {"model_id": "qwen/qwen3.8-27b", "date": "2026-12-12T01:00:00Z"},
        }),
        encoding="utf-8",
    )

    text = generate_summary(split="dev", results_dir=res_dir, role_results_dir=tmp_path / "no_role")
    out_md = res_dir / "summary_dev.md"
    assert out_md.exists()
    assert out_md.read_text(encoding="utf-8") == text
    assert "not run yet" in text
    assert "qwen/qwen3.8-27b" in text
    assert "2026-12-12T01:00:00Z" in text
    assert "600" in text
    assert "1/10" in text and "4/4" in text


def test_t6_error_analysis_sections_counts_and_15_item_cap(tmp_path):
    from evaluation.error_analysis import generate_error_analysis

    res_dir = tmp_path / "results"
    res_dir.mkdir()
    role_dir = tmp_path / "role_results"
    role_dir.mkdir()

    # Create > 15 verifier misses to verify 15-item cap + omitted count + full text (no string truncation)
    long_claim = "Patient reports a very detailed synthetic missed claim without truncation check endingXYZ."
    v_items = [
        {
            "id": f"s-{i:02d}",
            "section": "objective",
            "claim": f"{i}: {long_claim}",
            "error_type": "fabricated_vital",
            "expected_flag": True,
            "status": "supported",
            "evidence": None,
        }
        for i in range(18)
    ] + [
        {
            "id": "s-clean",
            "section": "subjective",
            "claim": "Clean false positive claim.",
            "error_type": "clean",
            "expected_flag": False,
            "status": "unsupported",
            "evidence": None,
        }
    ]
    (res_dir / "verifier_current_dev.json").write_text(json.dumps({"variant": "current", "split": "dev", "items": v_items}), encoding="utf-8")

    (res_dir / "hinglish_detection.json").write_text(
        json.dumps({
            "items": [
                {"sentence": "Please let me know.", "label": "english", "frozen_pred": True, "current_pred": False},
                {"sentence": "Bukhar since yesterday.", "label": "hinglish", "frozen_pred": True, "current_pred": False},
            ]
        }),
        encoding="utf-8",
    )

    (res_dir / "extraction_dev.json").write_text(
        json.dumps({
            "split": "dev",
            "items": [
                {
                    "id": "en-01",
                    "language": "en",
                    "category": "symptoms",
                    "gold": ["Fever", "Cough"],
                    "predicted": ["Fever", "Headache"],
                    "strict_tp": 1,
                    "strict_fp": 1,
                    "strict_fn": 1,
                }
            ],
        }),
        encoding="utf-8",
    )

    (role_dir / "role_labeling_dev_20261212_000000.json").write_text(
        json.dumps({
            "split": "dev",
            "items": [
                {"dialogue_id": "d1", "i": 0, "text": "Kya takleef hai?", "gold_role": "doctor", "pred_old": "patient", "pred_new": "doctor"},
                {"dialogue_id": "d1", "i": 1, "text": "Haan.", "gold_role": "patient", "pred_old": "patient", "pred_new": "unknown"},
            ],
        }),
        encoding="utf-8",
    )

    md = generate_error_analysis(split="dev", results_dir=res_dir, role_results_dir=role_dir)
    out_md = res_dir / "errors_dev.md"
    assert out_md.exists()
    assert out_md.read_text(encoding="utf-8") == md

    # Section headings, counts, full claim text preserved, and 15-cap with 3 omitted
    assert "Verifier Misses" in md and "18" in md
    assert "3 omitted" in md or "3 more omitted" in md
    assert long_claim in md
    assert "Verifier False Positives" in md and "Clean false positive claim." in md
    assert "Hinglish Detector Errors" in md and "Please let me know." in md and "Bukhar since yesterday." in md
    assert "Extraction Errors" in md and "Cough" in md and "Headache" in md
    assert "Role Labeling Errors" in md and "Kya takleef hai?" in md and "Haan." in md


def test_t7_labels_to_rttm_normal_and_error_cases(tmp_path):
    import pytest
    from scripts.labels_to_rttm import convert_labels_to_rttm

    labels_file = tmp_path / "visit1.txt"
    labels_file.write_text(
        "0.500\t2.750\tDoctor\n3.000\t6.1256\tPATIENT\n",
        encoding="utf-8",
    )
    out_rttm = tmp_path / "visit1.rttm"
    convert_labels_to_rttm(labels_file, "visit1", out_rttm)

    lines = out_rttm.read_text(encoding="utf-8").splitlines()
    assert lines == [
        "SPEAKER visit1 1 0.500 2.250 <NA> <NA> doctor <NA> <NA>",
        "SPEAKER visit1 1 3.000 3.126 <NA> <NA> patient <NA> <NA>",
    ]

    # Invalid role label rejected
    bad_role = tmp_path / "bad_role.txt"
    bad_role.write_text("0.0\t1.0\tnurse\n", encoding="utf-8")
    with pytest.raises(ValueError, match="doctor|patient"):
        convert_labels_to_rttm(bad_role, "v", tmp_path / "x.rttm")

    # End before start rejected
    bad_time = tmp_path / "bad_time.txt"
    bad_time.write_text("4.0\t2.0\tdoctor\n", encoding="utf-8")
    with pytest.raises(ValueError, match="end|start|duration"):
        convert_labels_to_rttm(bad_time, "v", tmp_path / "y.rttm")


def test_t8_offline_experiments_ps1_structure():
    ps1_path = REPO_ROOT / "scripts" / "run_offline_experiments.ps1"
    assert ps1_path.exists(), f"Missing {ps1_path}"
    content = ps1_path.read_text(encoding="utf-8")
    assert "param(" in content
    assert "$Split" in content
    for required in (
        "evaluation/run_verifier_eval.py",
        '"--variant", "baseline"',
        '"--variant", "current"',
        "evaluation/run_hinglish_detection_eval.py",
        "evaluation/summary.py",
        "evaluation/error_analysis.py",
        "LASTEXITCODE",
    ):
        assert required in content
    for forbidden in ("run_extraction_eval.py", "run_ablation.py", "run_llm_judge_eval.py", "eval_role_labeling.py", "--yes"):
        assert forbidden not in content









