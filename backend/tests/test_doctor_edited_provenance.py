"""
Regression tests for T12: Provenance tracking of doctor-edited SOAP drafts.
Verifies that:
1. Updating a SOAP draft sets provenance to 'doctor-edited-draft' (NOT 'doctor-approved').
2. get_patient_longitudinal_record preserves 'doctor-edited-draft' provenance.
3. PDF export uses the label 'SOAP Note (Doctor-Edited Draft, Not Finalized)' for doctor-edited drafts.
4. run_pipeline with preserve_doctor_edits=True preserves the edited draft and its provenance.
5. Finalized consultation's final_record provenance remains unchanged ('doctor-approved-final-record').
"""

import json
from datetime import datetime, timezone
import pytest
from backend.app.db.models import Consultation, IntakeSession, Patient
from backend.app.schemas.consultation import SoapDraft
from backend.app.services.consultation_service import (
    finalize_consultation,
    run_pipeline,
    update_soap_draft,
)
from backend.app.services.record_service import (
    generate_patient_pdf,
    get_patient_longitudinal_record,
)


def _setup_patient_and_consultation(db_session):
    p = Patient(
        id="test-p-t12",
        name="T12 Test Patient",
        mrn="MRN-2026-T12",
        dob="1985-05-15",
        gender="Female",
        phone="9876543210",
    )
    db_session.add(p)
    db_session.flush()

    s = IntakeSession(
        id="test-s-t12",
        session_token="token-sess-t12",
        patient_id=p.id,
        status="active",
        expires_at=datetime.now(timezone.utc),
    )
    db_session.add(s)
    db_session.flush()

    initial_draft = SoapDraft(
        subjective="Original patient complaints.",
        objective="Vitals normal.",
        assessment="Viral fever.",
        plan="Rest and fluids.",
        provenance="ai-generated-draft-unverified",
        generated_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    c = Consultation(
        id="test-c-t12",
        patient_id=p.id,
        session_id=s.id,
        transcript="Doctor: Hello. Patient: Fever and cough.",
        soap_draft=initial_draft.model_dump_json(),
        status="in-progress",
    )
    db_session.add(c)
    db_session.commit()
    db_session.refresh(c)
    return p, s, c


def test_update_soap_draft_sets_doctor_edited_provenance(db_session):
    p, s, c = _setup_patient_and_consultation(db_session)

    updated = update_soap_draft(
        db=db_session,
        consultation_id=c.id,
        subjective="Edited subjective: 3 days of high fever.",
        objective="Temp 101F, chest clear.",
        assessment="Acute viral pharyngitis.",
        plan="Paracetamol 500mg TDS, warm saline gargles.",
    )

    saved_draft = SoapDraft.model_validate_json(updated.soap_draft)
    assert saved_draft.provenance == "doctor-edited-draft"
    assert saved_draft.provenance != "doctor-approved"
    assert saved_draft.provenance != "ai-generated-draft-unverified"


def test_longitudinal_record_passes_through_doctor_edited_provenance(db_session):
    p, s, c = _setup_patient_and_consultation(db_session)

    update_soap_draft(
        db=db_session,
        consultation_id=c.id,
        subjective="Edited subjective.",
        objective="Edited objective.",
        assessment="Edited assessment.",
        plan="Edited plan.",
    )

    record = get_patient_longitudinal_record(db_session, p.id)
    visit = record["visits"][0]
    soap = visit["soap"]
    assert soap is not None
    assert soap["provenance"] == "doctor-edited-draft"


def test_pdf_label_for_doctor_edited_draft(db_session):
    import base64
    import re
    import zlib

    p, s, c = _setup_patient_and_consultation(db_session)

    update_soap_draft(
        db=db_session,
        consultation_id=c.id,
        subjective="Edited subjective.",
        objective="Edited objective.",
        assessment="Edited assessment.",
        plan="Edited plan.",
    )

    pdf_bytes = generate_patient_pdf(db_session, p.id)
    assert pdf_bytes.startswith(b"%PDF")
    # Decompress ASCII85 + Flate encoded PDF content stream
    m = re.search(rb"stream\r?\n(.*?)~>endstream", pdf_bytes, re.DOTALL)
    assert m is not None, "Content stream must be present in PDF"
    decompressed = zlib.decompress(base64.a85decode(b"<~" + m.group(1) + b"~>", adobe=True))
    assert b"Doctor-Edited Draft, Not Finalized" in decompressed


def test_run_pipeline_preserves_doctor_edited_provenance(db_session, fake_llm):
    p, s, c = _setup_patient_and_consultation(db_session)

    # First update SOAP draft
    update_soap_draft(
        db=db_session,
        consultation_id=c.id,
        subjective="Doctor edited subjective notes.",
        objective="Doctor edited vitals.",
        assessment="Doctor edited diagnosis.",
        plan="Doctor edited treatment plan.",
    )

    # Run pipeline with preserve_doctor_edits=True
    run_pipeline(db=db_session, consultation_id=c.id, preserve_doctor_edits=True)

    db_session.refresh(c)
    saved_draft = SoapDraft.model_validate_json(c.soap_draft)
    assert saved_draft.provenance == "doctor-edited-draft"
    assert saved_draft.subjective == "Doctor edited subjective notes."


def test_finalized_consultation_final_record_provenance_unchanged(db_session):
    p, s, c = _setup_patient_and_consultation(db_session)

    # Update SOAP draft
    update_soap_draft(
        db=db_session,
        consultation_id=c.id,
        subjective="Doctor edited subjective notes.",
        objective="Doctor edited vitals.",
        assessment="Doctor edited diagnosis.",
        plan="Doctor edited treatment plan.",
    )

    # Finalize consultation
    finalized = finalize_consultation(
        db=db_session,
        consultation_id=c.id,
        doctor_name="Dr. Smith",
    )

    from backend.app.schemas.consultation import FinalMedicalRecord
    final_rec = FinalMedicalRecord.model_validate_json(finalized.final_record)
    assert final_rec.provenance == "doctor-approved-final-record"

    # Also check longitudinal record for finalized visit
    record = get_patient_longitudinal_record(db_session, p.id)
    visit = record["visits"][0]
    assert visit["is_finalized"] is True
    assert visit["soap"]["provenance"] == "doctor-approved"

