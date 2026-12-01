"""Tests for Phase 3.1 (F1, F2, F3)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_diarization_eval_dry_run_with_audio_pairs(tmp_path):
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    # Two tiny synthetic dummy wav + rttm pairs (no real audio/network calls made under --dry-run)
    for stem in ("sample1", "sample2"):
        (audio_dir / f"{stem}.wav").write_bytes(b"RIFF" + b"\x00" * 40)
        (audio_dir / f"{stem}.rttm").write_text(
            f"SPEAKER {stem} 1 0.00 1.00 <NA> <NA> doctor <NA> <NA>\n",
            encoding="utf-8",
        )

    p_text = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "evaluation" / "run_diarization_eval.py"),
            "--audio-dir",
            str(audio_dir),
            "--backend",
            "text_llm",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_text.returncode == 0, p_text.stderr
    assert "Audio files: 2" in p_text.stdout
    assert "Estimated" in p_text.stdout
    assert "Estimated Groq LLM API calls: 4" in p_text.stdout

    p_pyannote_no_vote = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "evaluation" / "run_diarization_eval.py"),
            "--audio-dir",
            str(audio_dir),
            "--backend",
            "pyannote",
            "--no-text-vote",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_pyannote_no_vote.returncode == 0, p_pyannote_no_vote.stderr
    assert "Audio files: 2" in p_pyannote_no_vote.stdout
    assert "Estimated Groq LLM API calls: 0" in p_pyannote_no_vote.stdout


def test_diarization_eval_refuses_live_without_yes(tmp_path):
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    (audio_dir / "s1.wav").write_bytes(b"RIFF" + b"\x00" * 40)
    (audio_dir / "s1.rttm").write_text(
        "SPEAKER s1 1 0.00 1.00 <NA> <NA> doctor <NA> <NA>\n",
        encoding="utf-8",
    )

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "evaluation" / "run_diarization_eval.py"),
            "--audio-dir",
            str(audio_dir),
            "--backend",
            "text_llm",
            "--output",
            str(tmp_path / "diar_out.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "Estimated" in proc.stdout
    assert "--yes" in proc.stdout


def test_diarization_eval_missing_folder_exits_cleanly(tmp_path):
    missing = tmp_path / "does_not_exist"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "evaluation" / "run_diarization_eval.py"),
            "--audio-dir",
            str(missing),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "does not exist" in proc.stdout


def test_loader_split_filtering_and_defaults(tmp_path):
    from evaluation.loader import load_transcripts

    def _rec(rid, split=None):
        d = {
            "id": rid,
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
                "subjective": "Patient reports fever.",
                "objective": "Not documented.",
                "assessment": "Not explicitly documented.",
                "plan": "Not documented.",
            },
        }
        if split is not None:
            d["split"] = split
        return d

    p = tmp_path / "split_transcripts.jsonl"
    lines = [
        json.dumps(_rec("no-split-1")),
        json.dumps(_rec("dev-2", split="dev")),
        json.dumps(_rec("test-3", split="test")),
    ]
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Default is dev, and records without a split count as dev
    default_recs = load_transcripts(p)
    assert [r["id"] for r in default_recs] == ["no-split-1", "dev-2"]

    dev_recs = load_transcripts(p, split="dev")
    assert [r["id"] for r in dev_recs] == ["no-split-1", "dev-2"]

    test_recs = load_transcripts(p, split="test")
    assert [r["id"] for r in test_recs] == ["test-3"]

    all_recs = load_transcripts(p, split="all")
    assert [r["id"] for r in all_recs] == ["no-split-1", "dev-2", "test-3"]


def test_verifier_eval_split_and_warning(tmp_path, capsys):
    from evaluation.run_verifier_eval import run_verifier_evaluation

    p = tmp_path / "t.jsonl"
    rec_dev = {
        "id": "d1",
        "language": "en",
        "split": "dev",
        "transcript": "Patient: Fever.",
        "gold": {
            "symptoms": ["Fever"],
            "medications": [],
            "allergies": [],
            "negative_findings": [],
            "diagnoses": [],
            "plan": [],
        },
        "gold_soap": {
            "subjective": "Patient reports fever.",
            "objective": "Not documented.",
            "assessment": "Not explicitly documented.",
            "plan": "Not documented.",
        },
    }
    rec_test = dict(rec_dev, id="t1", split="test")
    p.write_text(json.dumps(rec_dev) + "\n" + json.dumps(rec_test) + "\n", encoding="utf-8")

    out_test = tmp_path / "verifier_current_test.json"
    res = run_verifier_evaluation(p, "current", out_test, split="test")
    captured = capsys.readouterr()
    assert "Test split: do not tune prompts or code after seeing these results." in captured.out
    assert res["split"] == "test"
    assert res["sample_count"] == 1


def test_role_labeling_split_filtering(tmp_path, capsys):
    from scripts.eval_role_labeling import load_gold_dataset, warn_if_test_split

    p = tmp_path / "roles.jsonl"
    r1 = {"id": "r1", "language": "en", "segments": []}
    r2 = {"id": "r2", "language": "en", "split": "test", "segments": []}
    p.write_text(json.dumps(r1) + "\n" + json.dumps(r2) + "\n", encoding="utf-8")

    assert [r["id"] for r in load_gold_dataset(str(p))] == ["r1"]
    assert [r["id"] for r in load_gold_dataset(str(p), split="test")] == ["r2"]
    assert [r["id"] for r in load_gold_dataset(str(p), split="all")] == ["r1", "r2"]

    warn_if_test_split("test")
    assert "Test split: do not tune prompts or code after seeing these results." in capsys.readouterr().out


def test_make_tables_reads_requested_split_and_adds_comment(tmp_path):
    from evaluation.make_tables import generate_tables

    res_dir = tmp_path / "results"
    res_dir.mkdir()
    (res_dir / "verifier_current_dev.json").write_text(
        json.dumps({
            "variant": "current",
            "split": "dev",
            "overall_false_positive_rate": 0.0,
            "by_error_type": {"fabricated_vital": {"total": 1, "detected": 1, "detection_rate": 1.0}},
        }),
        encoding="utf-8",
    )
    (res_dir / "verifier_current_test.json").write_text(
        json.dumps({
            "variant": "current",
            "split": "test",
            "overall_false_positive_rate": 0.25,
            "by_error_type": {"fabricated_vital": {"total": 2, "detected": 1, "detection_rate": 0.5}},
        }),
        encoding="utf-8",
    )

    tbl_dir = res_dir / "tables"
    generate_tables(results_dir=res_dir, tables_dir=tbl_dir, split="test")
    tex = (tbl_dir / "verifier.tex").read_text(encoding="utf-8")
    assert tex.splitlines()[0].startswith("%") and "test" in tex.splitlines()[0].lower()
    assert "50.0\\%" in tex


def test_lenient_match_cases():
    from evaluation.metrics import lenient_match, prf1

    # "pharyngitis" vs "acute pharyngitis": lenient true and strict false
    assert lenient_match("pharyngitis", "acute pharyngitis") is True
    strict_res = prf1({"pharyngitis"}, {"acute pharyngitis"})
    assert strict_res["tp"] == 0 and strict_res["f1"] == 0.0

    # "paracetamol" vs "paracetamol 500 mg twice daily": lenient true
    assert lenient_match("paracetamol", "paracetamol 500 mg twice daily") is True

    # "fever" vs "headache": false
    assert lenient_match("fever", "headache") is False

    # Jaccard >= 0.6 on content tokens > 2 chars without stopwords
    assert lenient_match("high grade fever", "high grade feverish") is False  # 2/4 = 0.5 < 0.6
    assert lenient_match("acute chest pain", "chest pain acute episode") is True  # 3/4 = 0.75 >= 0.6


def test_prf1_lenient_one_to_one_greedy_matching():
    from evaluation.metrics import prf1_lenient

    # One prediction ("acute pharyngitis") cannot match two gold items ("pharyngitis", "acute")
    res = prf1_lenient({"pharyngitis", "acute"}, {"acute pharyngitis"})
    assert res["tp"] == 1
    assert res["fp"] == 0
    assert res["fn"] == 1
    assert res["precision"] == pytest.approx(1.0)
    assert res["recall"] == pytest.approx(0.5)


def test_make_tables_extraction_prints_strict_and_lenient(tmp_path):
    from evaluation.make_tables import generate_tables

    res_dir = tmp_path / "results"
    res_dir.mkdir()
    (res_dir / "extraction_test.json").write_text(
        json.dumps({
            "split": "test",
            "by_category": {
                "symptoms": {"tp": 2, "fp": 1, "fn": 1, "precision": 0.6667, "recall": 0.6667, "f1": 0.6667},
            },
            "overall": {"tp": 2, "fp": 1, "fn": 1, "precision": 0.6667, "recall": 0.6667, "f1": 0.6667},
            "lenient_by_category": {
                "symptoms": {"tp": 3, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0},
            },
            "lenient_overall": {"tp": 3, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0, "f1": 1.0},
        }),
        encoding="utf-8",
    )

    tbl_dir = res_dir / "tables"
    generate_tables(results_dir=res_dir, tables_dir=tbl_dir, split="test")
    ext_tex = (tbl_dir / "extraction.tex").read_text(encoding="utf-8")
    assert "Strict" in ext_tex
    assert "Lenient" in ext_tex
    assert "66.7\\%" in ext_tex
    assert "100.0\\%" in ext_tex


