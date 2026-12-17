import pytest
from scripts.eval_role_labeling import compute_metrics


def test_compute_metrics_perfect():
    gold = ["doctor", "patient", "doctor"]
    pred = ["doctor", "patient", "doctor"]
    metrics = compute_metrics(gold, pred)
    assert metrics["total"] == 3
    assert metrics["correct"] == 3
    assert metrics["accuracy"] == 1.0
    assert metrics["unknown_count"] == 0
    assert metrics["unknown_rate"] == 0.0
    assert metrics["confusion_matrix"]["doctor_as_patient"] == 0
    assert metrics["confusion_matrix"]["patient_as_doctor"] == 0


def test_compute_metrics_all_unknown():
    gold = ["doctor", "patient", "doctor", "patient"]
    pred = ["unknown", "unknown", "unknown", "unknown"]
    metrics = compute_metrics(gold, pred)
    assert metrics["total"] == 4
    assert metrics["correct"] == 0
    assert metrics["accuracy"] == 0.0
    assert metrics["unknown_count"] == 4
    assert metrics["unknown_rate"] == 1.0


def test_compute_metrics_confusions():
    gold = ["doctor", "patient", "doctor", "patient"]
    pred = ["patient", "doctor", "doctor", "unknown"]
    metrics = compute_metrics(gold, pred)
    assert metrics["total"] == 4
    assert metrics["correct"] == 1
    assert metrics["accuracy"] == 0.25
    assert metrics["unknown_count"] == 1
    assert metrics["unknown_rate"] == 0.25
    assert metrics["confusion_matrix"]["doctor_as_patient"] == 1
    assert metrics["confusion_matrix"]["patient_as_doctor"] == 1
    assert metrics["confusion_matrix"]["doctor_as_doctor"] == 1
    assert metrics["confusion_matrix"]["patient_as_unknown"] == 1


def test_compute_metrics_empty():
    metrics = compute_metrics([], [])
    assert metrics["total"] == 0
    assert metrics["accuracy"] == 0.0
    assert metrics["unknown_rate"] == 0.0
