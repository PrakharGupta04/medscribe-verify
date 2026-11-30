"""
Speaker Diarization Service: Aligning acoustic speaker turns, role assignment,
and transcript assembly.
"""

import json
import logging
import os
import re
import subprocess
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple, Union
import httpx

from backend.app.core.config import settings
from backend.app.schemas.consultation import SpeakerSegment, DiarizationProposal
from backend.app.services.extraction_service import GROQ_CHAT_URL, EXTRACTION_MODEL
from backend.app.services.speech_segments import transcribe_with_segments

logger = logging.getLogger(__name__)

_cached_pyannote_pipeline = None


class DiarizationUnavailable(Exception):
    """Raised when acoustic speaker diarization cannot be performed."""
    pass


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


def build_label_units(
    segments: List[Union[dict, Any]],
    min_words: int = 3,
    min_seconds: float = 1.0,
    max_gap: float = 1.5,
) -> List[Dict[str, Any]]:
    """
    Merge consecutive tiny fragments before role labeling.
    A unit is extended with the next segment if the earlier unit is shorter than
    min_words words or min_seconds, and the gap to the next segment is at most max_gap seconds.
    If timestamps are missing on either segment, segments are not merged.
    Each unit retains the list of original segment ids and segment indices.
    """
    if not segments:
        return []

    units: List[Dict[str, Any]] = []

    def _get_seg_id(s: Any, idx: int) -> str:
        val = _get_val(s, "id")
        return str(val) if val is not None else f"seg-{idx + 1}"

    first_text = str(_get_val(segments[0], "text", "")).strip()
    first_st = _get_val(segments[0], "start", None)
    first_en = _get_val(segments[0], "end", None)
    first_start = float(first_st) if first_st is not None else None
    first_end = float(first_en) if first_en is not None else None
    first_id = _get_seg_id(segments[0], 0)

    current_unit: Dict[str, Any] = {
        "text": first_text,
        "start": first_start,
        "end": first_end,
        "segment_ids": [first_id],
        "segment_indices": [0],
    }

    for idx in range(1, len(segments)):
        s = segments[idx]
        nxt_text = str(_get_val(s, "text", "")).strip()
        nxt_st = _get_val(s, "start", None)
        nxt_en = _get_val(s, "end", None)
        nxt_start = float(nxt_st) if nxt_st is not None else None
        nxt_end = float(nxt_en) if nxt_en is not None else None
        nxt_id = _get_seg_id(s, idx)

        has_timing = (
            current_unit["start"] is not None
            and current_unit["end"] is not None
            and nxt_start is not None
            and nxt_end is not None
        )

        should_merge = False
        if has_timing:
            word_count = len(current_unit["text"].split()) if current_unit["text"] else 0
            duration = current_unit["end"] - current_unit["start"]
            is_earlier_tiny = (word_count < min_words) or (duration < min_seconds)
            gap = nxt_start - current_unit["end"]
            should_merge = is_earlier_tiny and (gap <= max_gap)

        if should_merge:
            current_unit["end"] = nxt_end
            if nxt_text:
                current_unit["text"] = (
                    f"{current_unit['text']} {nxt_text}".strip()
                    if current_unit["text"]
                    else nxt_text
                )
            current_unit["segment_ids"].append(nxt_id)
            current_unit["segment_indices"].append(idx)
        else:
            units.append(current_unit)
            current_unit = {
                "text": nxt_text,
                "start": nxt_start,
                "end": nxt_end,
                "segment_ids": [nxt_id],
                "segment_indices": [idx],
            }

    units.append(current_unit)
    return units


def assign_roles_text_llm(
    segments: List[Union[dict, Any]],
    language: Optional[str] = None,
) -> List[str]:
    """
    Assign clinical dialogue roles ('doctor', 'patient', 'unknown') to transcript segments
    using Groq LLM based on clinical context and dialogue cues.
    Merges tiny fragments into units before LLM labeling and fans out assigned roles to original segments.
    Retries once on malformed/invalid response, then falls back to 'unknown'.
    """
    if not segments:
        return []

    fallback = ["unknown"] * len(segments)

    if not settings.GROQ_API_KEY:
        logger.warning("GROQ_API_KEY is not configured; assigning 'unknown' roles.")
        return fallback

    units = build_label_units(segments)
    items = [
        {"i": idx, "text": u["text"]}
        for idx, u in enumerate(units)
    ]

    def _fan_out(unit_roles: List[str]) -> List[str]:
        roles = ["unknown"] * len(segments)
        for u, role in zip(units, unit_roles):
            for orig_idx in u["segment_indices"]:
                roles[orig_idx] = role
        return roles

    lang_line = f"Language hint: The dialogue is expected to be in {language}." if language else "No explicit language hint provided."

    system_prompt = (
        "You are an expert clinical dialogue speaker identifier in an outpatient healthcare setting.\n"
        "Your task is to assign each numbered utterance in a consultation transcript to one of three roles: 'doctor', 'patient', or 'unknown'.\n\n"
        "LANGUAGES & CLINICAL CONTEXT:\n"
        "- The transcript may be in English, Hindi (Devanagari), or Hinglish (Roman Hindi), or code-switched.\n"
        f"- {lang_line}\n\n"
        "ROLE DEFINITIONS & CUES:\n"
        "1. 'doctor':\n"
        "   - Opening / greetings with clinical intent ('bataiye', 'kya takleef hai', 'what brings you in').\n"
        "   - Inquiring about symptom onset and timeline ('kab se', 'kitne din se', 'since when', 'how long').\n"
        "   - Inquiring medical history, prior meds, or allergies ('koi allergy to nahi', 'kaunsi dawai le rahe ho', 'any other medicines').\n"
        "   - Physical examination commands ('dikhaiye', 'muh kholiye', 'saans lijiye', 'let me examine you').\n"
        "   - Explaining diagnosis, test findings, or prognosis.\n"
        "   - Prescribing and dosing instructions ('ye dawai lijiye', 'din me do baar', 'paanch din tak', 'take this twice a day').\n"
        "   - Advising follow-up, lifestyle changes, or warning signs.\n\n"
        "2. 'patient':\n"
        "   - Expressing chief complaints and symptoms ('mujhe ... hai', 'mere ... me dard hai', 'bukhar hai', 'chakkar aa rahe hain', 'I feel pain').\n"
        "   - Answering doctor questions regarding duration ('do din se', 'kal raat se', 'for 3 days').\n"
        "   - Answering yes/no confirmations ('haan', 'nahi', 'ji doctor sahab', 'yes doctor').\n"
        "   - Describing medications taken at home ('maine paracetamol li thi', 'I took some pills').\n"
        "   - Asking questions about diagnosis, recovery, or diet.\n\n"
        "3. 'unknown':\n"
        "   - Allowed ONLY when the text is genuinely uninformative (e.g., 'hmm', 'theek hai', 'okay', cough/noise) and surrounding context does not resolve who is speaking.\n\n"
        "TURN-TAKING PRIOR:\n"
        "- Speaker alternation is a weak prior only. A patient or a doctor may speak across several consecutive segments.\n\n"
        "WORKED EXAMPLES:\n\n"
        "Example 1 (English):\n"
        'Input: [{"i": 0, "text": "Good morning, what brings you to the clinic today?"}, {"i": 1, "text": "I have had a severe throbbing headache since yesterday morning."}]\n'
        'Output: [{"i": 0, "role": "doctor", "confidence": "high"}, {"i": 1, "role": "patient", "confidence": "high"}]\n\n'
        "Example 2 (English):\n"
        'Input: [{"i": 0, "text": "Take paracetamol 500mg twice a day after meals for 3 days."}, {"i": 1, "text": "Sure doctor, thank you."}]\n'
        'Output: [{"i": 0, "role": "doctor", "confidence": "high"}, {"i": 1, "role": "patient", "confidence": "high"}]\n\n'
        "Example 3 (Hinglish):\n"
        'Input: [{"i": 0, "text": "Haan ji, bataiye kya takleef hai? Kab se bukhar hai?"}, {"i": 1, "text": "Doctor sahab mujhe teen din se tez bukhar hai aur badan me dard hai."}]\n'
        'Output: [{"i": 0, "role": "doctor", "confidence": "high"}, {"i": 1, "role": "patient", "confidence": "high"}]\n\n'
        "Example 4 (Hinglish):\n"
        'Input: [{"i": 0, "text": "Koi dawai li thi aapne? Koi allergy to nahi hai?"}, {"i": 1, "text": "Maine kal paracetamol li thi, koi allergy nahi hai."}, {"i": 2, "text": "Theek hai, muh kholiye aur saans lijiye, ye dawai paanch din tak lijiye."}]\n'
        'Output: [{"i": 0, "role": "doctor", "confidence": "high"}, {"i": 1, "role": "patient", "confidence": "high"}, {"i": 2, "role": "doctor", "confidence": "high"}]\n\n'
        "Example 5 (Hindi Devanagari):\n"
        'Input: [{"i": 0, "text": "नमस्ते, बताइए क्या परेशानी है? कब से दिक्कत हो रही है?"}, {"i": 1, "text": "डॉक्टर साहब मुझे दो दिन से बहुत खांसी और सीने में दर्द है।"}]\n'
        'Output: [{"i": 0, "role": "doctor", "confidence": "high"}, {"i": 1, "role": "patient", "confidence": "high"}]\n\n'
        "Example 6 (Hindi Devanagari):\n"
        'Input: [{"i": 0, "text": "क्या पहले से कोई दवा ले रहे हैं? कोई एलर्जी तो नहीं?"}, {"i": 1, "text": "नहीं डॉक्टर साहब, कोई दवा नहीं ले रहे हैं।"}, {"i": 2, "text": "ठीक है, यह गोली दिन में दो बार पांच दिन तक लीजिए।"}]\n'
        'Output: [{"i": 0, "role": "doctor", "confidence": "high"}, {"i": 1, "role": "patient", "confidence": "high"}, {"i": 2, "role": "doctor", "confidence": "high"}]\n\n'
        "OUTPUT FORMAT:\n"
        "Return ONLY a JSON array of objects with keys 'i', 'role', and 'confidence'.\n"
        "- 'i': integer index matching the input\n"
        "- 'role': strictly one of 'doctor', 'patient', 'unknown'\n"
        "- 'confidence': 'high' or 'low'\n"
    )

    payload = {
        "model": EXTRACTION_MODEL,
        "temperature": 0.0,
        "messages": [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": f"Assign clinical roles to these transcript segments:\n\n{json.dumps(items, ensure_ascii=False)}\n\nJSON Output:",
            },
        ],
    }

    def _call_groq() -> Optional[str]:
        for attempt in range(4):
            with httpx.Client(timeout=30.0) as client:
                resp = client.post(
                    GROQ_CHAT_URL,
                    headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
                    json=payload,
                )
            if resp.status_code == 429 and attempt < 3:
                wait_sec = 4.0 + (attempt * 2.0)
                try:
                    err_data = resp.json()
                    err_msg = err_data.get("error", {}).get("message", "")
                    match = re.search(r"try again in ([0-9.]+)s", err_msg)
                    if match:
                        wait_sec = float(match.group(1)) + 0.5
                except Exception:
                    pass
                time.sleep(wait_sec)
                continue
            if resp.status_code == 200:
                try:
                    data = resp.json()
                    return data["choices"][0]["message"]["content"].strip()
                except Exception:
                    return None
            return None
        return None

    def _parse_and_validate(raw_content: str) -> Optional[List[str]]:
        if not raw_content:
            return None
        content = raw_content.strip()
        if content.startswith("```"):
            content = re.sub(r"^```(?:json)?\s*", "", content)
            content = re.sub(r"\s*```$", "", content)
        content = content.strip()

        try:
            parsed = json.loads(content)
        except Exception:
            return None

        if not isinstance(parsed, list):
            return None

        expected_count = len(units)
        role_map: Dict[int, str] = {}
        valid_roles = {"doctor", "patient", "unknown"}

        for item in parsed:
            if not isinstance(item, dict):
                return None
            idx = item.get("i")
            role = item.get("role")
            if not isinstance(idx, int) or idx < 0 or idx >= expected_count:
                return None
            if idx in role_map:
                return None
            if not isinstance(role, str) or role.lower() not in valid_roles:
                return None
            role_map[idx] = role.lower()

        if len(role_map) != expected_count:
            return None

        return [role_map[i] for i in range(expected_count)]

    # Attempt 1
    raw = _call_groq()
    if raw:
        validated = _parse_and_validate(raw)
        if validated is not None:
            return _fan_out(validated)

    # Retry once on failure / invalid output
    logger.warning("First attempt at text-LLM role assignment failed or was invalid. Retrying once...")
    raw_retry = _call_groq()
    if raw_retry:
        validated_retry = _parse_and_validate(raw_retry)
        if validated_retry is not None:
            return _fan_out(validated_retry)

    logger.warning("Text-LLM role assignment failed after retry; falling back to 'unknown'.")
    return fallback


def diarize_pyannote(audio_bytes: bytes, filename: str) -> List[Dict[str, Any]]:
    """
    Perform acoustic speaker diarization using pyannote.audio.
    Extracts speaker turn boundaries and labels.
    Raises DiarizationUnavailable if dependencies, HF token, or ffmpeg are missing.
    """
    if not settings.HF_TOKEN:
        raise DiarizationUnavailable("HF_TOKEN is not configured for pyannote diarization.")

    try:
        import torch  # noqa: F401
        from pyannote.audio import Pipeline
    except Exception as e:
        raise DiarizationUnavailable(f"pyannote.audio or torch is not installed: {e}")

    # Check and convert audio to 16 kHz mono WAV via ffmpeg
    ext = os.path.splitext(filename)[1] or ".webm"
    temp_in_path = None
    temp_out_path = None

    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as f_in:
            f_in.write(audio_bytes)
            temp_in_path = f_in.name

        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f_out:
            temp_out_path = f_out.name

        try:
            res = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    temp_in_path,
                    "-ar",
                    "16000",
                    "-ac",
                    "1",
                    temp_out_path,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
        except FileNotFoundError:
            raise DiarizationUnavailable("ffmpeg executable is not installed or not in PATH.")

        if res.returncode != 0:
            err_msg = res.stderr.decode("utf-8", errors="ignore")
            raise DiarizationUnavailable(f"ffmpeg conversion failed: {err_msg}")

        # Load or use cached pipeline
        global _cached_pyannote_pipeline
        if _cached_pyannote_pipeline is None:
            try:
                try:
                    _cached_pyannote_pipeline = Pipeline.from_pretrained(
                        settings.DIARIZATION_MODEL,
                        token=settings.HF_TOKEN,
                    )
                except TypeError:
                    _cached_pyannote_pipeline = Pipeline.from_pretrained(
                        settings.DIARIZATION_MODEL,
                        use_auth_token=settings.HF_TOKEN,
                    )
            except Exception as e:
                raise DiarizationUnavailable(f"Failed to load pyannote pipeline: {e}")

        pipeline = _cached_pyannote_pipeline
        if pipeline is None:
            raise DiarizationUnavailable("Failed to initialize pyannote pipeline.")

        try:
            diarization = pipeline(
                temp_out_path,
                num_speakers=settings.DIARIZATION_NUM_SPEAKERS,
            )
        except Exception as e:
            raise DiarizationUnavailable(f"Pyannote diarization failed during inference: {e}")

        turns: List[Dict[str, Any]] = []
        annot = diarization
        if not hasattr(annot, "itertracks"):
            if hasattr(diarization, "speaker_diarization"):
                annot = diarization.speaker_diarization
            elif hasattr(diarization, "exclusive_speaker_diarization"):
                annot = diarization.exclusive_speaker_diarization
            elif isinstance(diarization, dict) and "speaker_diarization" in diarization:
                annot = diarization["speaker_diarization"]

        if hasattr(annot, "itertracks"):
            for turn, _, speaker in annot.itertracks(yield_label=True):
                turns.append({
                    "start": round(float(turn.start), 2),
                    "end": round(float(turn.end), 2),
                    "speaker": str(speaker),
                })
        else:
            raise DiarizationUnavailable("Unexpected pyannote output structure; cannot extract tracks.")

        return turns

    finally:
        if temp_in_path and os.path.exists(temp_in_path):
            try:
                os.remove(temp_in_path)
            except Exception:
                pass
        if temp_out_path and os.path.exists(temp_out_path):
            try:
                os.remove(temp_out_path)
            except Exception:
                pass


def propose_diarization(
    audio_bytes: bytes,
    filename: str = "audio.webm",
    language: Optional[str] = None,
    backend_preference: Optional[str] = None,
) -> DiarizationProposal:
    """
    Transcribes and diarizes audio, returning a DiarizationProposal with candidate
    speaker segments, proposed transcript text, method used, confidence score, and any warnings.
    Does NOT modify the database or save any proposal automatically.
    """
    whisper_segments = transcribe_with_segments(audio_bytes, filename=filename, language=language)
    backend = (backend_preference or settings.DIARIZATION_BACKEND or "text_llm").lower()

    def _build_speaker_segments(raw_segments: List[dict]) -> List[SpeakerSegment]:
        result = []
        for idx, s in enumerate(raw_segments):
            d = dict(s)
            if "id" not in d or not d["id"]:
                d["id"] = f"seg-{idx + 1}"
            result.append(SpeakerSegment(**d))
        return result

    if not whisper_segments:
        return DiarizationProposal(
            segments=[],
            transcript="",
            method=backend,
            confidence=0.0,
            warnings=["No speech detected in audio recording."],
            speakers_confirmed=False,
        )

    warnings: List[str] = []

    if backend == "pyannote":
        try:
            turns = diarize_pyannote(audio_bytes, filename)
            aligned = align_segments(whisper_segments, turns)
            text_roles = assign_roles_text_llm(aligned, language=language)
            for s, r in zip(aligned, text_roles):
                s["role"] = r
            unique_speakers = list(dict.fromkeys(
                s.get("speaker_label", "unknown") for s in aligned if s.get("speaker_label") != "unknown"
            ))
            role_map, conf, vote_warnings = vote_roles(aligned, unique_speakers)
            warnings.extend(vote_warnings)

            final_segments = []
            for s in aligned:
                spk = s.get("speaker_label", "unknown")
                if spk in role_map and role_map[spk] != "unknown":
                    s["role"] = role_map[spk]
                final_segments.append(s)

            merged = merge_adjacent(final_segments)
            transcript_text = segments_to_transcript(merged)
            return DiarizationProposal(
                segments=_build_speaker_segments(merged),
                transcript=transcript_text,
                method="pyannote",
                confidence=conf,
                warnings=warnings,
                speakers_confirmed=False,
            )
        except DiarizationUnavailable as e:
            logger.warning("Pyannote diarization unavailable: %s. Falling back to text_llm.", e)
            backend = "text_llm"
            warnings.append(f"Pyannote diarization unavailable ({e}); fell back to text-LLM speaker identification.")

    # backend == "text_llm" (or fallback)
    roles = assign_roles_text_llm(whisper_segments, language=language)
    annotated = []
    for s, r in zip(whisper_segments, roles):
        seg_dict = dict(s)
        seg_dict["role"] = r
        annotated.append(seg_dict)

    merged = merge_adjacent(annotated)
    transcript_text = segments_to_transcript(merged)
    has_roles = any(s.get("role") in {"doctor", "patient"} for s in merged)
    confidence = 0.75 if has_roles else 0.40

    return DiarizationProposal(
        segments=_build_speaker_segments(merged),
        transcript=transcript_text,
        method="text_llm",
        confidence=confidence,
        warnings=warnings,
        speakers_confirmed=False,
    )



