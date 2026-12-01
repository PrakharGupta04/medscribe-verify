"""Offline schema and timing validator for scripts/data/role_labeling_gold.jsonl."""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_PATH = REPO_ROOT / "scripts" / "data" / "role_labeling_gold.jsonl"

VALID_LANGUAGES = {"hi", "hi-Latn"}
VALID_SPLITS = {"dev", "test"}
VALID_ROLES = {"doctor", "patient"}
REQUIRED_RECORD_KEYS = ("id", "language", "segments")
REQUIRED_SEGMENT_KEYS = ("i", "start", "end", "text", "gold_role")


def _is_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def validate_role_gold_record(record: Dict[str, Any], seen_ids: Optional[Set[str]] = None) -> List[str]:
    """Validate a single role-labeling gold dialogue record."""
    errors: List[str] = []
    if not isinstance(record, dict):
        return ["Record must be a JSON object."]

    rec_id = str(record.get("id") or "<unknown>")
    for key in REQUIRED_RECORD_KEYS:
        if key not in record:
            errors.append(f"[{rec_id}] missing required key '{key}'")

    raw_id = record.get("id")
    if not isinstance(raw_id, str) or not raw_id.strip():
        errors.append(f"[{rec_id}] 'id' must be a non-empty string")
    elif seen_ids is not None:
        if raw_id in seen_ids:
            errors.append(f"[{rec_id}] duplicate record id '{raw_id}'")
        else:
            seen_ids.add(raw_id)

    lang = record.get("language")
    if lang not in VALID_LANGUAGES:
        errors.append(f"[{rec_id}] invalid language {lang!r}; expected one of {sorted(VALID_LANGUAGES)}")

    if "split" in record and record["split"] not in VALID_SPLITS:
        errors.append(f"[{rec_id}] invalid split {record['split']!r}; expected one of {sorted(VALID_SPLITS)}")

    segments = record.get("segments")
    if not isinstance(segments, list) or not segments:
        errors.append(f"[{rec_id}] 'segments' must be a non-empty list")
        return errors

    prev_end: Optional[float] = None
    for idx, seg in enumerate(segments):
        if not isinstance(seg, dict):
            errors.append(f"[{rec_id}] segment {idx} must be a JSON object")
            continue

        for key in REQUIRED_SEGMENT_KEYS:
            if key not in seg:
                errors.append(f"[{rec_id}] segment {idx} missing required key '{key}'")

        seg_i = seg.get("i")
        if isinstance(seg_i, bool) or not isinstance(seg_i, int) or seg_i != idx:
            errors.append(f"[{rec_id}] segment {idx} has invalid index order i={seg_i!r}; expected {idx}")

        role = seg.get("gold_role")
        if role not in VALID_ROLES:
            errors.append(f"[{rec_id}] segment {idx} invalid gold_role {role!r}; expected 'doctor' or 'patient'")

        text = seg.get("text")
        if not isinstance(text, str) or not text.strip():
            errors.append(f"[{rec_id}] segment {idx} 'text' must be a non-empty string")

        start = seg.get("start")
        end = seg.get("end")
        if not _is_number(start) or not _is_number(end):
            errors.append(f"[{rec_id}] segment {idx} 'start' and 'end' must be finite numbers")
            continue

        start_f = float(start)
        end_f = float(end)
        if start_f < 0 or not (start_f < end_f):
            errors.append(f"[{rec_id}] segment {idx} requires 0 <= start < end (got {start_f}, {end_f})")

        if prev_end is not None and start_f < prev_end:
            errors.append(
                f"[{rec_id}] segment {idx} overlaps or is out of time order: start={start_f} < prev_end={prev_end}"
            )
        prev_end = end_f

    return errors


def _load_records(path: Union[str, Path]) -> tuple[List[Dict[str, Any]], List[str]]:
    file_path = Path(path)
    if not file_path.exists():
        return [], [f"File not found: {file_path}"]
    records: List[Dict[str, Any]] = []
    errors: List[str] = []
    with file_path.open("r", encoding="utf-8") as handle:
        for line_no, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                records.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                errors.append(f"Line {line_no}: invalid JSON ({exc})")
    if not records and not errors:
        errors.append(f"No records found in {file_path}")
    return records, errors


def validate_role_gold_file(path: Union[str, Path]) -> List[str]:
    """Validate an entire JSONL file of role-labeling gold records."""
    records, errors = _load_records(path)
    seen_ids: Set[str] = set()
    for record in records:
        errors.extend(validate_role_gold_record(record, seen_ids=seen_ids))
    return errors


def summarize_role_gold(path: Union[str, Path]) -> Dict[str, Any]:
    """Return record and segment counts grouped by language and split."""
    records, _ = _load_records(path)
    by_language: Counter[str] = Counter()
    by_split: Counter[str] = Counter()
    segments_by_language: Counter[str] = Counter()
    for rec in records:
        lang = str(rec.get("language", "unknown"))
        split = str(rec.get("split") or "dev")
        by_language[lang] += 1
        by_split[split] += 1
        segments_by_language[lang] += len(rec.get("segments", []))
    return {
        "total": len(records),
        "total_segments": sum(segments_by_language.values()),
        "by_language": dict(sorted(by_language.items())),
        "by_split": dict(sorted(by_split.items())),
        "segments_by_language": dict(sorted(segments_by_language.items())),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate role-labeling gold JSONL data.")
    parser.add_argument("--data", default=str(DEFAULT_DATA_PATH), help="Path to role_labeling_gold.jsonl")
    args = parser.parse_args(argv)

    errors = validate_role_gold_file(args.data)
    summary = summarize_role_gold(args.data)
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        print(f"Validation FAILED with {len(errors)} error(s).", file=sys.stderr)
        return 1

    print(
        f"Validation PASSED: {summary['total']} dialogue(s), "
        f"{summary['total_segments']} segment(s), 0 errors. "
        f"by_language={summary['by_language']}, by_split={summary['by_split']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
