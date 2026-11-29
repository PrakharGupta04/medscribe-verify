"""
Tests for T13: PDF single longitudinal assembly and diagnoses unverified labelling.
Verifies that:
1. Exporting patient PDF calls get_patient_longitudinal_record exactly once per request.
2. generate_patient_pdf accepts an optional pre-built record and preserves 2-arg signature.
3. PDF diagnoses block is labelled 'Diagnoses / Assessment (AI-Extracted, Unverified)'
   and includes '(AI-Extracted, Unverified)' suffix on each diagnosis bullet.
"""

import base64
import json
import re
import uuid
import zlib
from datetime import datetime, timezone
from unittest.mock import patch
import pytest
from backend.app.db.models import Consultation, IntakeSession, Patient
from backend.app.schemas.consultation import ClinicalExtraction
from backend.app.services.record_service import (
    generate_patient_pdf,
    get_patient_longitudinal_record,
)


def _create_patient_with_visit(db_session, diagnoses=None):
    uid = uuid.uuid4().hex[:8]
    p = Patient(
        id=f"p-t13-{uid}",
        name=f"T13 Patient {uid}",
        mrn=f"MRN-2026-T13-{uid}",
        dob="1992-03-10",
        gender="Male",
        phone="9876500130",
    )
    db_session.add(p)
    db_session.flush()

    s = IntakeSession(
        id=f"s-t13-{uid}",
        session_token=f"tok-t13-{uid}",
        patient_id=p.id,
        status="active",
        expires_at=datetime.now(timezone.utc),
    )
    db_session.add(s)
    db_session.flush()

    extraction = ClinicalExtraction(
        diagnoses=diagnoses or ["Acute Bronchitis", "Hypertension"],
    )

    c = Consultation(
        id=f"c-t13-{uid}",
        patient_id=p.id,
        session_id=s.id,
        transcript="Doctor: Patient has bronchitis. Patient: Okay.",
        extracted_clinical_data=extraction.model_dump_json(),
        status="in-progress",
    )
    db_session.add(c)
    db_session.commit()
    db_session.refresh(p)
    return p, c


def test_export_pdf_calls_longitudinal_record_once(client, db_session):
    p, c = _create_patient_with_visit(db_session)

    from backend.app.services import record_service

    orig_func = record_service.get_patient_longitudinal_record
    call_count = 0

    def spy_get_record(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        return orig_func(*args, **kwargs)

    with patch.object(record_service, "get_patient_longitudinal_record", side_effect=spy_get_record):
        res = client.get(f"/api/patients/{p.id}/record/pdf")
        assert res.status_code == 200
        assert res.content.startswith(b"%PDF")
        assert call_count == 1, f"Expected get_patient_longitudinal_record to be called once, called {call_count} times"


def test_generate_patient_pdf_with_prebuilt_record(db_session):
    p, c = _create_patient_with_visit(db_session)

    # 1. Calling with 2 args (db, patient_id) works
    pdf_bytes_2args = generate_patient_pdf(db_session, p.id)
    assert pdf_bytes_2args.startswith(b"%PDF")

    # 2. Calling with pre-built record does not re-fetch from db
    prebuilt_record = get_patient_longitudinal_record(db_session, p.id)
    with patch("backend.app.services.record_service.get_patient_longitudinal_record") as mock_get:
        pdf_bytes_prebuilt = generate_patient_pdf(db_session, p.id, record=prebuilt_record)
        assert pdf_bytes_prebuilt.startswith(b"%PDF")
        mock_get.assert_not_called()


def test_pdf_diagnoses_labelled_unverified(db_session):
    p, c = _create_patient_with_visit(db_session, diagnoses=["Type 2 Diabetes Mellitus"])

    pdf_bytes = generate_patient_pdf(db_session, p.id)
    assert pdf_bytes.startswith(b"%PDF")

    m = re.search(rb"stream\r?\n(.*?)~>endstream", pdf_bytes, re.DOTALL)
    assert m is not None
    decompressed = zlib.decompress(base64.a85decode(b"<~" + m.group(1) + b"~>", adobe=True))

    assert b"Diagnoses / Assessment \\(AI-Extracted, Unverified\\)" in decompressed
    assert b"Type 2 Diabetes Mellitus" in decompressed
    assert b"\\(AI-Extracted, Unverified\\)" in decompressed
