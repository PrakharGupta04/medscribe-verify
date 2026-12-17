import pytest
from datetime import datetime, timezone
from backend.app.db.models import Patient
from backend.app.services.intake_service import generate_next_mrn, submit_intake
from backend.app.schemas.intake import IntakeSubmitRequest


def test_mrn_generation_no_collision_after_deletion(db_session):
    year = datetime.now(timezone.utc).year
    # Create 3 patients
    p1 = Patient(name="Patient 1", mrn=f"MRN-{year}-0001")
    p2 = Patient(name="Patient 2", mrn=f"MRN-{year}-0002")
    p3 = Patient(name="Patient 3", mrn=f"MRN-{year}-0003")
    db_session.add_all([p1, p2, p3])
    db_session.commit()

    # Delete middle patient (p2)
    db_session.delete(p2)
    db_session.commit()

    # Generate next MRN - should be 0004, NOT 0003 (which would collide with p3)
    next_mrn = generate_next_mrn(db_session)
    assert next_mrn == f"MRN-{year}-0004"

    # Creating patient 4 with next_mrn should succeed without collision
    p4 = Patient(name="Patient 4", mrn=next_mrn)
    db_session.add(p4)
    db_session.commit()
    assert p4.mrn == f"MRN-{year}-0004"
