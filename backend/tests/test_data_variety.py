"""Unit tests for evaluation/data_variety.py."""

import json
from pathlib import Path

from evaluation.data_variety import analyze_variety


def _make_rec(rec_id: str, lang: str, turns: list[str], subjective: str) -> dict:
    return {
        "id": rec_id,
        "language": lang,
        "split": "dev",
        "transcript": "\n".join(turns),
        "gold": {
            "symptoms": [],
            "medications": [],
            "allergies": [],
            "negative_findings": [],
            "diagnoses": [],
            "plan": [],
        },
        "gold_soap": {
            "subjective": subjective,
            "objective": "Not documented.",
            "assessment": "Not explicitly documented.",
            "plan": "Not documented.",
        },
    }


def test_analyze_variety_on_handmade_file(tmp_path: Path):
    shared_doc = "Doctor: Hello, what brings you in today?"
    records = [
        _make_rec(
            "e1",
            "en",
            [shared_doc, "Patient: I have a fever.", "Doctor: Drink fluids.", "Patient: Okay."],
            "Patient has fever.",
        ),
        _make_rec(
            "e2",
            "en",
            [shared_doc, "Patient: I have a fever.", "Doctor: Drink fluids."],
            "Patient has fever.",  # duplicate subjective on purpose
        ),
        _make_rec(
            "e3",
            "en",
            [shared_doc, "Patient: Knee pain since Monday.", "Doctor: Avoid running."],
            "Patient reports knee pain since Monday.",
        ),
        _make_rec(
            "e4",
            "en",
            ["Doctor: Good evening, tell me your problem.", "Patient: Cough for two days."],
            "Patient reports cough for two days.",
        ),
    ]
    p = tmp_path / "mini.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")

    report = analyze_variety(p)
    en = report["by_language"]["en"]

    assert en["count"] == 4
    assert en["turns_min"] == 2
    assert en["turns_max"] == 4
    assert en["turns_median"] == 3.0
    assert en["distinct_opening_doctor_lines"] == 2
    assert en["distinct_subjective_strings"] == 3
    assert en["transcripts_with_repeated_doctor_line_3plus"] == 3
    assert en["max_pairwise_jaccard"] > 0.8
    assert len(en["top_similar_pairs"]) == 5
    assert set(en["top_similar_pairs"][0]["ids"]) == {"e1", "e2"}
