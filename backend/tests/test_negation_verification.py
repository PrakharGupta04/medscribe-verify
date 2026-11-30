import pytest
from backend.app.schemas.consultation import ClinicalExtraction, SoapDraft
from backend.app.services.verification_service import verify_soap_claims, polarity


def test_polarity_detection():
    assert polarity("Denies headache.") == "negative"
    assert polarity("Patient: I have a severe headache.") == "positive"
    assert polarity("Patient reports fever.") == "positive"
    assert polarity("No fever.") == "negative"
    assert polarity("Denies chest pain.") == "negative"
    assert polarity("No chest pain at all.") == "negative"


def test_negation_aware_verification_conflicts():
    # 1. Denies headache vs severe headache -> conflicting
    t1 = "Patient: I have a severe headache since yesterday."
    c1 = ClinicalExtraction(symptoms=[], observations=[], diagnoses=[], plan=[])
    s1 = SoapDraft(
        subjective="Denies headache.",
        objective="Not documented.",
        assessment="Not explicitly documented.",
        plan="Not documented.",
    )
    res1 = verify_soap_claims(t1, c1, s1)
    sub1 = [c for c in res1.claims if c.section == "subjective"][0]
    assert sub1.status == "conflicting"
    assert res1.conflicting_count == 1

    # 2. Patient reports fever vs No fever -> conflicting
    t2 = "Clinician: Any fever? Patient: No fever."
    s2 = SoapDraft(
        subjective="Patient reports fever.",
        objective="Not documented.",
        assessment="Not explicitly documented.",
        plan="Not documented.",
    )
    res2 = verify_soap_claims(t2, c1, s2)
    sub2 = [c for c in res2.claims if c.section == "subjective"][0]
    assert sub2.status == "conflicting"

    # 3. Denies chest pain vs No chest pain at all -> supported
    t3 = "Doctor: Any chest pain? Patient: No chest pain at all."
    s3 = SoapDraft(
        subjective="Denies chest pain.",
        objective="Not documented.",
        assessment="Not explicitly documented.",
        plan="Not documented.",
    )
    res3 = verify_soap_claims(t3, c1, s3)
    sub3 = [c for c in res3.claims if c.section == "subjective"][0]
    assert sub3.status == "supported"


def test_deny_denying_denial_cues():
    assert polarity("Patient: I deny any nausea.") == "negative"
    assert polarity("Patient is denying nausea.") == "negative"
    assert polarity("Patient gives denial of nausea.") == "negative"

    t = "Doctor: Do you feel sick? Patient: I deny any nausea."
    c = ClinicalExtraction(symptoms=[], observations=[], diagnoses=[], plan=[])

    # 1. Transcript negative ("deny"), claim positive -> conflicting
    s_positive = SoapDraft(
        subjective="Patient reports nausea.",
        objective="Not documented.",
        assessment="Not explicitly documented.",
        plan="Not documented.",
    )
    res_pos = verify_soap_claims(t, c, s_positive)
    sub_pos = [item for item in res_pos.claims if item.section == "subjective"][0]
    assert sub_pos.status == "conflicting"

    # 2. Transcript negative ("deny"), claim negative ("Denies nausea") -> supported
    s_negative = SoapDraft(
        subjective="Denies nausea.",
        objective="Not documented.",
        assessment="Not explicitly documented.",
        plan="Not documented.",
    )
    res_neg = verify_soap_claims(t, c, s_negative)
    sub_neg = [item for item in res_neg.claims if item.section == "subjective"][0]
    assert sub_neg.status == "supported"

