import json
import pytest
from unittest.mock import patch, MagicMock
from backend.app.core.config import settings
from backend.app.services.speech_segments import transcribe_with_segments


def _dummy_audio() -> bytes:
    return b"RIFF" + b"\x00" * 500


def test_transcribe_with_segments_empty_audio():
    assert transcribe_with_segments(b"", "audio.webm") == []
    assert transcribe_with_segments(b"too short", "audio.webm") == []


def test_transcribe_with_segments_no_api_key():
    with patch.object(settings, "GROQ_API_KEY", ""):
        with pytest.raises(RuntimeError, match="GROQ_API_KEY is not configured"):
            transcribe_with_segments(_dummy_audio(), "audio.webm")


def test_transcribe_with_segments_success():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "text": "Good morning. I have a headache.",
        "language": "english",
        "segments": [
            {"start": 0.0, "end": 1.2, "text": " Good morning."},
            {"start": 1.5, "end": 3.4, "text": " I have a headache."}
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
            result = transcribe_with_segments(_dummy_audio(), "audio.webm")
            assert len(result) == 2
            assert result[0] == {"start": 0.0, "end": 1.2, "text": "Good morning."}
            assert result[1] == {"start": 1.5, "end": 3.4, "text": "I have a headache."}
            
            # Check data passed
            assert mock_post.called
            call_kwargs = mock_post.call_args[1]
            data = call_kwargs["data"]
            assert data.get("response_format") == "verbose_json"
            assert data.get("timestamp_granularities[]") == "segment"


def test_transcribe_with_segments_hinglish():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "text": "Mujhe bukhar hai",
        "language": "english",
        "segments": [
            {"start": 0.0, "end": 1.8, "text": " Mujhe bukhar hai"}
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
            result = transcribe_with_segments(_dummy_audio(), "audio.webm", language="hinglish")
            assert len(result) == 1
            assert result[0]["text"] == "Mujhe bukhar hai"
            call_kwargs = mock_post.call_args[1]
            data = call_kwargs["data"]
            assert data.get("language") == "en"
            assert "Hinglish" in data.get("prompt", "")


def test_transcribe_with_segments_urdu_rerun():
    # First response returns Urdu script
    resp1 = MagicMock()
    resp1.status_code = 200
    resp1.json.return_value = {
        "text": "\u0645\u062c\u06be\u06d2 \u0628\u062e\u0627\u0631 \u06c1\u06d2",
        "language": "urdu",
        "segments": [{"start": 0.0, "end": 1.5, "text": "\u0645\u062c\u06be\u06d2 \u0628\u062e\u0627\u0631 \u06c1\u06d2"}]
    }

    # Second response returns Devanagari Hindi
    resp2 = MagicMock()
    resp2.status_code = 200
    resp2.json.return_value = {
        "text": "\u092e\u0941\u091c\u0947 \u092c\u0941\u0916\u093e\u0930 \u0939\u0948",
        "language": "hindi",
        "segments": [{"start": 0.0, "end": 1.5, "text": "\u092e\u0941\u091c\u0947 \u092c\u0941\u0916\u093e\u0930 \u0939\u0948"}]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", side_effect=[resp1, resp2]) as mock_post:
            result = transcribe_with_segments(_dummy_audio(), "audio.webm", language="hi")
            assert len(result) == 1
            assert result[0]["text"] == "\u092e\u0941\u091c\u0947 \u092c\u0941\u0916\u093e\u0930 \u0939\u0948"
            assert mock_post.call_count == 2


def test_transcribe_with_segments_hallucination_filtered():
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "text": "Thanks for watching! I feel sick.",
        "language": "english",
        "segments": [
            {"start": 0.0, "end": 1.0, "text": "Thanks for watching!"},
            {"start": 1.1, "end": 2.5, "text": "I feel sick."}
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=mock_resp):
            result = transcribe_with_segments(_dummy_audio(), "audio.webm")
            assert len(result) == 1
            assert result[0]["text"] == "I feel sick."


def test_transcribe_with_segments_retry_429():
    resp_429 = MagicMock()
    resp_429.status_code = 429
    resp_429.json.return_value = {"error": {"message": "Rate limit exceeded, try again in 0.1s"}}

    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.json.return_value = {
        "text": "Recovered after 429",
        "segments": [{"start": 0.0, "end": 1.0, "text": "Recovered after 429"}]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", side_effect=[resp_429, resp_200]):
            with patch("time.sleep") as mock_sleep:
                result = transcribe_with_segments(_dummy_audio(), "audio.webm")
                assert len(result) == 1
                assert result[0]["text"] == "Recovered after 429"
                assert mock_sleep.called
