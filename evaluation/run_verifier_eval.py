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


def _load_extraction_cache(path: Path) -> Dict[str, Dict[str, Any]]:
    cache: Dict[str, Dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        rid = obj.get("id")
        if rid:
            cache[str(rid)] = obj.get("pred") or {}
    return cache


def run_verifier_evaluation(
    data_path: Path,
    variant: str,
    output_path: Path,
    seed: int = 42,
    split: str = "dev",
    sections: Optional[List[str]] = None,
    extraction_cache_path: Optional[Path] = None,
) -> Dict[str, Any]:
    warn_if_test_split(split)
    records = load_transcripts(data_path, split=split)
    ext_cache: Optional[Dict[str, Dict[str, Any]]] = None
    if extraction_cache_path is not None:
        ext_cache = _load_extraction_cache(Path(extraction_cache_path))
        records = [r for r in records if r["id"] in ext_cache]
        lang_counts: Dict[str, int] = {}
        for r in records:
            lang = str(r.get("language") or "unknown")
            lang_counts[lang] = lang_counts.get(lang, 0) + 1
        print(f"Loaded {len(records)} cached transcripts by language: {dict(sorted(lang_counts.items()))}")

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
    skipped_invalid = 0
    fp_lang_counts: Dict[str, List[int]] = {}
    fp_sec_counts: Dict[str, List[int]] = {}
    items: List[Dict[str, Any]] = []
    by_error_type: Dict[str, Dict[str, Any]] = {
        et: {"total": 0, "detected": 0, "detection_rate": 0.0} for et in active_error_types
    }

    for rec_idx, rec in enumerate(records):
        transcript = rec["transcript"]
        lang = str(rec.get("language") or "unknown")
        ext_source = ext_cache[rec["id"]] if ext_cache is not None else rec["gold"]
        clinical_data = build_clinical_extraction(ext_source)

        # 1. Clean note false-positive check
        clean_soap = build_soap_draft(rec["gold_soap"])
        clean_res: VerificationResults = verify_fn(transcript, clinical_data, clean_soap)
        for c in clean_res.claims:
            sec = c.section.lower()
            if sec not in active_sections:
                continue
            clean_claims_total += 1
            is_fp = c.status in {"unsupported", "conflicting"}
            if is_fp:
                clean_claims_flagged += 1
            lang_pair = fp_lang_counts.setdefault(lang, [0, 0])
            lang_pair[1] += 1
            if is_fp:
                lang_pair[0] += 1
            sec_pair = fp_sec_counts.setdefault(sec, [0, 0])
            sec_pair[1] += 1
            if is_fp:
                sec_pair[0] += 1
            items.append({
                "id": rec["id"],
                "language": lang,
                "section": c.section,
                "claim": c.claim,
                "error_type": "clean",
                "expected_flag": False,
                "injected": False,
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
            if target_section == "skipped_invalid" or not injected_claim:
                skipped_invalid += 1
                continue
            perturbed_soap = build_soap_draft(perturbed_dict)
            res: VerificationResults = verify_fn(transcript, clinical_data, perturbed_soap)

            pert_items: List[Dict[str, Any]] = []
            matched_any = False
            for c in res.claims:
                is_target = _claim_matches_injected(c.claim, injected_claim)
                if is_target:
                    matched_any = True
                it = {
                    "id": rec["id"],
                    "language": lang,
                    "section": c.section,
                    "claim": c.claim,
                    "error_type": etype,
                    "expected_flag": bool(is_target),
                    "injected": bool(is_target),
                    "status": c.status,
                    "evidence": c.evidence,
                }
                pert_items.append(it)
            if not matched_any:
                pert_items.append({
                    "id": rec["id"],
                    "language": lang,
                    "section": target_section,
                    "claim": injected_claim,
                    "error_type": etype,
                    "expected_flag": True,
                    "injected": True,
                    "status": "not_split",
                    "evidence": None,
                })
            items.extend(pert_items)

            # Detection computed strictly from injected claims
            is_detected = any(
                it["injected"] and it["status"] in {"unsupported", "conflicting"}
                for it in pert_items
            )
            by_error_type[etype]["total"] += 1
            if is_detected:
                by_error_type[etype]["detected"] += 1

    for etype, stats in by_error_type.items():
        stats["detection_rate"] = detection_rate(stats["detected"], stats["total"])
        stats["detection_ci"] = list(wilson_interval(stats["detected"], stats["total"]))

    fp_by_language = {
        lang: {
            "k": pair[0],
            "n": pair[1],
            "rate": false_positive_rate(pair[0], pair[1]),
            "ci": list(wilson_interval(pair[0], pair[1])),
        }
        for lang, pair in sorted(fp_lang_counts.items())
    }
    fp_by_section = {
        sec: {
            "k": pair[0],
            "n": pair[1],
            "rate": false_positive_rate(pair[0], pair[1]),
            "ci": list(wilson_interval(pair[0], pair[1])),
        }
        for sec, pair in sorted(fp_sec_counts.items())
    }

    meta = get_run_metadata()
    gold_keys = ("symptoms", "medications", "allergies", "negative_findings", "diagnoses", "plan")
    if ext_cache is not None:
        meta["extraction"] = "llm-cache"
    elif records and all(all(not rec.get("gold", {}).get(k) for k in gold_keys) for rec in records):
        meta["extraction"] = "none (transcript matching tier only)"
    if sections:
        meta["sections"] = sorted(active_sections)

    payload = {
        "variant": variant,
        "split": split,
        "dataset": str(data_path),
        "sample_count": len(records),
        "n_transcripts": len(records),
        "skipped_invalid": skipped_invalid,
        "clean_claims_total": clean_claims_total,
        "clean_claims_flagged": clean_claims_flagged,
        "overall_false_positive_rate": false_positive_rate(clean_claims_flagged, clean_claims_total),
        "overall_false_positive_ci": list(wilson_interval(clean_claims_flagged, clean_claims_total)),
        "fp_by_language": fp_by_language,
        "fp_by_section": fp_by_section,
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
    parser.add_argument(
        "--extraction-cache",
        default=None,
        help="Optional JSONL extraction cache; skips transcripts not in cache and uses cached LLM extractions.",
    )
    args = parser.parse_args()

    sections = [s.strip() for s in args.sections.split(",") if s.strip()] if args.sections else None
    ext_cache_path = Path(args.extraction_cache) if args.extraction_cache else None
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
        extraction_cache_path=ext_cache_path,
    )
    print(f"Wrote verifier evaluation results to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
