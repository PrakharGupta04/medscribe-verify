from backend.app.db.session import SessionLocal
from backend.app.db.models import Patient, Consultation, IntakeData, IntakeSession, QueueEntry
import json

db = SessionLocal()

patients = db.query(Patient).order_by(Patient.name).all()
print(f"Total patients: {len(patients)}")
for p in patients:
    consults = db.query(Consultation).filter(Consultation.patient_id == p.id).order_by(Consultation.created_at).all()
    intakes = db.query(IntakeData).filter(IntakeData.patient_id == p.id).all()
    queue = db.query(QueueEntry).filter(QueueEntry.patient_id == p.id).all()
    print(f"\nPatient: {p.name} | MRN={p.mrn} | id={p.id}")
    print(f"  Consultations: {len(consults)}")
    for c in consults:
        final = None
        if c.final_record:
            try:
                final = json.loads(c.final_record)
            except Exception:
                pass
        doctor = final.get("doctor_name") if final else None
        print(f"    id={c.id} | status={c.status} | session_id={c.session_id} | created={c.created_at} | finalized={c.finalized_at} | doctor={doctor}")
    print(f"  IntakeData: {len(intakes)}")
    for i in intakes:
        print(f"    id={i.id} | session_id={i.session_id} | complaint={i.chief_complaint} | created={i.created_at}")
    print(f"  QueueEntries: {len(queue)}")
    for q in queue:
        print(f"    id={q.id} | session_id={q.session_id} | status={q.status} | created={q.created_at}")

db.close()
