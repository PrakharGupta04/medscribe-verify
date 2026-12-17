"""Convert ACI-Bench English clinical encounters to MedScribe evaluation JSONL format."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.services.verification_service import split_into_sentences

DEFAULT_ACI_ROOT = REPO_ROOT / "external_data" / "aci-bench"
DEFAULT_OUT_PATH = REPO_ROOT / "evaluation" / "data" / "external" / "aci_bench.jsonl"

SPLIT_FILES: Tuple[Tuple[str, str], ...] = (
    ("train", "train_full.json"),
    ("valid", "valid_full.json"),
    ("test1", "clinicalnlp_taskB_test1_full.json"),
    ("test2", "clinicalnlp_taskC_test2_full.json"),
    ("test3", "clef_taskC_test3_full.json"),
)

SUBJECTIVE_HEADINGS = {
    "CHIEF COMPLAINT",
    "CC",
    "HISTORY OF PRESENT ILLNESS",
    "HPI",
    "REVIEW OF SYSTEMS",
    "REVIEW OF SYMPTOMS",
    "SUBJECTIVE",
    "SOCIAL HISTORY",
    "MEDICAL HISTORY",
    "PAST HISTORY",
    "PAST MEDICAL HISTORY",
    "FAMILY HISTORY",
    "SURGICAL HISTORY",
    "PAST SURGICAL HISTORY",
    "BIRTH HISTORY",
    "MEDICATIONS",
    "CURRENT MEDICATIONS",
    "ALLERGIES",
}

OBJECTIVE_HEADINGS = {
    "PHYSICAL EXAM",
    "PHYSICAL EXAMINATION",
    "EXAM",
    "VITALS",
    "VITALS REVIEWED",
    "RESULTS",
    "OBJECTIVE",
    "EKG",
    "MSK",
    "RESPIRATORY",
}

UNMAPPED_HEADINGS = {
    "ASSESSMENT",
    "PLAN",
    "ASSESSMENT AND PLAN",
    "ASSESSMENT/PLAN",
    "IMPRESSION",
    "INSTRUCTIONS",
    "PATIENT INSTRUCTIONS",
    "PROCEDURE",
    "DIAGNOSIS",
    "DISPOSITION",
}

ALL_KNOWN_HEADINGS = SUBJECTIVE_HEADINGS | OBJECTIVE_HEADINGS | UNMAPPED_HEADINGS

SPEAKER_TAG_RE = re.compile(r"^\[([a-zA-Z0-9_]+)\]\s*(.*)$")


def convert_dialogue(raw_src: str) -> str:
    """Convert ACI-Bench '[doctor]'/'[patient]'/'[patient_guest]' dialogue lines keeping every turn."""
    lines_out: List[str] = []
    last_role = "Doctor"

    for raw_line in (raw_src or "").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        m = SPEAKER_TAG_RE.match(stripped)
        if m:
            tag = m.group(1).strip().lower()
            text = m.group(2).strip()
            if tag == "doctor":
                role = "Doctor"
            elif tag in {"patient", "patient_guest"}:
                role = "Patient"
            else:
                role = last_role
                text = stripped
            last_role = role
            if text:
                lines_out.append(f"{role}: {text}")
            else:
                lines_out.append(f"{role}: {stripped}")
        else:
            lines_out.append(f"{last_role}: {stripped}")

    return "\n".join(lines_out)


def _match_heading(line: str) -> Optional[Tuple[str, str]]:
    """If line starts a known clinical note heading, return (NORMALIZED_HEADING, trailing_content)."""
    stripped = line.strip()
    if not stripped or stripped.startswith(("•", "-", "*")):
        return None

    upper_no_colon = stripped.rstrip(":").strip().upper()
    if stripped.isupper() and upper_no_colon in ALL_KNOWN_HEADINGS:
        return upper_no_colon, ""

    if ":" in stripped:
        head_part, rest = stripped.split(":", 1)
        head_norm = head_part.strip().upper()
        if head_norm in ALL_KNOWN_HEADINGS:
            return head_norm, rest.strip()

    return None


def split_aci_note_sections(raw_note: str) -> Tuple[str, str]:
    """Extract joined Subjective and Objective text from an ACI-Bench note; exclude Assessment/Plan."""
    subj_lines: List[str] = []
    obj_lines: List[str] = []
    bucket: Optional[str] = None

    for raw_line in (raw_note or "").splitlines():
        stripped = raw_line.strip()
        if not stripped:
            continue
        matched = _match_heading(stripped)
        if matched is not None:
            heading, trailing = matched
            if heading in SUBJECTIVE_HEADINGS:
                bucket = "subjective"
                if trailing:
                    subj_lines.append(trailing)
            elif heading in OBJECTIVE_HEADINGS:
                bucket = "objective"
                if trailing:
                    obj_lines.append(trailing)
            else:
                bucket = None
            continue

        if bucket == "subjective":
            subj_lines.append(stripped)
        elif bucket == "objective":
            obj_lines.append(stripped)

    return "\n".join(subj_lines).strip(), "\n".join(obj_lines).strip()


def convert_aci_bench(
    aci_root: Path | str = DEFAULT_ACI_ROOT,
    output_path: Path | str = DEFAULT_OUT_PATH,
) -> Dict[str, Any]:
    """Read ACI-Bench challenge splits and write MedScribe schema records with split='test'."""
    root = Path(aci_root)
    jdir = root / "data" / "challenge_data_json"
    if not jdir.exists():
        raise FileNotFoundError(f"Missing ACI-Bench JSON directory: {jdir}")

    records: List[Dict[str, Any]] = []
    no_subj = 0
    no_obj = 0
    subj_sent_total = 0
    obj_sent_total = 0
    per_split: Dict[str, int] = {}

    for split_name, filename in SPLIT_FILES:
        fpath = jdir / filename
        if not fpath.exists():
            continue
        payload = json.loads(fpath.read_text(encoding="utf-8"))
        entries = payload.get("data", []) if isinstance(payload, dict) else payload
        per_split[split_name] = len(entries)

        for idx, item in enumerate(entries, start=1):
            transcript = convert_dialogue(item.get("src", ""))
            subj_raw, obj_raw = split_aci_note_sections(item.get("tgt", ""))

            if not subj_raw:
                no_subj += 1
            if not obj_raw:
                no_obj += 1

            subj_text = subj_raw if subj_raw else "Not documented."
            obj_text = obj_raw if obj_raw else "Not documented."

            if subj_raw:
                subj_sent_total += len(split_into_sentences(subj_raw))
            if obj_raw:
                obj_sent_total += len(split_into_sentences(obj_raw))

            records.append({
                "id": f"aci-{split_name}-{idx:03d}",
                "language": "en",
                "split": "test",
                "source_file": item.get("file", ""),
                "source_split": split_name,
                "transcript": transcript,
                "gold": {
                    "symptoms": [],
                    "medications": [],
                    "allergies": [],
                    "negative_findings": [],
                    "diagnoses": [],
                    "plan": [],
                },
                "gold_soap": {
                    "subjective": subj_text,
                    "objective": obj_text,
                    "assessment": "Not explicitly documented.",
                    "plan": "Not documented.",
                },
            })

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + ("\n" if records else ""),
        encoding="utf-8",
    )

    n = len(records)
    return {
        "encounters_written": n,
        "by_source_split": per_split,
        "no_subjective_count": no_subj,
        "no_objective_count": no_obj,
        "avg_subjective_sentences": round(subj_sent_total / n, 2) if n else 0.0,
        "avg_objective_sentences": round(obj_sent_total / n, 2) if n else 0.0,
        "output_path": str(out),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Convert ACI-Bench dataset to evaluation/data/external/aci_bench.jsonl.")
    parser.add_argument("--aci-root", default=str(DEFAULT_ACI_ROOT))
    parser.add_argument("--output", default=str(DEFAULT_OUT_PATH))
    args = parser.parse_args(argv)

    stats = convert_aci_bench(args.aci_root, args.output)
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
