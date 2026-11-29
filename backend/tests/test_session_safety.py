import pytest
from unittest.mock import MagicMock
from backend.app.db.session import get_db
from backend.app.db.models import Patient


def test_get_db_rollback_on_exception(monkeypatch):
    """Regression test: driving get_db() with an exception must call db.rollback()."""
    mock_session = MagicMock()
    mock_sessionmaker = MagicMock(return_value=mock_session)

    from backend.app.db import session as session_module
    monkeypatch.setattr(session_module, "SessionLocal", mock_sessionmaker)

    gen = get_db()
    db = next(gen)
    assert db is mock_session

    with pytest.raises(RuntimeError, match="DB error"):
        gen.throw(RuntimeError("DB error"))

    mock_session.rollback.assert_called_once()
    mock_session.close.assert_called_once()


def test_patient_model_gender_default():
    """Regression test: Patient model gender default must be 'Not documented'."""
    p = Patient()
    # Check column default value
    assert Patient.gender.default.arg == "Not documented"
