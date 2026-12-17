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


def test_second_pass_triggers_when_unknowns_under_60_percent():
    segments = [
        {"start": 0.0, "end": 2.0, "text": "What brings you to the clinic today?"},
        {"start": 2.5, "end": 4.5, "text": "I have had a terrible headache since yesterday."},
        {"start": 5.0, "end": 7.0, "text": "I am really not sure about that."},
        {"start": 7.5, "end": 9.5, "text": "Do you have any fever or nausea with it?"},
        {"start": 10.0, "end": 12.0, "text": "Yes I am feeling very feverish since this morning."},
    ]
    # Pass 1 response has 1 unknown out of 5 (20% < 60%)
    pass1_resp = MagicMock()
    pass1_resp.status_code = 200
    pass1_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([
                        {"i": 0, "role": "doctor", "confidence": "high"},
                        {"i": 1, "role": "patient", "confidence": "high"},
                        {"i": 2, "role": "unknown"},
                        {"i": 3, "role": "doctor", "confidence": "high"},
                        {"i": 4, "role": "patient", "confidence": "high"},
                    ])
                }
            }
        ]
    }

    # Pass 2 response resolves index 2 to doctor
    pass2_resp = MagicMock()
    pass2_resp.status_code = 200
    pass2_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([
                        {"i": 2, "role": "doctor"}
                    ])
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", side_effect=[pass1_resp, pass2_resp]) as mock_post:
            roles, confs = assign_roles_text_llm(segments, return_confidences=True)
            assert mock_post.call_count == 2
            assert roles[2] == "doctor"
            assert confs[2] == 0.5
            assert confs[0] == 0.9


def test_second_pass_does_not_trigger_when_unknowns_ge_60_percent():
    segments = [
        {"start": 0.0, "end": 2.0, "text": "What brings you to the clinic today?"},
        {"start": 2.5, "end": 4.5, "text": "I am not really sure what happened."},
        {"start": 5.0, "end": 7.0, "text": "Maybe something else is going on."},
        {"start": 7.5, "end": 9.5, "text": "I do not know what to say here."},
        {"start": 10.0, "end": 12.0, "text": "Could be anything I suppose right now."},
    ]
    # 4 unknowns out of 5 = 80% (>= 60%)
    pass1_resp = MagicMock()
    pass1_resp.status_code = 200
    pass1_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([
                        {"i": 0, "role": "doctor", "confidence": "high"},
                        {"i": 1, "role": "unknown"},
                        {"i": 2, "role": "unknown"},
                        {"i": 3, "role": "unknown"},
                        {"i": 4, "role": "unknown"},
                    ])
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=pass1_resp) as mock_post:
            roles, confs = assign_roles_text_llm(segments, return_confidences=True)
            assert mock_post.call_count == 1
            assert roles == ["doctor", "unknown", "unknown", "unknown", "unknown"]
            assert confs == [0.9, 0.0, 0.0, 0.0, 0.0]


def test_second_pass_does_not_trigger_when_zero_unknowns():
    segments = [
        {"start": 0.0, "end": 2.0, "text": "What brings you in today?"},
        {"start": 2.1, "end": 4.0, "text": "I have had a high fever for three days."},
    ]
    pass1_resp = MagicMock()
    pass1_resp.status_code = 200
    pass1_resp.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": json.dumps([
                        {"i": 0, "role": "doctor", "confidence": "high"},
                        {"i": 1, "role": "patient", "confidence": "low"},
                    ])
                }
            }
        ]
    }

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=pass1_resp) as mock_post:
            roles, confs = assign_roles_text_llm(segments, return_confidences=True)
            assert mock_post.call_count == 1
            assert roles == ["doctor", "patient"]
            assert confs == [0.9, 0.7]


def test_propose_diarization_warning_when_ge_40_percent_unknown():
    from backend.app.services.diarization_service import propose_diarization

    fake_segments = [
        {"id": f"seg-{i}", "start": float(i * 2), "end": float(i * 2 + 1), "text": f"text {i}"}
        for i in range(5)
    ]

    with patch("backend.app.services.diarization_service.transcribe_with_segments", return_value=fake_segments):
        with patch(
            "backend.app.services.diarization_service.assign_roles_text_llm",
            return_value=(
                ["doctor", "unknown", "unknown", "doctor", "unknown"],
                [0.9, 0.0, 0.0, 0.9, 0.0],
            ),
        ):
            proposal = propose_diarization(b"fake-audio-content", filename="test.wav", backend_preference="text_llm")
            assert any(
                "Speaker roles could not be determined reliably for several turns; please review speaker labels." in w
                for w in proposal.warnings
            )
            # Check segments have confidence assigned
            for seg, expected_c in zip(proposal.segments, [0.9, 0.0, 0.0, 0.9, 0.0]):
                assert seg.confidence == expected_c
