import json
import pytest
from backend.app.schemas.consultation import (
    ConsultationResponse,
    ConsultationTranscriptUpdateRequest,
    DiarizationProposal,
    SpeakerSegment,
)
from backend.app.db.models import Consultation


def test_speaker_segment_schema():
    seg = SpeakerSegment(
        id="seg-1",
        start=0.0,
        end=2.5,
        speaker_label="SPEAKER_00",
        role="doctor",
        text="Hello, how can I help you today?",
        confidence=0.95,
    )
    assert seg.id == "seg-1"
    assert seg.start == 0.0
    assert seg.end == 2.5
    assert seg.role == "doctor"
    assert seg.confidence == 0.95


def test_diarization_proposal_schema_defaults():
    prop = DiarizationProposal(
        segments=[
            SpeakerSegment(
                id="seg-1",
                start=0.0,
                end=2.0,
                role="doctor",
                text="Hello.",
            )
        ],
        method="text_llm",
        warnings=["Low confidence segment"],
        transcript="Doctor: Hello.",
    )
    assert prop.method == "text_llm"
    assert prop.speakers_confirmed is False
    assert len(prop.segments) == 1
    assert len(prop.warnings) == 1


def test_consultation_response_parses_transcript_segments_json():
    seg_data = [
        {"id": "seg-1", "start": 0.0, "end": 1.5, "role": "patient", "text": "I have fever."}
    ]
    resp = ConsultationResponse.model_validate({
        "id": "c-123",
        "patient_id": "p-123",
        "status": "in-progress",
        "created_at": "2026-11-30T10:00:00Z",
        "updated_at": "2026-11-30T10:00:00Z",
        "transcript_segments": json.dumps(seg_data),
    })
    assert resp.transcript_segments is not None
    assert len(resp.transcript_segments) == 1
    assert resp.transcript_segments[0].role == "patient"
    assert resp.transcript_segments[0].text == "I have fever."


def test_consultation_transcript_update_request_optional_fields():
    # Backwards compatibility: old payload without segments
    old_req = ConsultationTranscriptUpdateRequest(transcript="Doctor: Hello.")
    assert old_req.transcript == "Doctor: Hello."
    assert old_req.segments is None
    assert old_req.diarization_method is None
    assert old_req.speakers_confirmed is None

    # New payload with segments
    new_req = ConsultationTranscriptUpdateRequest(
        transcript="Doctor: Hello.",
        segments=[SpeakerSegment(id="seg-1", start=0.0, end=1.0, role="doctor", text="Hello.")],
        diarization_method="text_llm",
        speakers_confirmed=True,
    )
    assert new_req.speakers_confirmed is True
    assert new_req.diarization_method == "text_llm"
    assert len(new_req.segments) == 1


def test_consultation_model_has_transcript_segments_column():
    assert hasattr(Consultation, "transcript_segments")
