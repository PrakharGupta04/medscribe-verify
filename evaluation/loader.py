"""Validated dataset loader for evaluation transcripts JSONL files."""

import json
from pathlib import Path
from typing import Any, Dict, List, Union

from evaluation.common import filter_records_by_split

REQUIRED_TOP_KEYS = ("id", "language", "transcript", "gold", "gold_soap")
VALID_LANGUAGES = {"en", "hi", "hinglish"}
REQUIRED_GOLD_KEYS = (
    "symptoms",
    "medications",
    "allergies",
    "negative_findings",
    "diagnoses",
    "plan",
)
REQUIRED_SOAP_KEYS = ("subjective", "objective", "assessment", "plan")


def load_transcripts(path: Union[str, Path], split: str = "dev") -> List[Dict[str, Any]]:
    """Load and validate evaluation transcripts from a JSONL file, filtered by split.

    Records without a 'split' field default to 'dev'.
    Rejects duplicate IDs, invalid languages/splits, or missing required fields with clear ValueErrors.
    """
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Transcripts dataset not found: {file_path}")

    records: List[Dict[str, Any]] = []
    seen_ids = set()

    with file_path.open("r", encoding="utf-8") as f:
        for line_num, raw_line in enumerate(f, start=1):
            line = raw_line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON at {file_path}:{line_num}: {exc}") from exc

            if not isinstance(rec, dict):
                raise ValueError(f"Expected JSON object at {file_path}:{line_num}")

            for key in REQUIRED_TOP_KEYS:
                if key not in rec:
                    raise ValueError(f"Missing required field '{key}' at {file_path}:{line_num}")

            rec_id = rec["id"]
            if not isinstance(rec_id, str) or not rec_id.strip():
                raise ValueError(f"Field 'id' must be a non-empty string at {file_path}:{line_num}")
            if rec_id in seen_ids:
                raise ValueError(f"Duplicate id '{rec_id}' found at {file_path}:{line_num}")
            seen_ids.add(rec_id)

            lang = rec["language"]
            if lang not in VALID_LANGUAGES:
                raise ValueError(
                    f"Invalid language '{lang}' for id '{rec_id}' at {file_path}:{line_num}; "
                    f"expected one of {sorted(VALID_LANGUAGES)}"
                )

            if not isinstance(rec["transcript"], str) or not rec["transcript"].strip():
                raise ValueError(f"Field 'transcript' must be a non-empty string for id '{rec_id}'")

            gold = rec["gold"]
            if not isinstance(gold, dict):
                raise ValueError(f"Field 'gold' must be a dict for id '{rec_id}'")
            for gkey in REQUIRED_GOLD_KEYS:
                if gkey not in gold or not isinstance(gold[gkey], list):
                    raise ValueError(
                        f"Missing or invalid list field 'gold.{gkey}' for id '{rec_id}'"
                    )

            gold_soap = rec["gold_soap"]
            if not isinstance(gold_soap, dict):
                raise ValueError(f"Field 'gold_soap' must be a dict for id '{rec_id}'")
            for skey in REQUIRED_SOAP_KEYS:
                if skey not in gold_soap or not isinstance(gold_soap[skey], str):
                    raise ValueError(
                        f"Missing or invalid string field 'gold_soap.{skey}' for id '{rec_id}'"
                    )

            records.append(rec)

    return filter_records_by_split(records, split=split)
