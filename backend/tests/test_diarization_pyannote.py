import sys
import subprocess
from unittest.mock import patch, MagicMock
import pytest
from backend.app.core.config import settings
from backend.app.services.diarization_service import (
    DiarizationUnavailable,
    diarize_pyannote,
)


def test_diarize_pyannote_missing_hf_token():
    with patch.object(settings, "HF_TOKEN", ""):
        with pytest.raises(DiarizationUnavailable, match="HF_TOKEN"):
            diarize_pyannote(b"dummy audio", "audio.webm")


def test_diarize_pyannote_missing_dependencies():
    with patch.object(settings, "HF_TOKEN", "hf_test_token"):
        with patch.dict(sys.modules, {"pyannote.audio": None}):
            with pytest.raises(DiarizationUnavailable, match="pyannote.audio or torch"):
                diarize_pyannote(b"dummy audio", "audio.webm")


def test_diarize_pyannote_missing_ffmpeg():
    with patch.object(settings, "HF_TOKEN", "hf_test_token"):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            with patch.dict(sys.modules, {
                "torch": MagicMock(),
                "pyannote": MagicMock(),
                "pyannote.audio": MagicMock(),
            }):
                with pytest.raises(DiarizationUnavailable, match="ffmpeg"):
                    diarize_pyannote(b"dummy audio", "audio.webm")


def test_diarize_pyannote_success_standard_annotation():
    mock_turn1 = MagicMock()
    mock_turn1.start = 0.0
    mock_turn1.end = 2.5

    mock_turn2 = MagicMock()
    mock_turn2.start = 2.8
    mock_turn2.end = 5.0

    mock_annotation = MagicMock()
    mock_annotation.itertracks.return_value = [
        (mock_turn1, None, "SPEAKER_00"),
        (mock_turn2, None, "SPEAKER_01"),
    ]

    mock_pipeline = MagicMock(return_value=mock_annotation)
    mock_pipeline_class = MagicMock()
    mock_pipeline_class.from_pretrained.return_value = mock_pipeline

    with patch.object(settings, "HF_TOKEN", "hf_test_token"):
        with patch("backend.app.services.diarization_service._cached_pyannote_pipeline", None):
            with patch("subprocess.run") as mock_subproc:
                mock_subproc.return_value = MagicMock(returncode=0)
                with patch.dict(sys.modules, {
                    "torch": MagicMock(),
                    "pyannote": MagicMock(),
                    "pyannote.audio": MagicMock(Pipeline=mock_pipeline_class),
                }):
                    turns = diarize_pyannote(b"dummy audio content", "audio.webm")
                    assert len(turns) == 2
                    assert turns[0] == {"start": 0.0, "end": 2.5, "speaker": "SPEAKER_00"}
                    assert turns[1] == {"start": 2.8, "end": 5.0, "speaker": "SPEAKER_01"}


def test_diarize_pyannote_success_speaker_diarization_attribute():
    mock_turn = MagicMock()
    mock_turn.start = 1.0
    mock_turn.end = 3.0

    mock_annot = MagicMock()
    mock_annot.itertracks.return_value = [(mock_turn, None, "SPEAKER_01")]

    mock_result = MagicMock(spec=["speaker_diarization"])
    mock_result.speaker_diarization = mock_annot

    mock_pipeline = MagicMock(return_value=mock_result)
    mock_pipeline_class = MagicMock()
    mock_pipeline_class.from_pretrained.return_value = mock_pipeline

    with patch.object(settings, "HF_TOKEN", "hf_test_token"):
        with patch("backend.app.services.diarization_service._cached_pyannote_pipeline", None):
            with patch("subprocess.run") as mock_subproc:
                mock_subproc.return_value = MagicMock(returncode=0)
                with patch.dict(sys.modules, {
                    "torch": MagicMock(),
                    "pyannote": MagicMock(),
                    "pyannote.audio": MagicMock(Pipeline=mock_pipeline_class),
                }):
                    turns = diarize_pyannote(b"dummy audio content", "audio.webm")
                    assert len(turns) == 1
                    assert turns[0] == {"start": 1.0, "end": 3.0, "speaker": "SPEAKER_01"}
