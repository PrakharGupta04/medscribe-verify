import json
import pytest
from unittest.mock import patch, MagicMock
from backend.app.core.config import settings
from backend.app.services.diarization_service import assign_roles_text_llm


def test_assign_roles_text_llm_empty():
    assert assign_roles_text_llm([]) == []


def test_assign_roles_text_llm_valid():
    segments = [
        {"start": 0.0, "end": 2.0, "text": "What brings you in today?"},
        {"start": 2.2, "end": 4.5, "text": "I have had a high fever for three days."},
        {"start": 5.0, "end": 7.0, "text": "Take paracetamol 500mg twice a day."}
    ]
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([
                        {"i": 0, "role": "doctor"},
                        {"i": 1, "role": "patient"},
                        {"i": 2, "role": "doctor"}
                    ])
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
            roles = assign_roles_text_llm(segments)
            assert roles == ["doctor", "patient", "doctor"]
            assert mock_post.called


def test_assign_roles_text_llm_markdown_wrapped():
    segments = [{"text": "Hello, how are you?"}]
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": "```json\n[{\"i\": 0, \"role\": \"doctor\"}]\n```"
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=mock_resp):
            roles = assign_roles_text_llm(segments)
            assert roles == ["doctor"]


def test_assign_roles_text_llm_retry_on_malformed_then_success():
    segments = [{"text": "Hello"}, {"text": "Hi"}]
    bad_resp = MagicMock()
    bad_resp.status_code = 200
    bad_resp.json.return_value = {"choices": [{"message": {"content": "Not valid json at all"}}]}

    good_resp = MagicMock()
    good_resp.status_code = 200
    good_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([{"i": 0, "role": "doctor"}, {"i": 1, "role": "patient"}])
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", side_effect=[bad_resp, good_resp]) as mock_post:
            roles = assign_roles_text_llm(segments)
            assert roles == ["doctor", "patient"]
            assert mock_post.call_count == 2


def test_assign_roles_text_llm_missing_indices_fallback():
    segments = [{"text": "Hello"}, {"text": "Hi"}]
    # LLM only returns index 0
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([{"i": 0, "role": "doctor"}])
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=resp) as mock_post:
            roles = assign_roles_text_llm(segments)
            # Should retry once and then fallback to unknown
            assert roles == ["unknown", "unknown"]
            assert mock_post.call_count == 2


def test_assign_roles_text_llm_invalid_role_fallback():
    segments = [{"text": "Hello"}]
    resp = MagicMock()
    resp.status_code = 200
    resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([{"i": 0, "role": "nurse"}])
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=resp):
            roles = assign_roles_text_llm(segments)
            assert roles == ["unknown"]


def test_assign_roles_text_llm_no_api_key():
    segments = [{"text": "Hello"}]
    with patch.object(settings, "GROQ_API_KEY", ""):
        roles = assign_roles_text_llm(segments)
        assert roles == ["unknown"]


def test_assign_roles_text_llm_prompt_includes_hindi_cues_and_language_hint():
    segments = [{"text": "kya takleef hai"}]
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([{"i": 0, "role": "doctor", "confidence": "high"}])
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
            roles = assign_roles_text_llm(segments, language="hi")
            assert roles == ["doctor"]
            assert mock_post.called
            call_kwargs = mock_post.call_args[1]
            payload = call_kwargs["json"]
            system_msg = payload["messages"][0]["content"]

            # Prompt checks
            assert "kya takleef hai" in system_msg
            assert "mujhe ... hai" in system_msg or "dard hai" in system_msg
            assert "Language hint: hi" in system_msg or "Language: hi" in system_msg or "hi" in system_msg


def test_assign_roles_text_llm_parses_confidence_field():
    segments = [
        {"text": "kya hua?"},
        {"text": "sar me dard hai"}
    ]
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([
                        {"i": 0, "role": "doctor", "confidence": "high"},
                        {"i": 1, "role": "patient", "confidence": "low"}
                    ])
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=mock_resp):
            roles = assign_roles_text_llm(segments)
            assert roles == ["doctor", "patient"]
