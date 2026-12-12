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

