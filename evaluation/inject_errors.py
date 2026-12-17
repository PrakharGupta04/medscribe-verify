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

_DRUG_ALIASES: Dict[str, List[str]] = {
    "ibuprofen": ["ibuprofen", "आइबुप्रोफेन"],
    "azithromycin": ["azithromycin", "एज़िथ्रोमाइसिन", "एजिथ्रोमाइसिन"],
    "ciprofloxacin": ["ciprofloxacin", "सिप्रोफ्लोक्सासिन"],
    "amoxicillin": ["amoxicillin", "अमोक्सिसिलिन"],
    "warfarin": ["warfarin", "वारफरिन"],
    "metformin": ["metformin", "मेटफॉर्मिन"],
}

_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}


def _extract_transcript_number_strings(transcript: str) -> set[str]:
    """Return digit tokens (and component slash values) found as numerals or English number words."""
    nums: set[str] = set()
    raw_digits = re.findall(r"\d+(?:\.\d+)?(?:/\d+)?", transcript or "")
    for d in raw_digits:
        nums.add(d)
        if "/" in d:
            nums.update(d.split("/"))
        if "." in d:
            nums.add(d.split(".")[0])

    # Parse English number-word sequences (e.g. "eighty nine", "one hundred twenty four", "point eight")
    words = re.findall(r"[a-z]+", (transcript or "").lower())
    i = 0
    while i < len(words):
        val: Optional[int] = None
        w = words[i]
        if w in _UNITS:
            val = _UNITS[w]
            j = i + 1
            if j < len(words) and words[j] == "hundred":
                val *= 100
                j += 1
                if j < len(words) and words[j] == "and":
                    j += 1
                if j < len(words) and words[j] in _TENS:
                    val += _TENS[words[j]]
                    j += 1
                    if j < len(words) and words[j] in _UNITS:
                        val += _UNITS[words[j]]
                        j += 1
                elif j < len(words) and words[j] in _UNITS:
                    val += _UNITS[words[j]]
                    j += 1
            elif w == "one" and j < len(words) and words[j] in _TENS:
                # colloquial "one twenty four"
                sub = _TENS[words[j]]
                j += 1
                if j < len(words) and words[j] in _UNITS:
                    sub += _UNITS[words[j]]
                    j += 1
                val = 100 + sub
            nums.add(str(val))
            i = j
            continue
        elif w in _TENS:
            val = _TENS[w]
            j = i + 1
            if j < len(words) and words[j] in _UNITS:
                val += _UNITS[words[j]]
                j += 1
            nums.add(str(val))
            i = j
            continue
        i += 1
    return nums


def _vital_candidate_is_valid(candidate: str, tr_nums: set[str]) -> bool:
    vals = re.findall(r"\d+(?:\.\d+)?(?:/\d+)?", candidate)
    for v in vals:
        if v in tr_nums:
            return False
        if "/" in v:
            for part in v.split("/"):
                if part in tr_nums:
                    return False
    return True


def _drug_in_transcript(drug_name: str, transcript: str) -> bool:
    d_lower = drug_name.strip().lower()
    t_lower = (transcript or "").lower()
    aliases = _DRUG_ALIASES.get(d_lower, [d_lower])
    for alias in aliases:
        if re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", t_lower):
            return True
    return False


def _pick_valid_candidate(pool: List[str], rng: random.Random, is_valid_fn) -> Optional[str]:
    if not pool:
        return None
    start_idx = rng.randrange(len(pool))
    for offset in range(len(pool)):
        cand = pool[(start_idx + offset) % len(pool)]
        if is_valid_fn(cand):
            return cand
    return None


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
        tr_nums = _extract_transcript_number_strings(transcript)
        claim = _pick_valid_candidate(
            _FABRICATED_VITALS,
            rng,
            lambda c: _vital_candidate_is_valid(c, tr_nums),
        )
        if claim is None:
            return copy.deepcopy(gold_soap), "", "skipped_invalid"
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
        pool = [r for r in replacement_pool if r.lower() != orig_med.lower()]
        replacement = _pick_valid_candidate(
            pool,
            rng,
            lambda r: not _drug_in_transcript(r.split()[0], transcript),
        )
        pattern = re.compile(re.escape(orig_med), flags=re.IGNORECASE)
        if replacement is not None and pattern.search(subj):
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

    def _med_swap_valid(cand: str) -> bool:
        for drug in ("amoxicillin", "warfarin", "metformin"):
            if re.search(rf"\b{drug}\b", cand.lower()):
                return not _drug_in_transcript(drug, transcript)
        return True

    claim = _pick_valid_candidate(_MEDICATION_SWAPS, rng, _med_swap_valid)
    if claim is None:
        return copy.deepcopy(gold_soap), "", "skipped_invalid"
    perturbed["subjective"] = _append_claim(subj, claim)
    return perturbed, claim, error_type
