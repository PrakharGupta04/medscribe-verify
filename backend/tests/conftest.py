from datetime import datetime, timezone
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.base import Base
from backend.app.db.session import get_db
from backend.app.main import app

# Shared isolated in-memory test engine with StaticPool
TEST_DATABASE_URL = "sqlite:///:memory:"
test_engine = create_engine(
    TEST_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)


@pytest.fixture(scope="session", autouse=True)
def setup_test_database():
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def db_session():
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()


@pytest.fixture(autouse=True)
def clean_tables(setup_test_database):
    # Ensure fresh data between tests
    yield
    with test_engine.connect() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())
        conn.commit()


@pytest.fixture
def client():
    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def fake_llm(monkeypatch):
    from backend.app.schemas.consultation import (
        ClinicalExtraction,
        ExtractedSymptom,
        ExtractedMedication,
        ExtractedAllergy,
        SoapDraft,
    )
    from backend.app.services import extraction_service, soap_service

    def fake_extract(transcript):
        now = datetime.now(timezone.utc)
        return ClinicalExtraction(
            symptoms=[ExtractedSymptom(name="Fever", duration="3 days")],
            medical_history=["Hypertension"],
            medications=[ExtractedMedication(name="Paracetamol", dose="500mg", frequency="twice daily", status="active")],
            allergies=[ExtractedAllergy(substance="Penicillin", reaction="rash")],
            observations=["BP 120/80"],
            diagnoses=["Viral infection"],
            plan=["Rest and hydration"],
            negative_findings=["No vomiting"],
            provenance="ai-extracted",
            extracted_at=now,
        )

    def fake_soap(transcript, clinical_data):
        now = datetime.now(timezone.utc)
        return SoapDraft(
            subjective="Patient reports fever for 3 days.",
            objective="BP 120/80.",
            assessment="Viral infection.",
            plan="Rest and hydration.",
            provenance="ai-generated-draft-unverified",
            generated_at=now,
            updated_at=now,
        )

    monkeypatch.setattr(extraction_service, "extract_clinical_facts_groq", fake_extract)
    monkeypatch.setattr(soap_service, "generate_soap_draft_groq", fake_soap)
    return {"extract": fake_extract, "soap": fake_soap}
