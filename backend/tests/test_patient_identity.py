import pytest
from backend.app.schemas.intake import IntakeSubmitRequest
from backend.app.services.intake_service import create_session, submit_intake


def test_identity_matching_dob_distinction(db_session):
    # 1. Create first patient
    s1 = create_session(db_session)
    req1 = IntakeSubmitRequest(
        name="Rajesh Kumar",
        phone="9876543210",
        dob="1975-04-12",
        selected_complaints=["Fever"],
        duration="1–2 days",
        severity=5,
    )
    res1 = submit_intake(db_session, s1.session_token, req1)
    patient1_id = res1.patient_id

    # 2. Patient with same name + phone, but DIFFERENT DOB (e.g. child with same name/phone)
    s2 = create_session(db_session)
    req2 = IntakeSubmitRequest(
        name="Rajesh Kumar",
        phone="9876543210",
        dob="2005-09-20",
        selected_complaints=["Cough"],
        duration="3–5 days",
        severity=4,
    )
    res2 = submit_intake(db_session, s2.session_token, req2)
    # Must create a separate new patient, not merge
    assert res2.patient_id != patient1_id

    # 3. Patient with same name + phone + SAME DOB
    s3 = create_session(db_session)
    req3 = IntakeSubmitRequest(
        name="Rajesh Kumar",
        phone="9876543210",
        dob="1975-04-12",
        selected_complaints=["Headache"],
        duration="1 day",
        severity=3,
    )
    res3 = submit_intake(db_session, s3.session_token, req3)
    # Must match original patient
    assert res3.patient_id == patient1_id
