"""Pure-Python evaluation metrics: extraction P/R/F1, rates, RTTM parser, DER, and role accuracy."""

import itertools
import math
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union


def normalize_term(term: str) -> str:
    """Normalize clinical term strings for set-based P/R/F1 comparison."""
    if not term:
        return ""
    cleaned = str(term).lower().strip()
    cleaned = re.sub(r"[^\w\s/\-]", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _to_normalized_set(items: Iterable[str]) -> Set[str]:
    result: Set[str] = set()
    for item in items:
        norm = normalize_term(item)
        if norm:
            result.add(norm)
    return result


def _prf_from_counts(tp: int, fp: int, fn: int) -> Dict[str, Any]:
    precision = tp / (tp + fp) if (tp + fp) > 0 else (1.0 if fn == 0 else 0.0)
    recall = tp / (tp + fn) if (tp + fn) > 0 else (1.0 if fp == 0 else 0.0)
    f1 = (
        (2 * precision * recall) / (precision + recall)
        if (precision + recall) > 0
        else 0.0
    )
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
    }


def prf1(gold_set: Iterable[str], pred_set: Iterable[str]) -> Dict[str, Any]:
    """Compute precision, recall, and F1 between a gold and predicted term collection."""
    g = _to_normalized_set(gold_set)
    p = _to_normalized_set(pred_set)
    tp = len(g & p)
    fp = len(p - g)
    fn = len(g - p)
    return _prf_from_counts(tp, fp, fn)


def micro_prf1(pairs: Iterable[Tuple[Iterable[str], Iterable[str]]]) -> Dict[str, Any]:
    """Compute micro-averaged precision, recall, and F1 over a sequence of (gold, pred) pairs."""
    total_tp = 0
    total_fp = 0
    total_fn = 0
    for gold_items, pred_items in pairs:
        g = _to_normalized_set(gold_items)
        p = _to_normalized_set(pred_items)
        total_tp += len(g & p)
        total_fp += len(p - g)
        total_fn += len(g - p)
    return _prf_from_counts(total_tp, total_fp, total_fn)


_LENIENT_STOPWORDS: Set[str] = {
    "the", "and", "for", "with", "from", "that", "this", "are", "was", "were",
    "has", "have", "had", "not", "any", "been", "they", "there", "their", "what",
    "when", "about", "more", "some", "also", "patient", "reports", "report",
    "denies", "stated", "states", "history", "noted",
}


def _content_tokens(norm_text: str) -> Set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", norm_text)
        if len(tok) > 2 and tok not in _LENIENT_STOPWORDS
    }


QUALIFIERS: Set[str] = {
    # Anatomical sites
    "chest", "abdominal", "stomach", "back", "throat", "ear", "eye",
    "head", "joint", "knee", "leg", "arm", "skin",
    # Severity qualifiers ("acute" and "chronic" intentionally excluded)
    "severe", "mild", "moderate", "high", "low",
}


def _containment_without_qualifiers(shorter: str, longer: str) -> bool:
    if not re.search(rf"\b{re.escape(shorter)}\b", longer):
        return False
    remainder = re.sub(rf"\b{re.escape(shorter)}\b", " ", longer, count=1)
    extra_words = set(re.findall(r"[a-z0-9]+", remainder))
    return not bool(extra_words & QUALIFIERS)


def lenient_match(gold_term: str, pred_term: str) -> bool:
    """Return True if normalized terms match by qualifier-safe containment or Jaccard >= 0.6 on content tokens."""
    g = normalize_term(gold_term)
    p = normalize_term(pred_term)
    if not g or not p:
        return False
    if g == p:
        return True
    if _containment_without_qualifiers(g, p) or _containment_without_qualifiers(p, g):
        return True
    g_tokens = _content_tokens(g)
    p_tokens = _content_tokens(p)
    if not g_tokens or not p_tokens:
        return False
    union = g_tokens | p_tokens
    if not union:
        return False
    return (len(g_tokens & p_tokens) / len(union)) >= 0.6


def prf1_lenient(gold_set: Iterable[str], pred_set: Iterable[str]) -> Dict[str, Any]:
    """Compute P/R/F1 using greedy one-to-one matching with lenient_match."""
    gold_list = sorted(_to_normalized_set(gold_set))
    pred_list = sorted(_to_normalized_set(pred_set))

    matched_golds: Set[int] = set()
    matched_preds: Set[int] = set()

    # Pass 1: exact normalized matches first to prevent suboptimal greedy steals
    pred_by_text: Dict[str, int] = {p: idx for idx, p in enumerate(pred_list)}
    for gi, g in enumerate(gold_list):
        pi = pred_by_text.get(g)
        if pi is not None and pi not in matched_preds:
            matched_golds.add(gi)
            matched_preds.add(pi)

    # Pass 2: greedy one-to-one lenient matching for remaining items
    for gi, g in enumerate(gold_list):
        if gi in matched_golds:
            continue
        for pi, p in enumerate(pred_list):
            if pi in matched_preds:
                continue
            if lenient_match(g, p):
                matched_golds.add(gi)
                matched_preds.add(pi)
                break

    tp = len(matched_golds)
    fp = len(pred_list) - tp
    fn = len(gold_list) - tp
    return _prf_from_counts(tp, fp, fn)


def micro_prf1_lenient(pairs: Iterable[Tuple[Iterable[str], Iterable[str]]]) -> Dict[str, Any]:
    """Compute lenient micro-averaged precision, recall, and F1 across (gold, pred) pairs."""
    total_tp = 0
    total_fp = 0
    total_fn = 0
    for gold_items, pred_items in pairs:
        res = prf1_lenient(gold_items, pred_items)
        total_tp += res["tp"]
        total_fp += res["fp"]
        total_fn += res["fn"]
    return _prf_from_counts(total_tp, total_fp, total_fn)


def detection_rate(detected: int, total: int) -> float:
    """Fraction of injected errors detected."""
    if total <= 0:
        return 0.0
    return round(detected / total, 6)


def false_positive_rate(false_positives: int, total_clean: int) -> float:
    """Fraction of clean items incorrectly flagged."""
    if total_clean <= 0:
        return 0.0
    return round(false_positives / total_clean, 6)


def wilson_interval(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    """Return Wilson score confidence interval (low, high) for k successes out of n."""
    if n <= 0:
        return (0.0, 0.0)
    k_clamped = max(0, min(int(k), int(n)))
    p = k_clamped / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = p + z2 / (2.0 * n)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n)
    low = max(0.0, (center - margin) / denom)
    high = min(1.0, (center + margin) / denom)
    return (round(low, 6), round(high, 6))


def role_accuracy(gold_roles: List[str], pred_roles: List[str]) -> float:
    """Compute fraction of exact role matches."""
    if not gold_roles or len(gold_roles) != len(pred_roles):
        if not gold_roles:
            return 0.0
    n = min(len(gold_roles), len(pred_roles))
    if n == 0:
        return 0.0
    correct = sum(
        1 for g, p in zip(gold_roles[:n], pred_roles[:n])
        if str(g).strip().lower() == str(p).strip().lower()
    )
    return round(correct / n, 6)


def parse_rttm(source: Union[str, Path]) -> List[Dict[str, Any]]:
    """Parse an RTTM file path or multiline RTTM text into speaker turns.

    Returns [{"start": float, "end": float, "speaker": str}, ...].
    """
    if isinstance(source, Path):
        text = source.read_text(encoding="utf-8")
    elif isinstance(source, str) and "\n" not in source and len(source) < 300 and Path(source).exists():
        text = Path(source).read_text(encoding="utf-8")
    else:
        text = str(source)

    turns: List[Dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        parts = line.split()
        if parts[0].upper() != "SPEAKER" or len(parts) < 8:
            continue
        start = float(parts[3])
        dur = float(parts[4])
        speaker = parts[7]
        if dur <= 0:
            continue
        turns.append({
            "start": start,
            "end": round(start + dur, 6),
            "speaker": speaker,
        })
    return turns


def compute_der(
    reference_turns: List[Dict[str, Any]],
    hypothesis_turns: List[Dict[str, Any]],
    frame_step: float = 0.01,
    max_speakers: int = 3,
) -> Dict[str, Any]:
    """Compute pure-Python frame-level Diarization Error Rate (10ms frames, no collar).

    Finds the optimal injective speaker mapping by brute-force permutation up to max_speakers.
    Returns {"miss", "false_alarm", "confusion", "der", ...}.
    """
    ref_speakers = sorted({str(t["speaker"]) for t in reference_turns})
    hyp_speakers = sorted({str(t.get("speaker") or t.get("speaker_label") or t.get("role") or "unknown") for t in hypothesis_turns})

    if len(ref_speakers) > max_speakers or len(hyp_speakers) > max_speakers:
        raise ValueError(
            f"Speaker count exceeds brute-force limit max_speakers={max_speakers}: "
            f"ref={len(ref_speakers)}, hyp={len(hyp_speakers)}"
        )

    max_time = 0.0
    for t in reference_turns:
        max_time = max(max_time, float(t["end"]))
    for t in hypothesis_turns:
        max_time = max(max_time, float(t["end"]))

    total_frames = max(0, int(round(max_time / frame_step)))
    if total_frames == 0:
        return {
            "miss": 0.0,
            "false_alarm": 0.0,
            "confusion": 0.0,
            "der": 0.0,
            "total_ref_seconds": 0.0,
            "mapping": {},
        }

    ref_frames: List[Set[str]] = [set() for _ in range(total_frames)]
    hyp_frames: List[Set[str]] = [set() for _ in range(total_frames)]

    for t in reference_turns:
        s_idx = max(0, int(round(float(t["start"]) / frame_step)))
        e_idx = min(total_frames, int(round(float(t["end"]) / frame_step)))
        spk = str(t["speaker"])
        for idx in range(s_idx, e_idx):
            ref_frames[idx].add(spk)

    for t in hypothesis_turns:
        s_idx = max(0, int(round(float(t["start"]) / frame_step)))
        e_idx = min(total_frames, int(round(float(t["end"]) / frame_step)))
        spk = str(t.get("speaker") or t.get("speaker_label") or t.get("role") or "unknown")
        for idx in range(s_idx, e_idx):
            hyp_frames[idx].add(spk)

    miss_frames = 0
    fa_frames = 0
    total_ref_speaker_frames = 0
    min_overlap_frames = 0

    for r_set, h_set in zip(ref_frames, hyp_frames):
        nr = len(r_set)
        nh = len(h_set)
        total_ref_speaker_frames += nr
        if nr > nh:
            miss_frames += nr - nh
        elif nh > nr:
            fa_frames += nh - nr
        min_overlap_frames += min(nr, nh)

    # Brute-force optimal injective mapping from hyp_speakers -> ref_speakers
    best_matched = -1
    best_mapping: Dict[str, str] = {}

    if not hyp_speakers or not ref_speakers:
        best_matched = 0
    else:
        # Pairwise co-occurrence counts for fast scoring across permutations
        pair_counts: Dict[Tuple[str, str], int] = {}
        for r_set, h_set in zip(ref_frames, hyp_frames):
            for h in h_set:
                for r in r_set:
                    pair_counts[(h, r)] = pair_counts.get((h, r), 0) + 1

        if len(hyp_speakers) <= len(ref_speakers):
            for r_perm in itertools.permutations(ref_speakers, len(hyp_speakers)):
                matched = sum(pair_counts.get((h, r), 0) for h, r in zip(hyp_speakers, r_perm))
                if matched > best_matched:
                    best_matched = matched
                    best_mapping = dict(zip(hyp_speakers, r_perm))
        else:
            for h_perm in itertools.permutations(hyp_speakers, len(ref_speakers)):
                matched = sum(pair_counts.get((h, r), 0) for h, r in zip(h_perm, ref_speakers))
                if matched > best_matched:
                    best_matched = matched
                    best_mapping = dict(zip(h_perm, ref_speakers))

    confusion_frames = max(0, min_overlap_frames - max(0, best_matched))

    if total_ref_speaker_frames == 0:
        return {
            "miss": 0.0,
            "false_alarm": 0.0 if fa_frames == 0 else 1.0,
            "confusion": 0.0,
            "der": 0.0 if fa_frames == 0 else 1.0,
            "total_ref_seconds": 0.0,
            "mapping": best_mapping,
        }

    miss_rate = round(miss_frames / total_ref_speaker_frames, 6)
    fa_rate = round(fa_frames / total_ref_speaker_frames, 6)
    conf_rate = round(confusion_frames / total_ref_speaker_frames, 6)
    der = round((miss_frames + fa_frames + confusion_frames) / total_ref_speaker_frames, 6)

    return {
        "miss": miss_rate,
        "false_alarm": fa_rate,
        "confusion": conf_rate,
        "der": der,
        "total_ref_seconds": round(total_ref_speaker_frames * frame_step, 3),
        "mapping": best_mapping,
    }
