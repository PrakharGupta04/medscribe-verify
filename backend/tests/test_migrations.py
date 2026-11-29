import pytest
from sqlalchemy import create_engine, text
from backend.app.main import add_column_if_missing, ensure_schema_migrations


def test_add_column_if_missing_adds_new_column_and_is_idempotent():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE test_table (id INTEGER PRIMARY KEY)"))

        # First addition: should add column and return True
        added = add_column_if_missing(conn, "test_table", "notes", "TEXT")
        assert added is True

        # Verify column exists
        info = conn.execute(text("PRAGMA table_info(test_table)")).fetchall()
        col_names = [row[1] for row in info]
        assert "notes" in col_names

        # Second addition: column already present, should be idempotent and return False
        added_again = add_column_if_missing(conn, "test_table", "notes", "TEXT")
        assert added_again is False


def test_add_column_if_missing_non_existent_table():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        added = add_column_if_missing(conn, "non_existent", "notes", "TEXT")
        assert added is False


def test_ensure_schema_migrations_adds_columns_to_consultations():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE consultations (id INTEGER PRIMARY KEY)"))

    ensure_schema_migrations(target_engine=engine)

    with engine.connect() as conn:
        info = conn.execute(text("PRAGMA table_info(consultations)")).fetchall()
        col_names = [row[1] for row in info]
        expected_cols = [
            "extracted_clinical_data",
            "soap_draft",
            "verification_results",
            "comparison_results",
            "final_record",
            "finalized_at",
        ]
        for col in expected_cols:
            assert col in col_names

