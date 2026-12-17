"""Compute corpus diversity and repetition metrics for evaluation/data/transcripts.jsonl."""

from __future__ import annotations

import argparse
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA_PATH = REPO_ROOT / "evaluation" / "data" / "transcripts.jsonl"

TOKEN_RE = re.compile(r"[a-z0-9\u0900-\u097f]+", re.IGNORECASE)


def _transcript_word_set(transcript: str) -> Set[str]:
    """Extract lowercase content words across transcript turns, excluding Speaker: prefixes."""
    body_lines = []
    for raw in transcript.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("Doctor:") or line.startswith("Patient:"):
            line = line.split(":", 1)[1].strip()
        body_lines.append(line)
    return set(TOKEN_RE.findall(" ".join(body_lines).lower()))


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def analyze_variety(path: Union[str, Path]) -> Dict[str, Any]:
    """Compute per-language diversity and repetition statistics for a transcripts JSONL file."""
    file_path = Path(path)
    records: List[Dict[str, Any]] = []
    with file_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            stripped = line.strip()
            if stripped:
                records.append(json.loads(stripped))

    # Track corpus-wide exact Doctor: line frequencies (per transcript set)
    doctor_line_transcripts: Dict[str, Set[str]] = defaultdict(set)
    by_lang: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for rec in records:
        lang = str(rec.get("language", "unknown"))
        by_lang[lang].append(rec)
        rec_id = str(rec.get("id", ""))
        for raw in str(rec.get("transcript", "")).splitlines():
            ln = raw.strip()
            if ln.startswith("Doctor:"):
                doctor_line_transcripts[ln].add(rec_id)

    repeated_doctor_lines_global = {
        ln for ln, ids in doctor_line_transcripts.items() if len(ids) >= 3
    }

    report: Dict[str, Any] = {
        "total_records": len(records),
        "by_language": {},
    }

    for lang in sorted(by_lang.keys()):
        group = by_lang[lang]
        turn_counts = [
            len([ln for ln in str(r.get("transcript", "")).splitlines() if ln.strip()])
            for r in group
        ]
        opening_doc_lines: Set[str] = set()
        subjective_strings: Set[str] = set()
        word_sets: List[tuple[str, Set[str]]] = []
        repeated_doc_count = 0

        for r in group:
            rid = str(r.get("id", ""))
            lines = [ln.strip() for ln in str(r.get("transcript", "")).splitlines() if ln.strip()]
            doc_lines = [ln for ln in lines if ln.startswith("Doctor:")]
            if doc_lines:
                opening_doc_lines.add(doc_lines[0])
            if any(ln in repeated_doctor_lines_global for ln in doc_lines):
                repeated_doc_count += 1

            subj = str(r.get("gold_soap", {}).get("subjective", "")).strip()
            if subj:
                subjective_strings.add(subj)

            word_sets.append((rid, _transcript_word_set(str(r.get("transcript", "")))))

        pairs: List[Dict[str, Any]] = []
        for i in range(len(word_sets)):
            id_a, set_a = word_sets[i]
            for j in range(i + 1, len(word_sets)):
                id_b, set_b = word_sets[j]
                pairs.append({
                    "ids": [id_a, id_b],
                    "jaccard": round(_jaccard(set_a, set_b), 4),
                })
        pairs.sort(key=lambda item: (-item["jaccard"], item["ids"][0], item["ids"][1]))

        max_jaccard = pairs[0]["jaccard"] if pairs else 0.0
        report["by_language"][lang] = {
            "count": len(group),
            "turns_min": min(turn_counts) if turn_counts else 0,
            "turns_median": statistics.median(turn_counts) if turn_counts else 0,
            "turns_max": max(turn_counts) if turn_counts else 0,
            "distinct_opening_doctor_lines": len(opening_doc_lines),
            "distinct_subjective_strings": len(subjective_strings),
            "max_pairwise_jaccard": max_jaccard,
            "top_similar_pairs": pairs[:5],
            "transcripts_with_repeated_doctor_line_3plus": repeated_doc_count,
        }

    return report


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Report variety statistics for transcripts.jsonl.")
    parser.add_argument("--data", default=str(DEFAULT_DATA_PATH), help="Path to transcripts.jsonl")
    args = parser.parse_args(argv)
    report = analyze_variety(args.data)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
