import pytest
from backend.app.db.models import Consultation, IntakeData
from backend.app.schemas.consultation import ClinicalExtraction, ExtractedMedication, ExtractedAllergy
from backend.app.services.comparison_service import compare_intake_and_consultation


def test_medication_matching_whole_word_regex():
    intake = IntakeData(
        id="intake-1",
        patient_id="p-1",
        chief_complaint="Fever",
        symptoms="[]",
        duration="1 day",
        severity=3,
        conditions="[]",
        medications="Paracetamol 500mg once daily",
        allergies="None",
    )
    # Consultation has partial name "Para"
    extraction = ClinicalExtraction(
        symptoms=[],
        observations=[],
        diagnoses=[],
        medications=[ExtractedMedication(name="Para")],
        allergies=[],
        plan=[],
    )
    consultation = Consultation(
        id="c-1",
        patient_id="p-1",
        extracted_clinical_data=extraction.model_dump_json(),
    )

    results = compare_intake_and_consultation(intake, consultation, extraction)
    med_items = [i for i in results.items if i.category == "medications"]
    # "Para" must NOT match "Paracetamol" as confirmed
    confirmed_meds = [i for i in med_items if i.type == "confirmed"]
    assert len(confirmed_meds) == 0

    # It must be treated as new_in_consultation
    new_meds = [i for i in med_items if i.type == "new_in_consultation"]
    assert len(new_meds) == 1
    assert "Para" in new_meds[0].consultation_value


def test_allergy_matching_stop_tokens():
    # 1. Intake: "Penicillin - mild rash" vs Consultation: "Penicillin" -> confirmed
    intake1 = IntakeData(
        id="intake-1",
        patient_id="p-1",
        chief_complaint="Cough",
        symptoms="[]",
        duration="1 day",
        severity=3,
        conditions="[]",
        medications="None",
        allergies="Penicillin - mild rash",
    )
    extraction1 = ClinicalExtraction(
        symptoms=[],
        observations=[],
        diagnoses=[],
        medications=[],
        allergies=[ExtractedAllergy(substance="Penicillin")],
        plan=[],
    )
    consultation1 = Consultation(id="c-1", patient_id="p-1")
    res1 = compare_intake_and_consultation(intake1, consultation1, extraction1)
    alg1 = [i for i in res1.items if i.category == "allergies"]
    assert any(i.type == "confirmed" and "Penicillin" in i.consultation_value for i in alg1)

    # 2. Intake: "Sulfa drugs" vs Consultation: "Penicillin" -> NOT confirmed
    intake2 = IntakeData(
        id="intake-2",
        patient_id="p-1",
        chief_complaint="Cough",
        symptoms="[]",
        duration="1 day",
        severity=3,
        conditions="[]",
        medications="None",
        allergies="Sulfa drugs",
    )
    res2 = compare_intake_and_consultation(intake2, consultation1, extraction1)
    alg2 = [i for i in res2.items if i.category == "allergies"]
    assert not any(i.type == "confirmed" for i in alg2)
    assert any(i.type == "discrepancy" and "Penicillin" in i.consultation_value for i in alg2)
