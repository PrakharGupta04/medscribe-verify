from pathlib import Path
import pytest
from backend.app.core.config import Settings


def test_diarization_settings_defaults(monkeypatch):
    for var in [
        "DIARIZATION_BACKEND",
        "HF_TOKEN",
        "DIARIZATION_MODEL",
        "DIARIZATION_MAX_AUDIO_MB",
        "DIARIZATION_NUM_SPEAKERS",
    ]:
        monkeypatch.delenv(var, raising=False)

    clean_settings = Settings(_env_file=None)
    assert hasattr(clean_settings, "DIARIZATION_BACKEND")
    assert clean_settings.DIARIZATION_BACKEND == "text_llm"
    assert hasattr(clean_settings, "HF_TOKEN")
    assert clean_settings.HF_TOKEN == ""
    assert hasattr(clean_settings, "DIARIZATION_MODEL")
    assert clean_settings.DIARIZATION_MODEL == "pyannote/speaker-diarization-community-1"
    assert hasattr(clean_settings, "DIARIZATION_MAX_AUDIO_MB")
    assert clean_settings.DIARIZATION_MAX_AUDIO_MB == 24
    assert hasattr(clean_settings, "DIARIZATION_NUM_SPEAKERS")
    assert clean_settings.DIARIZATION_NUM_SPEAKERS == 2


def test_requirements_diarization_isolation():
    req_diar = Path("requirements-diarization.txt")
    assert req_diar.exists(), "requirements-diarization.txt must exist"

    root_req = Path("requirements.txt").read_text(encoding="utf-8")
    assert "requirements-diarization.txt" not in root_req
    assert "pyannote" not in root_req

    backend_req = Path("backend/requirements.txt").read_text(encoding="utf-8")
    assert "requirements-diarization.txt" not in backend_req
    assert "pyannote" not in backend_req


def test_env_examples_contain_diarization_settings():
    root_env_ex = Path(".env.example").read_text(encoding="utf-8")
    assert "DIARIZATION_BACKEND=" in root_env_ex
    assert "HF_TOKEN=" in root_env_ex

    backend_env_ex = Path("backend/.env.example").read_text(encoding="utf-8")
    assert "DIARIZATION_BACKEND=" in backend_env_ex
    assert "HF_TOKEN=" in backend_env_ex
