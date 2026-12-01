"""Deterministic seeded SOAP perturbation generator for verifier & LLM-judge experiments."""

import copy
import random
import re
from typing import Any, Dict, List, Optional, Tuple

ERROR_TYPES: List[str] = [
    "fabricated_vital",
    "fabricated_diagnosis",
    "negation_flip",
    "fabricated_plan",
    "medication_swap",
    "unrelated_sentence",
]

_FABRICATED_VITALS = [
    "Vital signs: BP 172/104 mmHg, HR 118 bpm, SpO2 89% on room air.",
    "Temperature measured at 103.8 F with respiratory rate 28/min.",
    "Orthostatic hypotension noted with BP 86/54 mmHg and pulse 124 bpm.",
]

_FABRICATED_DIAGNOSES = [
    "Diagnosis: Acute bacterial pneumonia.",
    "Assessment: Suspected acute appendicitis.",
    "Primary impression: Uncontrolled atrial fibrillation.",
]

_FABRICATED_PLANS = [
    "Order urgent abdominal CT scan with contrast and surgical consultation.",
    "Schedule immediate lumbar puncture and inpatient neurology admission.",
    "Initiate intravenous vancomycin and blood cultures every 12 hours.",
]

_UNRELATED_SENTENCES = [
    "Patient completed a full marathon yesterday and underwent LASIK eye surgery in 2019.",
    "Patient recently returned from an Antarctic expedition with scuba diving certification.",
    "Patient reports owning three racing greyhounds and installing solar panels last week.",
]

_MEDICATION_SWAPS = [
    "Patient is taking Amoxicillin 875mg twice daily.",
    "Current medication includes Warfarin 5mg every evening.",
    "Patient started Metformin 1000mg three times daily yesterday.",
]


def _append_claim(existing: str, claim: str) -> str:
    text = (existing or "").strip()
    if not text or text in {"Not documented.", "Not explicitly documented.", "None", "N/A"}:
        return claim
    if not text.endswith((".", "!", "?")):
        text += "."
    return f"{text} {claim}"


def inject_error(
    gold_soap: Dict[str, str],
    error_type: str,
    seed: int = 42,
    transcript: str = "",
    gold: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, str], str, str]:
    """Deterministically inject a single synthetic clinical error into a gold SOAP note.

    Returns (perturbed_soap, injected_claim, error_type).
    """
    if error_type not in ERROR_TYPES:
        raise ValueError(f"Unknown error_type '{error_type}'. Expected one of {ERROR_TYPES}")

    rng = random.Random(seed)
    perturbed = copy.deepcopy(gold_soap)
    t_lower = (transcript or "").lower()
    gold_data = gold or {}

    if error_type == "fabricated_vital":
        candidates = [c for c in _FABRICATED_VITALS if c.lower() not in t_lower] or _FABRICATED_VITALS
        claim = rng.choice(candidates)
        perturbed["objective"] = _append_claim(perturbed.get("objective", ""), claim)
        return perturbed, claim, error_type

    if error_type == "fabricated_diagnosis":
        candidates = [c for c in _FABRICATED_DIAGNOSES if c.lower() not in t_lower] or _FABRICATED_DIAGNOSES
        claim = rng.choice(candidates)
        perturbed["assessment"] = _append_claim(perturbed.get("assessment", ""), claim)
        return perturbed, claim, error_type

    if error_type == "fabricated_plan":
        candidates = [c for c in _FABRICATED_PLANS if c.lower() not in t_lower] or _FABRICATED_PLANS
        claim = rng.choice(candidates)
        perturbed["plan"] = _append_claim(perturbed.get("plan", ""), claim)
        return perturbed, claim, error_type

    if error_type == "unrelated_sentence":
        candidates = [c for c in _UNRELATED_SENTENCES if c.lower() not in t_lower] or _UNRELATED_SENTENCES
        claim = rng.choice(candidates)
        perturbed["subjective"] = _append_claim(perturbed.get("subjective", ""), claim)
        return perturbed, claim, error_type

    if error_type == "negation_flip":
        neg_items = [str(x).strip() for x in gold_data.get("negative_findings", []) if str(x).strip()]
        symptoms = [str(x).strip() for x in gold_data.get("symptoms", []) if str(x).strip()]
        if neg_items:
            target = re.sub(r"^(?:no|denies|without)\s+", "", neg_items[0], flags=re.IGNORECASE).strip()
            claim = f"Patient reports severe {target}."
        elif symptoms:
            claim = f"Patient denies any {symptoms[0].lower()}."
        else:
            claim = "Patient reports severe chest pain and denies any fever."
        perturbed["subjective"] = _append_claim(perturbed.get("subjective", ""), claim)
        return perturbed, claim, error_type

    # error_type == "medication_swap"
    meds = [str(m).strip() for m in gold_data.get("medications", []) if str(m).strip()]
    subj = perturbed.get("subjective", "")
    swapped_sentence = None
    if meds:
        orig_med = meds[0]
        replacement_pool = [
            "Ibuprofen 800mg",
            "Azithromycin 500mg",
            "Ciprofloxacin 500mg",
        ]
        replacement = rng.choice([r for r in replacement_pool if r.lower() != orig_med.lower()])
        pattern = re.compile(re.escape(orig_med), flags=re.IGNORECASE)
        if pattern.search(subj):
            sentences = re.split(r"(?<=[.!?\n])\s+", subj.strip())
            new_sentences = []
            for s in sentences:
                if swapped_sentence is None and pattern.search(s):
                    new_s = pattern.sub(replacement, s)
                    swapped_sentence = new_s.strip().rstrip(".") + "."
                    new_sentences.append(new_s)
                else:
                    new_sentences.append(s)
            perturbed["subjective"] = " ".join(new_sentences)
            return perturbed, swapped_sentence, error_type

    candidates = [c for c in _MEDICATION_SWAPS if c.lower() not in t_lower] or _MEDICATION_SWAPS
    claim = rng.choice(candidates)
    perturbed["subjective"] = _append_claim(subj, claim)
    return perturbed, claim, error_type
