"""Unit tests for Phase 5 experiment tooling (T0-T8)."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_lenient_match_qualifier_rule():
    from evaluation.metrics import lenient_match

    # Allowed extra modifiers / dosing details
    assert lenient_match("pharyngitis", "acute pharyngitis") is True
    assert lenient_match("paracetamol", "paracetamol 500 mg twice daily") is True
    assert lenient_match("cough", "dry cough") is True
    assert lenient_match("bronchitis", "chronic bronchitis") is True

    # Blocked anatomical and severity qualifiers
    assert lenient_match("rash", "skin rash") is False
    assert lenient_match("pain", "chest pain") is False
    assert lenient_match("headache", "severe headache") is False
    assert lenient_match("fever", "high fever") is False

    # Unrelated
    assert lenient_match("fever", "headache") is False

    # Symmetry check
    assert lenient_match("chest pain", "pain") is False
    assert lenient_match("acute pharyngitis", "pharyngitis") is True
