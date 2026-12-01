from unittest.mock import MagicMock, patch
import httpx
import pytest

from backend.app.core.config import Settings, settings


def test_llm_settings_defaults(monkeypatch):
    for var in [
        "LLM_MODEL",
        "WHISPER_MODEL",
        "GROQ_BASE_URL",
        "LLM_TIMEOUT_SECONDS",
        "LLM_MAX_ATTEMPTS",
    ]:
        monkeypatch.delenv(var, raising=False)

    clean = Settings(_env_file=None)
    assert clean.LLM_MODEL == "qwen/qwen3.8-27b"
    assert clean.WHISPER_MODEL == "whisper-large-v3"
    assert clean.GROQ_BASE_URL == "https://api.groq.com/openai/v1"
    assert clean.LLM_TIMEOUT_SECONDS == 30
    assert clean.LLM_MAX_ATTEMPTS == 4


def test_chat_completion_success():
    from backend.app.services import llm_client

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"choices": [{"message": {"content": "ok"}}]}

    payload = {"model": "qwen/qwen3.8-27b", "messages": [{"role": "user", "content": "hi"}]}
    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=mock_resp) as mock_post:
            resp = llm_client.chat_completion(payload)

    assert resp is mock_resp
    assert mock_post.call_count == 1
    assert mock_post.call_args.kwargs["json"] == payload


def test_chat_completion_429_then_success():
    from backend.app.services import llm_client

    resp_429 = MagicMock()
    resp_429.status_code = 429
    resp_429.json.return_value = {"error": {"message": "Rate limit reached"}}

    resp_200 = MagicMock()
    resp_200.status_code = 200

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", side_effect=[resp_429, resp_200]) as mock_post:
            with patch("backend.app.services.llm_client.time.sleep") as mock_sleep:
                resp = llm_client.chat_completion({"messages": []})

    assert resp is resp_200
    assert mock_post.call_count == 2
    mock_sleep.assert_called_once_with(4.0)


def test_chat_completion_429_parsed_wait_time():
    from backend.app.services import llm_client

    resp_429 = MagicMock()
    resp_429.status_code = 429
    resp_429.json.return_value = {
        "error": {"message": "Please try again in 1.25s."}
    }

    resp_200 = MagicMock()
    resp_200.status_code = 200

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", side_effect=[resp_429, resp_200]):
            with patch("backend.app.services.llm_client.time.sleep") as mock_sleep:
                resp = llm_client.chat_completion({"messages": []})

    assert resp is resp_200
    mock_sleep.assert_called_once_with(1.75)


def test_chat_completion_429_four_times_raises():
    from backend.app.services import llm_client

    resp_429 = MagicMock()
    resp_429.status_code = 429
    resp_429.text = "rate limit exceeded"
    resp_429.json.return_value = {"error": {"message": "Rate limit"}}

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=resp_429) as mock_post:
            with patch("backend.app.services.llm_client.time.sleep") as mock_sleep:
                with pytest.raises(RuntimeError, match="429"):
                    llm_client.chat_completion({"messages": []})

    assert mock_post.call_count == 4
    assert [c.args[0] for c in mock_sleep.call_args_list] == [4.0, 6.0, 8.0]


def test_chat_completion_non_200_raises():
    from backend.app.services import llm_client

    resp_500 = MagicMock()
    resp_500.status_code = 500
    resp_500.text = "internal server error"

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", return_value=resp_500) as mock_post:
            with pytest.raises(RuntimeError, match="500"):
                llm_client.chat_completion({"messages": []})

    assert mock_post.call_count == 1


def test_audio_transcription_success_and_429():
    from backend.app.services import llm_client

    resp_429 = MagicMock()
    resp_429.status_code = 429
    resp_429.json.return_value = {"error": {"message": "try again in 0.5s"}}

    resp_200 = MagicMock()
    resp_200.status_code = 200
    resp_200.json.return_value = {"text": "hello"}

    files = {"file": ("audio.webm", b"1234", "audio/webm")}
    data = {"model": "whisper-large-v3"}

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        with patch("httpx.Client.post", side_effect=[resp_429, resp_200]) as mock_post:
            with patch("backend.app.services.llm_client.time.sleep") as mock_sleep:
                resp = llm_client.audio_transcription(files, data)

    assert resp is resp_200
    assert mock_post.call_count == 2
    mock_sleep.assert_called_once_with(1.0)
    assert mock_post.call_args.kwargs["files"] == files
    assert mock_post.call_args.kwargs["data"] == data


def test_class_level_httpx_patch_intercepts_llm_client(monkeypatch):
    from backend.app.services import llm_client

    intercepted = []
    mock_resp = MagicMock()
    mock_resp.status_code = 200

    def fake_post(self, url, *args, **kwargs):
        intercepted.append(str(url))
        return mock_resp

    monkeypatch.setattr(httpx.Client, "post", fake_post)

    with patch.object(settings, "GROQ_API_KEY", "test-key"):
        resp = llm_client.chat_completion({"messages": []})

    assert resp is mock_resp
    assert len(intercepted) == 1
    assert "chat/completions" in intercepted[0]
