"""Strict schema and clinical-grounding validator for evaluation/data/transcripts.jsonl."""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evaluation.loader import (
    REQUIRED_GOLD_KEYS,
    REQUIRED_SOAP_KEYS,
    REQUIRED_TOP_KEYS,
    VALID_LANGUAGES,
)

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
URDU_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")

SENTINELS = {
    "objective": "Not documented.",
    "assessment": "Not explicitly documented.",
    "plan": "Not documented.",
}

NEAR_SENTINEL_PREFIXES = (
    "none",
    "n/a",
    "na",
    "nil",
    "not documented",
    "not explicitly documented",
    "not mentioned",
    "no objective",
    "no physical",
    "no exam",
    "no diagnosis",
    "no explicit diagnosis",
    "no assessment",
    "no plan",
    "not stated",
)

ROMAN_HINDI_CUES = {
    "hai", "hain", "mujhe", "mera", "meri", "mere", "aap", "aapko", "kya",
    "nahi", "nahin", "bukhar", "dard", "din", "se", "mein", "me", "ko",
    "dawai", "dawa", "takleef", "khansi", "gale", "pet", "sar", "sir",
    "ulti", "chakkar", "haan", "ji", "raha", "rahi", "rahe", "bahut",
    "thoda", "kuch", "bhi", "subah", "shaam", "raat", "aaram", "pehle",
    "baad", "toh", "aur", "par", "hota", "hoti", "lag", "diya", "lijiye",
    "lena", "dikhaiye", "ka", "ki", "ke", "theek", "bataiye", "kab",
    "pichle", "hafte", "mahine", "tez", "kam", "saas", "jalan", "sujan",
    "khana", "peena", "neend", "khujli", "chhilka", "chakatte", "dast",
}

EXCLUSIVE_HINGLISH_CUES = {
    "hai", "hain", "mujhe", "aapko", "bukhar", "takleef", "dawai",
    "khansi", "chakkar", "ulti", "nahi", "nahin", "haan", "raha",
    "rahi", "kya", "gale", "pichle", "hafte", "subah", "shaam",
}

SOAP_BOILERPLATE_WORDS = {
    "the", "and", "for", "with", "from", "that", "this", "are", "was", "were",
    "has", "have", "had", "not", "any", "been", "they", "there", "their",
    "patient", "doctor", "clinician", "reports", "reported", "denies", "denied",
    "states", "stated", "takes", "taking", "took", "uses", "using", "allergic",
    "allergy", "allergies", "documented", "explicitly", "noted", "advised",
    "prescribed", "prescription", "recommends", "recommended", "vital", "vitals",
    "signs", "exam", "examination", "physical", "diagnosis", "diagnosed",
    "impression", "assessment", "plan", "subjective", "objective", "likely",
    "suspected", "possible", "clinical", "self", "speculation", "unconfirmed",
    "history", "current", "currently", "today", "ago", "since", "last", "past",
    "day", "days", "week", "weeks", "month", "months", "hour", "hours",
    "daily", "twice", "once", "times", "morning", "evening", "night",
    "per", "oral", "tablet", "tab", "capsule", "syrup", "drops", "mg",
    "continued", "continue", "confirms", "confirmed", "start", "started",
    "follow", "followup", "later", "earlier", "initially", "subsequently",
    "corrected", "clarified", "mild", "moderate", "severe", "high", "low",
    "also", "but", "yet", "only", "about", "approx", "approximately", "no",
    "take", "apply", "drink", "needed", "suspects", "worries", "causing",
    "visit", "late", "before", "after", "then", "along", "across", "both",
    "medication", "medications", "medicine", "denying", "mentions", "stating",
    "claiming", "other", "between", "into", "during", "upon",
}

NUMBER_EQUIV = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "ek": "1", "do": "2", "teen": "3", "char": "4", "chaar": "4", "paanch": "5",
    "chhe": "6", "saat": "7", "aath": "8", "nau": "9", "das": "10",
    "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5",
    "पाँच": "5", "छह": "6", "सात": "7", "आठ": "8", "नौ": "9", "दस": "10",
}


def _phrase_in_text(phrase: str, text: str) -> bool:
    p = (phrase or "").strip()
    if not p or not text:
        return False
    if p.isascii():
        return bool(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", text, flags=re.IGNORECASE))
    # Devanagari/Unicode-safe boundary check (handles combining vowel matras cleanly)
    escaped = re.escape(p.lower())
    pattern = rf"(?:^|[\s.,!?;:()\"'\-—।]){escaped}(?:$|[\s.,!?;:()\"'\-—।])"
    return bool(re.search(pattern, text.lower()))


def _normalize_lookup(mapping: Any, key: str) -> List[str]:
    if not isinstance(mapping, dict):
        return []
    val = mapping.get(key)
    if val is None:
        key_l = key.lower()
        for k, v in mapping.items():
            if str(k).lower() == key_l:
                val = v
                break
    if val is None:
        return []
    if isinstance(val, str):
        return [val] if val.strip() else []
    if isinstance(val, list):
        return [str(x) for x in val if str(x).strip()]
    return []


def _extract_tokens(text: str) -> Set[str]:
    tokens = set(re.findall(r"[a-z0-9]+(?:/[a-z0-9]+)?", text.lower()))
    expanded: Set[str] = set()
    for tok in tokens:
        expanded.add(tok)
        if "/" in tok:
            expanded.update(tok.split("/"))
        if tok in NUMBER_EQUIV:
            expanded.add(NUMBER_EQUIV[tok])
    # Also map Devanagari tokens in text if present for numeric matches
    for raw_tok in text.split():
        cleaned = raw_tok.strip(".,!?;:()\"'—-।")
        if cleaned in NUMBER_EQUIV:
            expanded.add(NUMBER_EQUIV[cleaned])
    return expanded


def validate_record(rec: Dict[str, Any], line_num: int, seen_ids: Set[str]) -> List[str]:
    errors: List[str] = []
    rec_id = rec.get("id") if isinstance(rec.get("id"), str) and rec.get("id", "").strip() else f"line-{line_num}"

    def add_err(msg: str) -> None:
        errors.append(f"[{rec_id}] {msg}")

    for key in REQUIRED_TOP_KEYS:
        if key not in rec:
            add_err(f"Missing required field '{key}'")

    if not isinstance(rec.get("id"), str) or not rec["id"].strip():
        add_err("Field 'id' must be a non-empty string")
    elif rec["id"] in seen_ids:
        add_err(f"Duplicate id '{rec['id']}'")
    else:
        seen_ids.add(rec["id"])

    lang = rec.get("language")
    if lang not in VALID_LANGUAGES:
        add_err(f"Invalid language '{lang}' (expected one of {sorted(VALID_LANGUAGES)})")

    split_val = rec.get("split")
    if split_val is not None and split_val not in {"dev", "test"}:
        add_err(f"Invalid split '{split_val}' (expected 'dev' or 'test')")

    transcript = rec.get("transcript")
    if not isinstance(transcript, str) or not transcript.strip():
        add_err("Field 'transcript' must be a non-empty string")
        return errors

    # (f) Role prefixes on every line
    lines = [ln.strip() for ln in transcript.splitlines() if ln.strip()]
    if not lines:
        add_err("Transcript has no non-empty turns")
    for idx, line in enumerate(lines, start=1):
        if not (line.startswith("Doctor:") or line.startswith("Patient:")):
            add_err(f"Missing 'Doctor:'/'Patient:' role prefix on line {idx}: '{line[:40]}'")
        else:
            utterance = line.split(":", 1)[1].strip()
            if not utterance:
                add_err(f"Empty utterance after role prefix on line {idx}")

    # (e) Script matches language label
    # Strip role prefixes before inspecting script/language tokens
    body_text = "\n".join(
        ln.split(":", 1)[1].strip() if (ln.startswith("Doctor:") or ln.startswith("Patient:")) else ln
        for ln in lines
    )
    has_deva = bool(DEVANAGARI_RE.search(body_text))
    has_urdu = bool(URDU_ARABIC_RE.search(body_text))
    latin_tokens = set(re.findall(r"[a-z]+", body_text.lower()))

    if lang == "hi":
        if not has_deva:
            add_err("Language mismatch: language='hi' requires Devanagari script in transcript")
        if has_urdu:
            add_err("Language mismatch: Urdu/Arabic script detected in Hindi transcript")
    elif lang == "hinglish":
        if has_deva or has_urdu:
            add_err("Language mismatch: language='hinglish' must use Roman script (no Devanagari/Urdu)")
        if len(latin_tokens & ROMAN_HINDI_CUES) < 2:
            add_err("Language mismatch: language='hinglish' lacks Roman Hindi cues in transcript")
    elif lang == "en":
        if has_deva or has_urdu:
            add_err("Language mismatch: non-Latin script detected in English transcript")
        hing_hits = latin_tokens & EXCLUSIVE_HINGLISH_CUES
        if len(hing_hits) >= 2:
            add_err(f"Language mismatch: Roman Hindi tokens {sorted(hing_hits)} found in English transcript")

    gold = rec.get("gold")
    if not isinstance(gold, dict):
        add_err("Field 'gold' must be a dict")
        return errors
    for gkey in REQUIRED_GOLD_KEYS:
        if gkey not in gold or not isinstance(gold[gkey], list):
            add_err(f"Missing or invalid list field 'gold.{gkey}'")

    gold_soap = rec.get("gold_soap")
    if not isinstance(gold_soap, dict):
        add_err("Field 'gold_soap' must be a dict")
        return errors
    for skey in REQUIRED_SOAP_KEYS:
        if skey not in gold_soap or not isinstance(gold_soap[skey], str):
            add_err(f"Missing or invalid string field 'gold_soap.{skey}'")

    # (a) Every gold item grounded in transcript (directly, via synonyms, or via evidence mapping)
    evidence_map = rec.get("evidence", {})
    synonyms_map = rec.get("synonyms", {})
    grounded_english_tokens: Set[str] = set()

    for cat in REQUIRED_GOLD_KEYS:
        items = gold.get(cat, [])
        if not isinstance(items, list):
            continue
        for item in items:
            term = str(item).strip()
            if not term:
                add_err(f"Empty term in gold.{cat}")
                continue
            ev_phrases = _normalize_lookup(evidence_map, term)
            syn_phrases = _normalize_lookup(synonyms_map, term)
            candidates = ev_phrases + syn_phrases + [term]

            # If evidence is explicitly provided for term, require at least one evidence phrase in transcript
            if ev_phrases:
                if not any(_phrase_in_text(ep, transcript) for ep in ev_phrases):
                    add_err(
                        f"Evidence phrase(s) {ev_phrases} for gold.{cat} term '{term}' not found in transcript"
                    )
                else:
                    grounded_english_tokens.update(_extract_tokens(term))
                    for ep in ev_phrases:
                        grounded_english_tokens.update(_extract_tokens(ep))
            else:
                if not any(_phrase_in_text(cand, transcript) for cand in candidates):
                    add_err(
                        f"Gold term '{term}' in gold.{cat} not found in transcript (and no matching evidence/synonym)"
                    )
                else:
                    grounded_english_tokens.update(_extract_tokens(term))

    # Also allow any extra evidence/synonyms keys (e.g. for duration or objective vitals in hi/hinglish)
    if isinstance(evidence_map, dict):
        for k, v in evidence_map.items():
            phrases = [v] if isinstance(v, str) else (v if isinstance(v, list) else [])
            if any(_phrase_in_text(str(ph), transcript) for ph in phrases):
                grounded_english_tokens.update(_extract_tokens(str(k)))
                for ph in phrases:
                    grounded_english_tokens.update(_extract_tokens(str(ph)))
    if isinstance(synonyms_map, dict):
        for k, v in synonyms_map.items():
            phrases = [v] if isinstance(v, str) else (v if isinstance(v, list) else [])
            if any(_phrase_in_text(str(ph), transcript) for ph in phrases):
                grounded_english_tokens.update(_extract_tokens(str(k)))

    # (c) Exact sentinel checks on gold_soap
    subj = str(gold_soap.get("subjective", "")).strip()
    if not subj or subj.lower().rstrip(".") in {"none", "n/a", "not documented", "not explicitly documented"}:
        add_err("gold_soap.subjective must be non-empty patient-reported text, not a sentinel")

    for sec, exact_sentinel in SENTINELS.items():
        val = str(gold_soap.get(sec, "")).strip()
        val_lower = val.lower()
        if not val:
            add_err(f"gold_soap.{sec} is empty; expected '{exact_sentinel}' or documented content")
            continue
        if val != exact_sentinel:
            if val_lower == exact_sentinel.lower().rstrip(".") or any(
                val_lower == pref or val_lower == f"{pref}." for pref in NEAR_SENTINEL_PREFIXES
            ):
                add_err(
                    f"Non-exact sentinel in gold_soap.{sec}: '{val}' (expected exact '{exact_sentinel}')"
                )

    # Sentinel consistency against gold diagnoses and plan
    if isinstance(gold.get("diagnoses"), list):
        if len(gold["diagnoses"]) == 0 and gold_soap.get("assessment", "").strip() != SENTINELS["assessment"]:
            add_err(
                f"gold.diagnoses is empty so gold_soap.assessment must be '{SENTINELS['assessment']}'"
            )
        if len(gold["diagnoses"]) > 0 and gold_soap.get("assessment", "").strip() == SENTINELS["assessment"]:
            add_err("gold.diagnoses is non-empty so gold_soap.assessment cannot be the sentinel")
    if isinstance(gold.get("plan"), list):
        if len(gold["plan"]) == 0 and gold_soap.get("plan", "").strip() != SENTINELS["plan"]:
            add_err(f"gold.plan is empty so gold_soap.plan must be '{SENTINELS['plan']}'")
        if len(gold["plan"]) > 0 and gold_soap.get("plan", "").strip() == SENTINELS["plan"]:
            add_err("gold.plan is non-empty so gold_soap.plan cannot be the sentinel")

    # (b) Non-sentinel gold_soap key content words must be grounded in transcript (+ verified gold/evidence)
    transcript_tokens = _extract_tokens(transcript)
    allowed_tokens = transcript_tokens | grounded_english_tokens

    for sec in REQUIRED_SOAP_KEYS:
        val = str(gold_soap.get(sec, "")).strip()
        if not val or (sec in SENTINELS and val == SENTINELS[sec]):
            continue
        sec_tokens = _extract_tokens(val)
        content_words = {
            t for t in sec_tokens
            if (len(t) >= 3 or any(ch.isdigit() for ch in t)) and t not in SOAP_BOILERPLATE_WORDS
        }
        missing = sorted(
            w for w in content_words
            if w not in allowed_tokens
            and NUMBER_EQUIV.get(w, w) not in allowed_tokens
            and not any(w in at or at in w for at in allowed_tokens if len(at) >= 4 and len(w) >= 4)
        )
        if missing:
            add_err(
                f"gold_soap.{sec} contains ungrounded content words not found in transcript/evidence: {missing}"
            )

    return errors


def validate_transcripts_file(path: Union[str, Path]) -> List[str]:
    file_path = Path(path)
    if not file_path.exists():
        return [f"Dataset file not found: {file_path}"]

    all_errors: List[str] = []
    seen_ids: Set[str] = set()
    for line_num, raw_line in enumerate(file_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError as exc:
            all_errors.append(f"[line-{line_num}] Invalid JSON: {exc}")
            continue
        if not isinstance(rec, dict):
            all_errors.append(f"[line-{line_num}] Expected JSON object")
            continue
        all_errors.extend(validate_record(rec, line_num, seen_ids))

    return all_errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate evaluation transcripts JSONL dataset.")
    parser.add_argument(
        "--data",
        default=str(REPO_ROOT / "evaluation" / "data" / "transcripts.jsonl"),
        help="Path to transcripts.jsonl",
    )
    args = parser.parse_args()

    errors = validate_transcripts_file(Path(args.data))
    if errors:
        for err in errors:
            print(err)
        print(f"Validation FAILED with {len(errors)} error(s).")
        return 1

    records_count = sum(
        1 for ln in Path(args.data).read_text(encoding="utf-8").splitlines() if ln.strip()
    )
    print(f"Validation PASSED: {records_count} record(s), 0 errors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
