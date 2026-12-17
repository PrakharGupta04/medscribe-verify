import pytest
from backend.app.schemas.consultation import ClinicalExtraction, SoapDraft
from backend.app.services.verification_service import verify_soap_claims, find_matching_snippet, has_term


def test_transcript_attempt_word_boundary_does_not_trigger_temp_vital():
    transcript = "The patient was resting comfortably in chair. He did not attempt to stand."
    clinical_data = ClinicalExtraction(
        symptoms=[],
        duration=None,
        severity=None,
        observations=[],
        diagnoses=[],
        plan=[],
    )
    soap_draft = SoapDraft(
        subjective="Patient was resting comfortably in chair.",
        objective="Not documented.",
        assessment="Not explicitly documented.",
        plan="Not documented.",
    )

    results = verify_soap_claims(transcript, clinical_data, soap_draft)
    obj_claims = [c for c in results.claims if c.section == "objective"]
    assert len(obj_claims) == 1
    # Without word boundaries, "attempt" matched "temp" and made this ambiguous instead of supported
    assert obj_claims[0].status == "supported"
    assert "Absence confirmed" in obj_claims[0].evidence


def test_has_term_word_boundaries_and_temp():
    terms = ["bp", "temp", "pulse", "spo2", "saturation", "heart rate", "blood pressure", "exam:", "examination:"]

    # "attempt", "contempt", "Campbell", "subpoena" must NOT match
    assert not has_term("The patient made no attempt to stand.", terms)
    assert not has_term("Dr. Campbell examined the patient.", terms)
    assert not has_term("A contempt of court issue.", terms)

    # "temp" and "temperature" MUST match
    assert has_term("Patient temp was 98.6.", terms)
    assert has_term("Patient temperature was 99.1.", terms)
    assert has_term("BP was 120/80.", terms)
    assert has_term("exam: normal throat.", terms)


def test_find_matching_snippet_whole_word_matching():
    transcript = "The patient has a severe toothache and headache."
    # A claim containing "ache" as a word should not match "toothache" as substring
    snippet = find_matching_snippet("Patient reports ache.", transcript)
    assert snippet is None

    # Full word match works
    snippet2 = find_matching_snippet("Patient reports severe toothache.", transcript)
    assert snippet2 == transcript

