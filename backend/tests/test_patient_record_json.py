"""
Tests for T2: GET /api/patients/{patient_id}/record JSON endpoint and computed problem_list.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.app.db.models import Consultation, IntakeData, IntakeSession, Patient


def _make_patient(db, name="T2 Patient") -> Patient:
    uid = uuid.uuid4().hex[:8]
    p = Patient(
        id=f"p-t2-{uid}",
        mrn=f"MRN-2026-T2-{uid}",
        name=name,
        dob="1990-01-01",
        phone="9876500200",
        gender="Female",
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _make_visit(
    db,
    patient_id: str,
    created_at: datetime,
    extracted: dict | None = None,
    conditions: list[str] | None = None,
) -> Consultation:
    uid = uuid.uuid4().hex[:8]
    s = IntakeSession(
        id=f"s-t2-{uid}",
        session_token=f"tok-t2-{uid}",
        patient_id=patient_id,
        status="submitted",
        expires_at=created_at + timedelta(hours=24),
        submitted_at=created_at,
        created_at=created_at,
        updated_at=created_at,
    )
    db.add(s)
    db.flush()

    if conditions is not None:
        intake = IntakeData(
            id=f"i-t2-{uid}",
            session_id=s.id,
            patient_id=patient_id,
            chief_complaint="Follow-up",
            symptoms=json.dumps(["Fatigue"]),
            duration="3 days",
            severity=4,
            adaptive_responses=json.dumps({}),
            conditions=json.dumps(conditions),
            medications="None",
            allergies="None",
            provenance="patient-reported",
            created_at=created_at,
            submitted_at=created_at,
        )
        db.add(intake)

    c = Consultation(
        id=f"c-t2-{uid}",
        patient_id=patient_id,
        session_id=s.id,
        status="in-progress",
        transcript="Doctor: Hello. Patient: Hi.",
        extracted_clinical_data=json.dumps(extracted) if extracted is not None else None,
        created_at=created_at,
        updated_at=created_at,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return c


def test_get_patient_record_unknown_patient_404(client):
    res = client.get("/api/patients/nonexistent-patient-id/record")
    assert res.status_code == 404


def test_get_patient_record_empty_visits_returns_200(client, db_session):
    p = _make_patient(db_session, name="No Visits Patient")
    res = client.get(f"/api/patients/{p.id}/record")
    assert res.status_code == 200
    body = res.json()
    assert body["patient"]["id"] == p.id
    assert body["total_visits"] == 0
    assert body["visits"] == []
    assert body["problem_list"] == []


def test_problem_list_tracking_and_latest_visit_semantics(client, db_session):
    base = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
    p = _make_patient(db_session, name="Multi Visit Patient")

    # Visit 1: Penicillin allergy, Metformin med, Diabetes condition
    _make_visit(
        db_session,
        p.id,
        created_at=base,
        conditions=["Diabetes", "None of the above"],
        extracted={
            "symptoms": [{"name": "Fatigue"}],
            "medications": [{"name": "Metformin", "dose": "500mg"}],
            "allergies": [
                {"substance": "Penicillin", "reaction": "rash"},
                {"substance": "NKDA"},
                {"substance": "No known drug allergies"},
            ],
            "diagnoses": [],
            "negative_findings": [],
        },
    )

    # Visit 2: Penicillin (case/spacing variant), new diagnosis, no Metformin
    _make_visit(
        db_session,
        p.id,
        created_at=base + timedelta(days=30),
        conditions=["Diabetes"],
        extracted={
            "symptoms": [],
            "medications": [],
            "allergies": [{"substance": "  penicillin ", "reaction": "rash"}],
            "diagnoses": ["Type 2 Diabetes"],
            "negative_findings": [],
        },
    )

    # Visit 3: Started consultation with NO extracted_clinical_data yet
    _make_visit(
        db_session,
        p.id,
        created_at=base + timedelta(days=60),
        conditions=None,
        extracted=None,
    )

    res = client.get(f"/api/patients/{p.id}/record")
    assert res.status_code == 200
    data = res.json()
    assert "problem_list" in data
    problems = data["problem_list"]

    # NKDA-style strings must never appear
    assert not any("nkda" in item["value"].lower() or "no known" in item["value"].lower() for item in problems)
    # "None of the above" must never appear
    assert not any("none of the above" in item["value"].lower() for item in problems)

    by_key = {(item["category"], item["value"].lower()): item for item in problems}

    allergy = by_key[("allergy", "penicillin")]
    assert allergy["first_visit_number"] == 1
    assert allergy["last_mentioned_visit_number"] == 2
    assert allergy["mention_count"] == 2
    assert allergy["status"] == "mentioned_in_latest_visit"
    assert allergy["provenance"] == "ai-extracted-unverified"

    med = by_key[("medication", "metformin")]
    assert med["first_visit_number"] == 1
    assert med["last_mentioned_visit_number"] == 1
    assert med["mention_count"] == 1
    assert med["status"] == "not_mentioned_in_latest_visit"
    assert med["provenance"] == "ai-extracted-unverified"

    diag = by_key[("diagnosis", "type 2 diabetes")]
    assert diag["first_visit_number"] == 2
    assert diag["last_mentioned_visit_number"] == 2
    assert diag["mention_count"] == 1
    assert diag["status"] == "mentioned_in_latest_visit"
    assert diag["provenance"] == "ai-extracted-unverified"

    cond = by_key[("condition", "diabetes")]
    assert cond["provenance"] == "patient-reported"
    assert cond["mention_count"] == 2
    assert cond["status"] == "mentioned_in_latest_visit"

    allowed_statuses = {"mentioned_in_latest_visit", "not_mentioned_in_latest_visit"}
    for item in problems:
        assert item["status"] in allowed_statuses
        assert "resolved" not in item["status"].lower()


def test_problem_list_patient_isolation(client, db_session):
    base = datetime(2026, 2, 1, 9, 0, tzinfo=timezone.utc)
    p1 = _make_patient(db_session, name="Patient Alpha")
    p2 = _make_patient(db_session, name="Patient Beta")

    _make_visit(
        db_session,
        p1.id,
        created_at=base,
        extracted={
            "allergies": [{"substance": "Sulfa Drugs"}],
            "medications": [{"name": "Amlodipine"}],
            "diagnoses": ["Essential Hypertension"],
        },
    )
    _make_visit(
        db_session,
        p2.id,
        created_at=base,
        extracted={
            "allergies": [{"substance": "Latex"}],
            "medications": [{"name": "Atorvastatin"}],
            "diagnoses": ["Hyperlipidemia"],
        },
    )

    r1 = client.get(f"/api/patients/{p1.id}/record").json()
    r2 = client.get(f"/api/patients/{p2.id}/record").json()

    vals1 = {x["value"] for x in r1["problem_list"]}
    vals2 = {x["value"] for x in r2["problem_list"]}

    assert "Sulfa Drugs" in vals1
    assert "Latex" not in vals1
    assert "Atorvastatin" not in vals1
    assert "Latex" in vals2
    assert "Sulfa Drugs" not in vals2
    assert "Amlodipine" not in vals2


def test_resolved_never_appears_in_record_service_source():
    src = Path("backend/app/services/record_service.py").read_text(encoding="utf-8").lower()
    assert "resolved" not in src
