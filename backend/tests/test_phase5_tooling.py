"""Unit tests for Phase 5 experiment tooling (T0-T8)."""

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



