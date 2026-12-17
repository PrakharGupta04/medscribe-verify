from datetime import datetime, timedelta
from backend.app.db.models import Patient, IntakeSession, QueueEntry
from backend.app.services.queue_service import get_queue_list


def test_get_queue_list_does_not_modify_updated_at(db_session):
    past_time = datetime(2025, 1, 1, 12, 0, 0)
    patient = Patient(
        id="test-ro-p1",
        mrn="MRN-2025-0001",
        name="Test Patient",
        dob="01/01/1990",
        phone="9999999999",
        gender="Other",
        created_at=past_time,
        updated_at=past_time,
    )
    db_session.add(patient)
    session = IntakeSession(
        id="test-ro-s1",
        session_token="token-ro-1",
        patient_id=patient.id,
        expires_at=past_time + timedelta(hours=24),
        created_at=past_time,
    )
    db_session.add(session)
    entry = QueueEntry(
        id="test-ro-q1",
        patient_id=patient.id,
        session_id=session.id,
        position=5,
        wait_time_minutes=50,
        status="waiting",
        created_at=past_time,
        updated_at=past_time,
    )
    db_session.add(entry)
    db_session.commit()

    # Verify initial updated_at
    saved = db_session.query(QueueEntry).filter(QueueEntry.id == "test-ro-q1").first()
    assert saved.updated_at == past_time

    # Call get_queue_list (first time)
    res1 = get_queue_list(db_session)
    assert len(res1.items) == 1
    assert res1.items[0].position == 1

    # Call get_queue_list (second time)
    res2 = get_queue_list(db_session)
    assert len(res2.items) == 1

    # Check that updated_at in DB was NOT modified by read operations
    refreshed_entry = db_session.query(QueueEntry).filter(QueueEntry.id == "test-ro-q1").first()
    assert refreshed_entry.updated_at == past_time

