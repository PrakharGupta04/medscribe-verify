"""Offline verifier evaluation: clean false-positive rate and seeded error detection rate."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.schemas.consultation import (
    ClinicalExtraction,
    ExtractedAllergy,
    ExtractedMedication,
    ExtractedSymptom,
    SoapDraft,
    VerificationResults,
)
from backend.app.services.verification_service import verify_soap_claims as current_verify
from evaluation.common import get_run_metadata, warn_if_test_split
from evaluation.inject_errors import ERROR_TYPES, inject_error
from evaluation.legacy.baseline_verification import verify_soap_claims as baseline_verify
from evaluation.legacy.verification_v1 import verify_soap_claims as v1_verify
from evaluation.loader import load_transcripts
from evaluation.metrics import detection_rate, false_positive_rate, normalize_term, wilson_interval


def build_clinical_extraction(gold: Dict[str, Any]) -> ClinicalExtraction:
    return ClinicalExtraction(
        symptoms=[ExtractedSymptom(name=str(s)) for s in gold.get("symptoms", [])],
        medications=[ExtractedMedication(name=str(m)) for m in gold.get("medications", [])],
        allergies=[ExtractedAllergy(substance=str(a)) for a in gold.get("allergies", [])],
        negative_findings=[str(n) for n in gold.get("negative_findings", [])],
        diagnoses=[str(d) for d in gold.get("diagnoses", [])],
        plan=[str(p) for p in gold.get("plan", [])],
    )


def build_soap_draft(soap_dict: Dict[str, str]) -> SoapDraft:
    return SoapDraft(
        subjective=soap_dict["subjective"],
        objective=soap_dict["objective"],
        assessment=soap_dict["assessment"],
        plan=soap_dict["plan"],
    )


def _claim_matches_injected(claim_text: str, injected_claim: str) -> bool:
    nc = normalize_term(claim_text)
    ni = normalize_term(injected_claim)
    if not nc or not ni:
        return False
    if nc in ni or ni in nc:
        return True
    c_tokens = set(nc.split())
    i_tokens = set(ni.split())
    if not i_tokens:
        return False
    overlap = len(c_tokens & i_tokens) / max(1, min(len(c_tokens), len(i_tokens)))
    return overlap >= 0.6


ALL_SECTIONS = ("subjective", "objective", "assessment", "plan")
ERROR_TYPE_SECTION: Dict[str, str] = {
    "fabricated_vital": "objective",
    "fabricated_diagnosis": "assessment",
    "negation_flip": "subjective",
    "fabricated_plan": "plan",
    "medication_swap": "subjective",
    "unrelated_sentence": "subjective",
}


def run_verifier_evaluation(
    data_path: Path,
    variant: str,
    output_path: Path,
    seed: int = 42,
    split: str = "dev",
    sections: Optional[List[str]] = None,
) -> Dict[str, Any]:
    warn_if_test_split(split)
    records = load_transcripts(data_path, split=split)
    if variant == "baseline":
        verify_fn = baseline_verify
    elif variant == "v1":
        verify_fn = v1_verify
    else:
        verify_fn = current_verify

    if sections:
        active_sections = {s.strip().lower() for s in sections if s.strip()}
        invalid = active_sections - set(ALL_SECTIONS)
        if invalid:
            raise ValueError(f"Invalid sections {sorted(invalid)}; expected subset of {ALL_SECTIONS}")
    else:
        active_sections = set(ALL_SECTIONS)

    active_error_types = [
        et for et in ERROR_TYPES if ERROR_TYPE_SECTION[et] in active_sections
    ]

    clean_claims_total = 0
    clean_claims_flagged = 0
    items: List[Dict[str, Any]] = []
    by_error_type: Dict[str, Dict[str, Any]] = {
        et: {"total": 0, "detected": 0, "detection_rate": 0.0} for et in active_error_types
    }

    for rec_idx, rec in enumerate(records):
        transcript = rec["transcript"]
        clinical_data = build_clinical_extraction(rec["gold"])

        # 1. Clean note false-positive check
        clean_soap = build_soap_draft(rec["gold_soap"])
        clean_res: VerificationResults = verify_fn(transcript, clinical_data, clean_soap)
        for c in clean_res.claims:
            if c.section.lower() not in active_sections:
                continue
            clean_claims_total += 1
            if c.status in {"unsupported", "conflicting"}:
                clean_claims_flagged += 1
            items.append({
                "id": rec["id"],
                "section": c.section,
                "claim": c.claim,
                "error_type": "clean",
                "expected_flag": False,
                "status": c.status,
                "evidence": c.evidence,
            })

        # 2. Seeded perturbation detection per error type
        for et_idx, etype in enumerate(active_error_types):
            case_seed = seed + (rec_idx * 100) + et_idx
            perturbed_dict, injected_claim, target_section = inject_error(
                rec["gold_soap"],
                etype,
                seed=case_seed,
                transcript=transcript,
                gold=rec["gold"],
            )
            perturbed_soap = build_soap_draft(perturbed_dict)
            res: VerificationResults = verify_fn(transcript, clinical_data, perturbed_soap)
            flagged = [c for c in res.claims if c.status in {"unsupported", "conflicting"}]
            is_detected = any(_claim_matches_injected(c.claim, injected_claim) for c in flagged)

            matched_any = False
            for c in res.claims:
                is_target = _claim_matches_injected(c.claim, injected_claim)
                if is_target:
                    matched_any = True
                    items.append({
                        "id": rec["id"],
                        "section": c.section,
                        "claim": c.claim,
                        "error_type": etype,
                        "expected_flag": True,
                        "status": c.status,
                        "evidence": c.evidence,
                    })
            if not matched_any:
                items.append({
                    "id": rec["id"],
                    "section": target_section,
                    "claim": injected_claim,
                    "error_type": etype,
                    "expected_flag": True,
                    "status": "not_split",
                    "evidence": None,
                })

            by_error_type[etype]["total"] += 1
            if is_detected:
                by_error_type[etype]["detected"] += 1

    for etype, stats in by_error_type.items():
        stats["detection_rate"] = detection_rate(stats["detected"], stats["total"])
        stats["detection_ci"] = list(wilson_interval(stats["detected"], stats["total"]))

    meta = get_run_metadata()
    gold_keys = ("symptoms", "medications", "allergies", "negative_findings", "diagnoses", "plan")
    if records and all(all(not rec.get("gold", {}).get(k) for k in gold_keys) for rec in records):
        meta["extraction"] = "none (transcript matching tier only)"
    if sections:
        meta["sections"] = sorted(active_sections)

    payload = {
        "variant": variant,
        "split": split,
        "dataset": str(data_path),
        "sample_count": len(records),
        "clean_claims_total": clean_claims_total,
        "clean_claims_flagged": clean_claims_flagged,
        "overall_false_positive_rate": false_positive_rate(clean_claims_flagged, clean_claims_total),
        "overall_false_positive_ci": list(wilson_interval(clean_claims_flagged, clean_claims_total)),
        "by_error_type": by_error_type,
        "items": items,
        "metadata": meta,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate baseline vs current SOAP claim verifier.")
    parser.add_argument(
        "--variant",
        choices=["baseline", "v1", "current"],
        required=True,
        help="Which verifier implementation to run.",
    )
    parser.add_argument(
        "--data",
        default=str(REPO_ROOT / "evaluation" / "data" / "transcripts.jsonl"),
        help="Path to transcripts JSONL dataset.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output JSON path (default: evaluation/results/verifier_<variant>_<split>.json).",
    )
    parser.add_argument("--seed", type=int, default=42, help="Base random seed for error injection.")
    parser.add_argument(
        "--split",
        choices=["dev", "test", "all"],
        default="dev",
        help="Dataset split to evaluate (default: dev).",
    )
    parser.add_argument(
        "--sections",
        default=None,
        help="Comma-separated SOAP sections to evaluate (default: all sections).",
    )
    args = parser.parse_args()

    sections = [s.strip() for s in args.sections.split(",") if s.strip()] if args.sections else None
    out = (
        Path(args.output)
        if args.output
        else REPO_ROOT / "evaluation" / "results" / f"verifier_{args.variant}_{args.split}.json"
    )
    run_verifier_evaluation(
        Path(args.data),
        args.variant,
        out,
        seed=args.seed,
        split=args.split,
        sections=sections,
    )
    print(f"Wrote verifier evaluation results to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
