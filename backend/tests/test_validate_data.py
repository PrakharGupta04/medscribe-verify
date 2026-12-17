"""Tests for Phase 4 D1: evaluation/validate_data.py."""

import json
import subprocess
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def _valid_en_record(rid="en-00"):
    return {
        "id": rid,
        "language": "en",
        "split": "dev",
        "transcript": (
            "Doctor: How can I help you today?\n"
            "Patient: I have had a fever and headache for two days. I deny any nausea.\n"
            "Doctor: Any allergies or regular medicines?\n"
            "Patient: I take paracetamol and I am allergic to penicillin.\n"
            "Doctor: Your temperature is 101 F. Likely viral fever. Rest and stay hydrated."
        ),
        "gold": {
            "symptoms": ["fever", "headache"],
            "medications": ["paracetamol"],
            "allergies": ["penicillin"],
            "negative_findings": ["no nausea"],
            "diagnoses": ["viral fever"],
            "plan": ["rest", "stay hydrated"],
        },
        "synonyms": {"no nausea": ["deny any nausea"]},
        "gold_soap": {
            "subjective": "Patient reports fever and headache for two days. Patient takes paracetamol and reports allergy to penicillin. Denies nausea.",
            "objective": "Temperature 101 F.",
            "assessment": "Viral fever.",
            "plan": "Rest and stay hydrated.",
        },
    }


def _valid_hi_record(rid="hi-00"):
    return {
        "id": rid,
        "language": "hi",
        "split": "dev",
        "transcript": (
            "Doctor: नमस्ते, आपको क्या तकलीफ है?\n"
            "Patient: मुझे तीन दिन से बुखार और खांसी है।\n"
            "Doctor: कोई एलर्जी है किसी दवाई से?\n"
            "Patient: नहीं, कोई एलर्जी नहीं है।"
        ),
        "gold": {
            "symptoms": ["Fever", "Cough"],
            "medications": [],
            "allergies": [],
            "negative_findings": ["No allergies"],
            "diagnoses": [],
            "plan": [],
        },
        "evidence": {
            "Fever": "बुखार",
            "Cough": "खांसी",
            "No allergies": "कोई एलर्जी नहीं",
        },
        "gold_soap": {
            "subjective": "Patient reports fever and cough for three days. Denies allergies.",
            "objective": "Not documented.",
            "assessment": "Not explicitly documented.",
            "plan": "Not documented.",
        },
    }


def test_validator_accepts_valid_en_and_hi_records(tmp_path):
    from evaluation.validate_data import validate_transcripts_file

    p = tmp_path / "valid.jsonl"
    p.write_text(
        json.dumps(_valid_en_record()) + "\n" + json.dumps(_valid_hi_record(), ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    errors = validate_transcripts_file(p)
    assert errors == []


def test_validator_catches_ungrounded_gold_term(tmp_path):
    from evaluation.validate_data import validate_transcripts_file

    rec = _valid_en_record("bad-gold-01")
    rec["gold"]["allergies"] = ["aspirin"]
    p = tmp_path / "bad_gold.jsonl"
    p.write_text(json.dumps(rec) + "\n", encoding="utf-8")

    errors = validate_transcripts_file(p)
    assert any("bad-gold-01" in e and "aspirin" in e.lower() for e in errors)


def test_validator_catches_ungrounded_soap_content(tmp_path):
    from evaluation.validate_data import validate_transcripts_file

    rec = _valid_en_record("bad-soap-01")
    rec["gold_soap"]["objective"] = "BP 180/110 mmHg and chest crackles."
    p = tmp_path / "bad_soap.jsonl"
    p.write_text(json.dumps(rec) + "\n", encoding="utf-8")

    errors = validate_transcripts_file(p)
    assert any("bad-soap-01" in e and "objective" in e.lower() for e in errors)


def test_validator_catches_non_exact_sentinel_and_duplicate_id(tmp_path):
    from evaluation.validate_data import validate_transcripts_file

    r1 = _valid_hi_record("dup-01")
    r1["gold_soap"]["objective"] = "None."  # Invalid sentinel variant
    r2 = _valid_en_record("dup-01")  # Duplicate ID

    p = tmp_path / "bad_sent_dup.jsonl"
    p.write_text(
        json.dumps(r1, ensure_ascii=False) + "\n" + json.dumps(r2) + "\n",
        encoding="utf-8",
    )
    errors = validate_transcripts_file(p)
    assert any("dup-01" in e and "sentinel" in e.lower() for e in errors)
    assert any("dup-01" in e and "duplicate" in e.lower() for e in errors)


def test_validator_catches_script_mismatch_and_missing_role_prefix(tmp_path):
    from evaluation.validate_data import validate_transcripts_file

    r_lang = _valid_en_record("lang-mismatch-01")
    r_lang["language"] = "hi"  # English transcript labelled as Hindi

    r_prefix = _valid_en_record("bad-prefix-01")
    r_prefix["transcript"] = "Doctor: Hello.\nI have fever."  # Missing Patient: prefix

    p = tmp_path / "bad_lang_prefix.jsonl"
    p.write_text(json.dumps(r_lang) + "\n" + json.dumps(r_prefix) + "\n", encoding="utf-8")

    errors = validate_transcripts_file(p)
    assert any("lang-mismatch-01" in e for e in errors)
    assert any("bad-prefix-01" in e and "prefix" in e.lower() for e in errors)


def test_validator_cli_exits_nonzero_on_errors(tmp_path):
    rec = _valid_en_record("cli-bad-01")
    rec["transcript"] = "No role prefix here."
    p = tmp_path / "cli_bad.jsonl"
    p.write_text(json.dumps(rec) + "\n", encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(REPO_ROOT / "evaluation" / "validate_data.py"), "--data", str(p)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "cli-bad-01" in proc.stdout
