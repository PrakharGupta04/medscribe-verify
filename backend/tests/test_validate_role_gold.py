"""Unit tests for scripts/validate_role_gold.py."""

import json
from pathlib import Path

from scripts.validate_role_gold import summarize_role_gold, validate_role_gold_file


def _valid_record(
    rec_id: str = "role-hi-00",
    language: str = "hi",
    split: str = "dev",
    segments=None,
):
    if segments is None:
        segments = [
            {"i": 0, "start": 0.0, "end": 2.5, "text": "नमस्ते, क्या तकलीफ है?", "gold_role": "doctor"},
            {"i": 1, "start": 2.9, "end": 5.4, "text": "दो दिन से बुखार है।", "gold_role": "patient"},
        ]
    rec = {"id": rec_id, "language": language, "segments": segments}
    if split is not None:
        rec["split"] = split
    return rec


def _write_jsonl(tmp_path: Path, records) -> Path:
    p = tmp_path / "role_gold.jsonl"
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
    return p


def test_valid_records_pass_with_or_without_split(tmp_path):
    p = _write_jsonl(
        tmp_path,
        [
            _valid_record("r1", "hi", "dev"),
            _valid_record("r2", "hi-Latn", None),
            _valid_record("r8", "hi-Latn", "test"),
        ],
    )
    assert validate_role_gold_file(p) == []
    summary = summarize_role_gold(p)
    assert summary["total"] == 3
    assert summary["by_language"] == {"hi": 1, "hi-Latn": 2}
    assert summary["by_split"] == {"dev": 2, "test": 1}


def test_catches_missing_keys_and_bad_language_and_split(tmp_path):
    bad_missing = {"id": "r1", "language": "hi"}
    bad_lang = _valid_record("r2", "en", "dev")
    bad_split = _valid_record("r3", "hi", "val")
    p = _write_jsonl(tmp_path, [bad_missing, bad_lang, bad_split])
    errors = validate_role_gold_file(p)
    joined = "\n".join(errors)
    assert "segments" in joined
    assert "language" in joined
    assert "split" in joined


def test_catches_duplicate_ids_and_bad_indices(tmp_path):
    r1 = _valid_record("dup-1", "hi", "dev")
    r2 = _valid_record(
        "dup-1",
        "hi-Latn",
        "dev",
        segments=[
            {"i": 1, "start": 0.0, "end": 2.0, "text": "Hello", "gold_role": "doctor"},
            {"i": 0, "start": 2.5, "end": 4.0, "text": "Hi", "gold_role": "patient"},
        ],
    )
    p = _write_jsonl(tmp_path, [r1, r2])
    errors = validate_role_gold_file(p)
    joined = "\n".join(errors)
    assert "duplicate" in joined.lower()
    assert "index" in joined.lower() or "order" in joined.lower()


def test_catches_bad_role_and_invalid_or_overlapping_timestamps(tmp_path):
    r = _valid_record(
        "r-time",
        "hi-Latn",
        "test",
        segments=[
            {"i": 0, "start": 3.0, "end": 2.0, "text": "First", "gold_role": "doctor"},
            {"i": 1, "start": 1.5, "end": 4.0, "text": "Second", "gold_role": "unknown"},
        ],
    )
    p = _write_jsonl(tmp_path, [r])
    errors = validate_role_gold_file(p)
    joined = "\n".join(errors)
    assert "start < end" in joined or "start" in joined
    assert "overlap" in joined.lower() or "time order" in joined.lower()
    assert "gold_role" in joined


def test_role_labeling_gold_dataset_passes_validator():
    gold_path = Path(__file__).resolve().parents[2] / "scripts" / "data" / "role_labeling_gold.jsonl"
    assert validate_role_gold_file(gold_path) == []
    summary = summarize_role_gold(gold_path)
    assert summary["total"] == 30
    assert summary["by_language"] == {"hi": 10, "hi-Latn": 20}
    assert summary["by_split"] == {"dev": 24, "test": 6}

