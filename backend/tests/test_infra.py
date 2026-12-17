from fastapi.testclient import TestClient


def test_fake_llm_fixture_works(client: TestClient, fake_llm):
    # 1. Create intake session, patient, and consultation
    s_res = client.post("/api/intake/sessions")
    token = s_res.json()["session_token"]
    sub_res = client.post(
        f"/api/intake/sessions/{token}/submit",
        json={
            "name": "Infra Test Patient",
            "selected_complaints": ["Fever"],
            "duration": "3 days",
            "severity": 5,
            "conditions": ["None of the above"],
        },
    )
    patient_id = sub_res.json()["patient_id"]
    cons_res = client.post("/api/consultations", json={"patient_id": patient_id, "session_id": token})
    consultation_id = cons_res.json()["id"]

    # 2. Add transcript
    client.put(
        f"/api/consultations/{consultation_id}/transcript",
        json={"transcript": "Patient reports fever for 3 days."},
    )

    # 3. Call extract (uses fake_llm, no live Groq call)
    ext_res = client.post(f"/api/consultations/{consultation_id}/extract")
    assert ext_res.status_code == 200
    ext_data = ext_res.json()["extracted_clinical_data"]
    assert ext_data is not None
    assert ext_data["symptoms"][0]["name"] == "Fever"
    assert ext_data["provenance"] == "ai-extracted"

    # 4. Call soap-draft (uses fake_llm, no live Groq call)
    soap_res = client.post(f"/api/consultations/{consultation_id}/soap-draft")
    assert soap_res.status_code == 200
    soap_data = soap_res.json()["soap_draft"]
    assert soap_data is not None
    assert soap_data["subjective"] == "Patient reports fever for 3 days."
    assert soap_data["provenance"] == "ai-generated-draft-unverified"
