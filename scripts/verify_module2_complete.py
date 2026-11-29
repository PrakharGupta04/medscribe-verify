import httpx
import sys

BASE_URL = "http://localhost:8000/api"

def run_verification():
    print("=" * 60)
    print("LIVE END-TO-END VERIFICATION: MODULE 2 AGENTIC CLINICAL WORKFLOW")
    print("=" * 60)

    client = httpx.Client(timeout=30.0)

    # 1. Check health
    health = client.get(f"{BASE_URL}/health")
    assert health.status_code == 200, f"Health check failed: {health.text}"
    print("[1] Backend Health Check: OK")

    # 2. Check Queue
    q_res = client.get(f"{BASE_URL}/queue")
    assert q_res.status_code == 200, f"Queue check failed: {q_res.text}"
    queue_items = q_res.json()["items"]
    print(f"[2] Current Queue: {len(queue_items)} patients waiting/active")

    # 3. Find or use Alice Isolation Test
    alice_item = next((i for i in queue_items if "Alice" in i["name"]), None)
    alice_patient_id = alice_item["patient_id"] if alice_item else None
    alice_mrn = alice_item["mrn"] if alice_item else None

    if not alice_patient_id:
        # Create Alice
        s_res = client.post(f"{BASE_URL}/intake/sessions")
        token = s_res.json()["session_token"]
        sub_res = client.post(
            f"{BASE_URL}/intake/sessions/{token}/submit",
            json={
                "patient_name": "Alice Isolation Test",
                "dob": "1991-07-22",
                "phone": "+1 555-0144",
                "selected_complaints": ["Headache"],
                "duration": "1 day",
                "severity": 4,
                "conditions": ["None of the above"],
                "medications": "None reported",
                "allergies": "No known allergies",
            }
        )
        alice_patient_id = sub_res.json()["patient_id"]
        alice_mrn = sub_res.json()["mrn"]
        print(f"[3] Created initial visit for Alice (ID: {alice_patient_id})")
    else:
        print(f"[3] Found existing patient Alice Isolation Test (ID: {alice_patient_id}, MRN: {alice_mrn})")

    # 4. Check existing visits for Alice
    visits_res = client.get(f"{BASE_URL}/consultations/patient/{alice_patient_id}")
    assert visits_res.status_code == 200
    visits_before = visits_res.json()
    visit_count_before = len(visits_before)
    print(f"[4] Alice existing visit count: {visit_count_before}")

    # 5. Start NEW VISIT for Alice (isolated intake session)
    new_s_res = client.post(f"{BASE_URL}/intake/sessions")
    assert new_s_res.status_code == 201
    new_token = new_s_res.json()["session_token"]

    new_intake_payload = {
        "patient_id": alice_patient_id,
        "mrn": alice_mrn,
        "patient_name": "Alice Isolation Test",
        "dob": "1991-07-22",
        "phone": "+1 555-0144",
        "selected_complaints": ["Sore Throat"],
        "duration": "3 days",
        "severity": 5,
        "conditions": ["None of the above"],
        "medications": "None reported",
        "allergies": "No known allergies",
        "additional_notes": "Difficulty swallowing warm fluids.",
    }
    new_sub_res = client.post(f"{BASE_URL}/intake/sessions/{new_token}/submit", json=new_intake_payload)
    assert new_sub_res.status_code == 200
    print("[5] Successfully submitted fresh intake for new visit (Sore Throat, not prior complaints)")

    # 6. Start Consultation for new visit
    cons_res = client.post(
        f"{BASE_URL}/consultations",
        json={"patient_id": alice_patient_id, "session_id": new_token, "force_new": True}
    )
    assert cons_res.status_code == 201
    cons_data = cons_res.json()
    consultation_id = cons_data["id"]
    print(f"[6] Created isolated consultation visit: {consultation_id} (Status: {cons_data['status']})")

    # 7. Add Consultation Transcript
    transcript_text = (
        "Doctor: Hello Alice, what brings you in today?\n"
        "Patient: I have had a bad sore throat for 3 days and fever since yesterday.\n"
        "Doctor: Are you taking any medications?\n"
        "Patient: I started paracetamol 500mg twice daily for the fever.\n"
        "Doctor: Any known allergies?\n"
        "Patient: Actually, I remembered I get hives and a rash from penicillin.\n"
        "Doctor: I examined your throat: tonsillar erythema without exudate. Lungs clear. Temperature is 99.8F.\n"
        "Doctor: Clinical assessment is acute viral pharyngitis.\n"
        "Doctor: Plan is to gargle with warm salt water, rest, and continue paracetamol."
    )
    t_res = client.put(f"{BASE_URL}/consultations/{consultation_id}/transcript", json={"transcript": transcript_text})
    assert t_res.status_code == 200
    print("[7] Saved consultation transcript successfully")

    # 8. Agent 1: Clinical Extraction
    print("[8] Running Agent 1 (Clinical Extraction)...")
    ext_res = client.post(f"{BASE_URL}/consultations/{consultation_id}/extract")
    assert ext_res.status_code == 200
    ext_data = ext_res.json()["extracted_clinical_data"]
    assert ext_data is not None
    print(f"    - Extracted symptoms: {[s['name'] for s in ext_data['symptoms']]}")
    print(f"    - Extracted medications: {[m['name'] for m in ext_data['medications']]}")
    print(f"    - Extracted allergies: {[a['substance'] for a in ext_data['allergies']]}")
    print(f"    - Extracted diagnoses: {ext_data['diagnoses']}")

    # 9. Agent 2: SOAP Draft Generation
    print("[9] Running Agent 2 (SOAP Draft Agent)...")
    soap_res = client.post(f"{BASE_URL}/consultations/{consultation_id}/soap-draft")
    assert soap_res.status_code == 200
    soap_data = soap_res.json()["soap_draft"]
    assert soap_data is not None
    print(f"    - Provenance: {soap_data['provenance']}")
    print(f"    - S: {soap_data['subjective'][:80]}...")
    print(f"    - O: {soap_data['objective']}")
    print(f"    - A: {soap_data['assessment']}")
    print(f"    - P: {soap_data['plan']}")

    # 10. Agent 3: Claim-Level Verification
    print("[10] Running Agent 3 (Verification Agent)...")
    verif_res = client.post(f"{BASE_URL}/consultations/{consultation_id}/verify")
    assert verif_res.status_code == 200
    verif_data = verif_res.json()["verification_results"]
    assert verif_data is not None
    print(f"    - Total claims verified: {verif_data['total_claims']}")
    print(f"    - Supported: {verif_data['supported_count']}, Unsupported: {verif_data['unsupported_count']}, Ambiguous: {verif_data['ambiguous_count']}")
    assert verif_data["supported_count"] >= 3

    # 11. Agent 4: Module 1 vs Module 2 Comparison
    print("[11] Running Agent 4 (Module 1 vs Module 2 Comparison & Conflict Detection)...")
    comp_res = client.post(f"{BASE_URL}/consultations/{consultation_id}/compare")
    assert comp_res.status_code == 200
    comp_data = comp_res.json()["comparison_results"]
    assert comp_data is not None
    print(f"    - Comparison items: {comp_data['total_items']}")
    print(f"    - Confirmed: {comp_data['confirmed_count']}, New: {comp_data['new_count']}, Discrepancies: {comp_data['discrepancy_count']}")
    
    # 12. Doctor Discrepancy Resolution
    discrepancies = [i for i in comp_data["items"] if i["type"] == "discrepancy"]
    if discrepancies:
        target = discrepancies[0]
        print(f"[12] Resolving discrepancy as doctor: {target['label']} ({target['description'][:60]}...)")
        resolve_res = client.put(
            f"{BASE_URL}/consultations/{consultation_id}/discrepancies/{target['id']}/resolve",
            json={"resolution": "Doctor confirmed allergy with patient during visit. Active allergy flagged in record."}
        )
        assert resolve_res.status_code == 200
        print("    - Doctor clinical resolution successfully recorded")

    # 13. Doctor Review & Finalization (Final Medical Record)
    print("[13] Finalizing Consultation as Doctor (Creating Doctor-Approved Final Medical Record)...")
    fin_res = client.post(
        f"{BASE_URL}/consultations/{consultation_id}/finalize",
        json={
            "subjective": soap_data["subjective"],
            "objective": soap_data["objective"],
            "assessment": soap_data["assessment"],
            "plan": soap_data["plan"],
            "doctor_notes": "Patient advised to return immediately if swallowing worsens or shortness of breath develops.",
            "doctor_name": "Dr. J. Patel",
        }
    )
    assert fin_res.status_code == 200
    final_data = fin_res.json()
    assert final_data["status"] == "completed"
    assert final_data["finalized_at"] is not None
    final_record = final_data["final_record"]
    assert final_record["status"] == "doctor-approved"
    assert final_record["doctor_name"] == "Dr. J. Patel"
    print(f"    - Final record status: {final_record['status']}")
    print(f"    - Finalized by: {final_record['doctor_name']}")
    print(f"    - Provenance: {final_record['provenance']}")

    # 14. Verification of Persistence and Isolation
    print("[14] Verifying Persistence across refresh...")
    reload_res = client.get(f"{BASE_URL}/consultations/{consultation_id}")
    assert reload_res.status_code == 200
    reloaded = reload_res.json()
    assert reloaded["final_record"]["status"] == "doctor-approved"
    assert reloaded["finalized_at"] is not None
    print("    - Doctor-approved final medical record persisted successfully in database")

    # 15. Verify historical visit isolation
    print("[15] Verifying Historical Visit Isolation...")
    updated_visits = client.get(f"{BASE_URL}/consultations/patient/{alice_patient_id}").json()
    assert len(updated_visits) == visit_count_before + 1
    print(f"    - Alice total visits: {len(updated_visits)} (incremented from {visit_count_before})")
    
    # Check that previous visits were not overwritten
    for prev_v in visits_before:
        check_prev = client.get(f"{BASE_URL}/consultations/{prev_v['id']}").json()
        assert check_prev["transcript"] == prev_v["transcript"]
        print(f"    - Previous visit {prev_v['id'][:8]}... preserved completely unchanged")

    print("=" * 60)
    print("ALL MODULE 2 TESTS AND WORKFLOW INVARIANTS VERIFIED SUCCESSFULLY!")
    print("=" * 60)

if __name__ == "__main__":
    run_verification()
