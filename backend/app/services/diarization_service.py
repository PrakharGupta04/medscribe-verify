"""
Speaker Diarization Service: Aligning acoustic speaker turns, role assignment,
and transcript assembly.
"""

from typing import Any, Dict, List, Optional, Tuple, Union


def _get_val(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def align_segments(
    whisper_segments: List[Union[dict, Any]],
    speaker_turns: List[Union[dict, Any]],
    max_gap: float = 0.5,
) -> List[dict]:
    """
    Assign each Whisper segment to the speaker turn with maximal temporal overlap.
    If overlap is 0, use the nearest turn within max_gap seconds; else 'unknown'.
    """
    aligned = []
    for w in whisper_segments:
        w_dict = dict(w) if isinstance(w, dict) else w.model_dump() if hasattr(w, "model_dump") else w.__dict__.copy()
        w_start = float(_get_val(w, "start", 0.0))
        w_end = float(_get_val(w, "end", 0.0))

        best_turn = None
        max_overlap = 0.0

        for turn in speaker_turns:
            t_start = float(_get_val(turn, "start", 0.0))
            t_end = float(_get_val(turn, "end", 0.0))
            overlap = max(0.0, min(w_end, t_end) - max(w_start, t_start))
            if overlap > max_overlap:
                max_overlap = overlap
                best_turn = turn

        if max_overlap > 0.0 and best_turn is not None:
            w_dict["speaker_label"] = str(_get_val(best_turn, "speaker", "unknown"))
        else:
            # Fallback to nearest turn within max_gap
            nearest_turn = None
            min_gap = float("inf")
            for turn in speaker_turns:
                t_start = float(_get_val(turn, "start", 0.0))
                t_end = float(_get_val(turn, "end", 0.0))
                if w_end <= t_start:
                    gap = t_start - w_end
                elif t_end <= w_start:
                    gap = w_start - t_end
                else:
                    gap = 0.0
                if gap < min_gap:
                    min_gap = gap
                    nearest_turn = turn

            if nearest_turn is not None and min_gap <= max_gap:
                w_dict["speaker_label"] = str(_get_val(nearest_turn, "speaker", "unknown"))
            else:
                w_dict["speaker_label"] = "unknown"

        aligned.append(w_dict)

    return aligned


def merge_adjacent(
    segments: List[Union[dict, Any]],
    max_gap: float = 1.0,
) -> List[dict]:
    """
    Merge consecutive segments that have the same speaker/role
    if the gap between them is within max_gap seconds.
    """
    if not segments:
        return []

    raw = [dict(s) if isinstance(s, dict) else s.model_dump() if hasattr(s, "model_dump") else s.__dict__.copy() for s in segments]
    merged = []
    current = raw[0].copy()

    for nxt in raw[1:]:
        same_speaker = current.get("speaker_label") == nxt.get("speaker_label")
        same_role = current.get("role") == nxt.get("role")
        can_merge_speaker = (same_speaker and current.get("speaker_label") is not None) or (same_role and current.get("role") != "unknown")

        gap = float(nxt.get("start", 0.0)) - float(current.get("end", 0.0))

        if can_merge_speaker and gap <= max_gap:
            current["end"] = nxt.get("end", current["end"])
            txt_a = (current.get("text") or "").strip()
            txt_b = (nxt.get("text") or "").strip()
            current["text"] = f"{txt_a} {txt_b}".strip()
            if "confidence" in current and "confidence" in nxt:
                c1 = current["confidence"]
                c2 = nxt["confidence"]
                if c1 is not None and c2 is not None:
                    current["confidence"] = round((c1 + c2) / 2.0, 3)
        else:
            merged.append(current)
            current = nxt.copy()

    merged.append(current)
    return merged


def vote_roles(
    segments_with_text_roles: List[Union[dict, Any]],
    speaker_labels: List[str],
) -> Tuple[Dict[str, str], float, List[str]]:
    """
    Duration-weighted vote per acoustic speaker cluster.
    Returns:
      (mapping speaker -> role, confidence float, warnings list)
    Rule: If the two clusters do not get different majority roles with a clear
    margin, mark both 'unknown' and warn.
    """
    warnings: List[str] = []
    role_map: Dict[str, str] = {spk: "unknown" for spk in speaker_labels}

    if not speaker_labels:
        return role_map, 0.0, warnings

    if len(speaker_labels) == 1:
        spk = speaker_labels[0]
        # Sum durations by role
        doc_dur = 0.0
        pat_dur = 0.0
        for s in segments_with_text_roles:
            if _get_val(s, "speaker_label") == spk:
                dur = max(0.0, float(_get_val(s, "end", 0.0)) - float(_get_val(s, "start", 0.0)))
                role = str(_get_val(s, "role", "unknown"))
                if role == "doctor":
                    doc_dur += dur
                elif role == "patient":
                    pat_dur += dur

        warnings.append("One speaker detected in audio recording.")
        if doc_dur > pat_dur:
            role_map[spk] = "doctor"
            conf = doc_dur / (doc_dur + pat_dur) if (doc_dur + pat_dur) > 0 else 0.5
        elif pat_dur > doc_dur:
            role_map[spk] = "patient"
            conf = pat_dur / (doc_dur + pat_dur) if (doc_dur + pat_dur) > 0 else 0.5
        else:
            role_map[spk] = "unknown"
            conf = 0.5
        return role_map, round(conf, 3), warnings

    # Multi-speaker voting (typically 2 clusters)
    cluster_votes: Dict[str, Dict[str, float]] = {
        spk: {"doctor": 0.0, "patient": 0.0, "unknown": 0.0} for spk in speaker_labels
    }

    for s in segments_with_text_roles:
        spk = _get_val(s, "speaker_label")
        if spk in cluster_votes:
            dur = max(0.0, float(_get_val(s, "end", 0.0)) - float(_get_val(s, "start", 0.0)))
            role = str(_get_val(s, "role", "unknown"))
            if role in cluster_votes[spk]:
                cluster_votes[spk][role] += dur

    speaker_majorities: Dict[str, Tuple[str, float]] = {}
    for spk, votes in cluster_votes.items():
        doc_t = votes["doctor"]
        pat_t = votes["patient"]
        total = doc_t + pat_t
        if total == 0.0:
            speaker_majorities[spk] = ("unknown", 0.0)
        elif doc_t > pat_t:
            margin = (doc_t - pat_t) / total
            speaker_majorities[spk] = ("doctor", margin)
        elif pat_t > doc_t:
            margin = (pat_t - doc_t) / total
            speaker_majorities[spk] = ("patient", margin)
        else:
            speaker_majorities[spk] = ("unknown", 0.0)

    # Check for two primary speakers
    if len(speaker_labels) >= 2:
        spk1, spk2 = speaker_labels[0], speaker_labels[1]
        role1, margin1 = speaker_majorities[spk1]
        role2, margin2 = speaker_majorities[spk2]

        # Margin threshold for clarity (at least 20% margin and different roles)
        if role1 != "unknown" and role2 != "unknown" and role1 != role2 and margin1 >= 0.15 and margin2 >= 0.15:
            role_map[spk1] = role1
            role_map[spk2] = role2
            confidence = round((margin1 + margin2) / 2.0, 3)
            return role_map, confidence, warnings
        else:
            # Ambiguous or conflicting roles
            role_map[spk1] = "unknown"
            role_map[spk2] = "unknown"
            warnings.append("Ambiguous role voting: speaker clusters did not resolve to distinct doctor and patient roles with clear margin.")
            return role_map, 0.4, warnings

    return role_map, 0.5, warnings


def segments_to_transcript(segments: List[Union[dict, Any]]) -> str:
    """
    Format segments into standard transcript text lines:
    'Doctor: ...', 'Patient: ...', or 'Speaker: ...' for unknown.
    """
    lines = []
    for s in segments:
        role = str(_get_val(s, "role", "unknown")).lower()
        text = str(_get_val(s, "text", "")).strip()
        if not text:
            continue
        if role == "doctor":
            prefix = "Doctor"
        elif role == "patient":
            prefix = "Patient"
        else:
            prefix = "Speaker"
        lines.append(f"{prefix}: {text}")
    return "\n".join(lines)
