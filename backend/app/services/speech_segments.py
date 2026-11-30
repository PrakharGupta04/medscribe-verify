import re
import time
from typing import Any, Dict, List, Optional
import httpx

from backend.app.core.config import settings
from backend.app.services.normalization_service import (
    GROQ_AUDIO_URL,
    WHISPER_MODEL,
    HINGLISH_PROMPT,
    DEVANAGARI_REGEX,
    URDU_ARABIC_REGEX,
)


def _filter_hallucinations(raw_text: str) -> str:
    if not raw_text:
        return ""
    hallucination_triggers = {
        "झाल", "झाला", "झालं", "झाल झाल", "झाला झाला", "झाल झाल झाल",
        "सब्सक्राइब", "Thanks for watching!", "Thank you for watching!",
        "Subtitles by the Amara.org community",
    }
    cleaned = raw_text.strip().rstrip(".")
    if cleaned in hallucination_triggers:
        return ""

    tokens = [t.lower() for t in re.findall(r"[\w]+", raw_text)]
    if tokens and all(t in {"झाल", "झाला", "झालं"} for t in tokens):
        return ""
    if len(tokens) <= 2 and all(t in {"thank", "you", "thanks"} for t in tokens) and len(raw_text) < 15:
        return ""

    return raw_text


def transcribe_with_segments(
    audio_bytes: bytes,
    filename: str = "audio.webm",
    language: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Transcribes audio with timestamped segments using Groq Whisper.
    Returns a list of dicts: [{"start": float, "end": float, "text": str}, ...].
    """
    if not audio_bytes or len(audio_bytes) < 400:
        return []

    if not settings.GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not configured on the server.")

    ext = (filename.lower().split(".")[-1]) if "." in filename else "webm"
    mime_map = {
        "webm": "audio/webm",
        "mp4": "audio/mp4",
        "m4a": "audio/m4a",
        "ogg": "audio/ogg",
        "wav": "audio/wav",
    }
    content_type = mime_map.get(ext, "audio/webm")

    def _call_whisper(
        lang_param: Optional[str] = None,
        prompt_param: Optional[str] = None,
    ) -> Dict[str, Any]:
        files = {"file": (filename, audio_bytes, content_type)}
        data = {
            "model": WHISPER_MODEL,
            "response_format": "verbose_json",
            "temperature": "0.0",
            "timestamp_granularities[]": "segment",
        }
        if lang_param and lang_param.lower() in {"en", "hi"}:
            data["language"] = lang_param.lower()
        if prompt_param:
            data["prompt"] = prompt_param

        resp = None
        for attempt in range(4):
            with httpx.Client(timeout=25.0) as client:
                resp = client.post(
                    GROQ_AUDIO_URL,
                    headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
                    files=files,
                    data=data,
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
            break

        if resp is None:
            return {}

        if resp.status_code != 200:
            if resp.status_code == 400 and "audio_too_short" in resp.text:
                return {}
            raise RuntimeError(
                f"Groq Whisper transcription failed ({resp.status_code}): {resp.text}"
            )

        return resp.json()

    req_lang = (language or "").strip().lower()

    # Step 1: Primary transcription
    if req_lang == "hinglish":
        result = _call_whisper(lang_param="en", prompt_param=HINGLISH_PROMPT)
    else:
        result = _call_whisper(lang_param=None)

    full_text = result.get("text", "")
    detected_lang = (result.get("language") or "").lower()

    # Step 2: Handle Urdu script / language misclassification
    if URDU_ARABIC_REGEX.search(full_text) or (
        detected_lang in {"urdu", "ur"} and req_lang != "hinglish"
    ):
        if req_lang == "hinglish":
            result = _call_whisper(lang_param="en", prompt_param=HINGLISH_PROMPT)
        else:
            result = _call_whisper(lang_param="hi")
        full_text = result.get("text", "")
        detected_lang = (result.get("language") or "").lower()

    # Step 3: If patient selected Hindi UI and spoke Hindi, ensure Devanagari script
    if req_lang == "hi" and detected_lang in {"hindi", "hi"} and not DEVANAGARI_REGEX.search(full_text):
        retry_result = _call_whisper(lang_param="hi")
        if _filter_hallucinations(retry_result.get("text", "")):
            result = retry_result

    # Step 4: Extract segments
    raw_segments = result.get("segments", [])
    output_segments: List[Dict[str, Any]] = []

    if raw_segments:
        for s in raw_segments:
            seg_text = _filter_hallucinations(s.get("text", "").strip())
            if seg_text:
                output_segments.append({
                    "start": round(float(s.get("start", 0.0)), 2),
                    "end": round(float(s.get("end", 0.0)), 2),
                    "text": seg_text,
                })
    else:
        filtered_full = _filter_hallucinations(result.get("text", "").strip())
        if filtered_full:
            duration = round(float(result.get("duration", 0.0)), 2)
            output_segments.append({
                "start": 0.0,
                "end": duration,
                "text": filtered_full,
            })

    return output_segments
