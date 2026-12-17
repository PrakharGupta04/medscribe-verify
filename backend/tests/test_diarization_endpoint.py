import json
from unittest.mock import patch, MagicMock
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.core.config import settings
from backend.app.db.session import SessionLocal
from backend.app.db.models import Patient, Consultation
from backend.app.services.consultation_service import utc_now
from backend.app.services.diarization_service import (
    DiarizationUnavailable,
    propose_diarization,
)
from backend.app.schemas.consultation import DiarizationProposal, SpeakerSegment

client = TestClient(app)


@pytest.fixture
def test_consultation():
    db = SessionLocal()
    try:
        import uuid
        patient = Patient(
            name="Diarize Test Patient",
            mrn=f"MRN-{uuid.uuid4().hex[:8].upper()}",
            gender="Male",
        )
        db.add(patient)
        db.flush()

        consultation = Consultation(
            patient_id=patient.id,
            status="in-progress",
            transcript="",
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        db.add(consultation)
        db.commit()
        db.refresh(consultation)
        yield consultation
    finally:
        db.close()


def test_diarize_endpoint_backend_off(test_consultation):
    with patch.object(settings, "DIARIZATION_BACKEND", "off"):
        resp = client.post(
            f"/api/consultations/{test_consultation.id}/diarize",
            files={"audio": ("sample.webm", b"RIFF" + b"\x00" * 500, "audio/webm")},
        )
        assert resp.status_code == 400
        assert "disabled" in resp.json()["detail"].lower()


def test_diarize_endpoint_consultation_not_found():
    resp = client.post(
        "/api/consultations/nonexistent-id-12345/diarize",
        files={"audio": ("sample.webm", b"RIFF" + b"\x00" * 500, "audio/webm")},
    )
    assert resp.status_code == 404


def test_diarize_endpoint_consultation_finalized(test_consultation):
    db = SessionLocal()
    try:
        c = db.query(Consultation).filter(Consultation.id == test_consultation.id).first()
        c.finalized_at = utc_now()
        c.status = "finalized"
        db.commit()
    finally:
        db.close()

    resp = client.post(
        f"/api/consultations/{test_consultation.id}/diarize",
        files={"audio": ("sample.webm", b"RIFF" + b"\x00" * 500, "audio/webm")},
    )
    assert resp.status_code == 400
    assert "finalized" in resp.json()["detail"].lower()


def test_diarize_endpoint_empty_file(test_consultation):
    resp = client.post(
        f"/api/consultations/{test_consultation.id}/diarize",
        files={"audio": ("sample.webm", b"", "audio/webm")},
    )
    assert resp.status_code == 400
    assert "empty" in resp.json()["detail"].lower()


def test_diarize_endpoint_file_too_large(test_consultation):
    with patch.object(settings, "DIARIZATION_MAX_AUDIO_MB", 1):
        huge_bytes = b"\x00" * (2 * 1024 * 1024)
        resp = client.post(
            f"/api/consultations/{test_consultation.id}/diarize",
            files={"audio": ("sample.webm", huge_bytes, "audio/webm")},
        )
        assert resp.status_code == 413


def test_diarize_endpoint_success_does_not_mutate_db(test_consultation):
    mock_proposal = DiarizationProposal(
        segments=[
            SpeakerSegment(id="seg-1", start=0.0, end=1.5, speaker_label="spk_0", role="doctor", text="How are you?"),
            SpeakerSegment(id="seg-2", start=1.6, end=3.0, speaker_label="spk_1", role="patient", text="I have pain."),
        ],
        transcript="Doctor: How are you?\nPatient: I have pain.",
        method="text_llm",
        confidence=0.8,
        warnings=[],
        speakers_confirmed=False,
    )

    with patch("backend.app.api.routes.consultations.propose_diarization", return_value=mock_proposal):
        resp = client.post(
            f"/api/consultations/{test_consultation.id}/diarize",
            files={"audio": ("sample.webm", b"RIFF" + b"\x00" * 500, "audio/webm")},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["method"] == "text_llm"
        assert len(data["segments"]) == 2
        assert "Doctor: How are you?" in data["transcript"]

        # Clinical Invariant: Consultation in DB was NOT automatically changed
        db = SessionLocal()
        try:
            c = db.query(Consultation).filter(Consultation.id == test_consultation.id).first()
            assert c.transcript == ""
            assert c.transcript_segments is None
        finally:
            db.close()


def test_update_consultation_transcript_with_segments(test_consultation):
    payload = {
        "transcript": "Doctor: How are you?\nPatient: I have pain.",
        "segments": [
            {"id": "seg-1", "start": 0.0, "end": 1.5, "speaker_label": "spk_0", "role": "doctor", "text": "How are you?"},
            {"id": "seg-2", "start": 1.6, "end": 3.0, "speaker_label": "spk_1", "role": "patient", "text": "I have pain."},
        ],
        "diarization_method": "text_llm",
        "speakers_confirmed": True,
    }

    resp = client.put(f"/api/consultations/{test_consultation.id}/transcript", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["transcript"] == payload["transcript"]
    assert len(data["transcript_segments"]) == 2
    assert data["transcript_segments"][0]["role"] == "doctor"

    db = SessionLocal()
    try:
        c = db.query(Consultation).filter(Consultation.id == test_consultation.id).first()
        assert c.transcript_segments is not None
        parsed = json.loads(c.transcript_segments)
        assert len(parsed) == 2
    finally:
        db.close()


def test_propose_diarization_pyannote_fallback_to_text_llm():
    mock_whisper_segments = [
        {"start": 0.0, "end": 1.0, "text": "Good morning."},
        {"start": 1.2, "end": 2.5, "text": "I feel dizzy."},
    ]

    with patch("backend.app.services.diarization_service.transcribe_with_segments", return_value=mock_whisper_segments):
        with patch("backend.app.services.diarization_service.diarize_pyannote", side_effect=DiarizationUnavailable("ffmpeg missing")):
            with patch("backend.app.services.diarization_service.assign_roles_text_llm", return_value=["doctor", "patient"]):
                proposal = propose_diarization(
                    b"dummy audio",
                    filename="sample.webm",
                    backend_preference="pyannote",
                )
                assert proposal.method == "text_llm"
                assert any("Pyannote diarization unavailable" in w for w in proposal.warnings)
                assert len(proposal.segments) == 2
                assert proposal.segments[0].role == "doctor"
                assert proposal.segments[1].role == "patient"
