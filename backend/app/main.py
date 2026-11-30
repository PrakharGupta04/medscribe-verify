import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.routes.health import router as health_router
from backend.app.api.routes.intake import router as intake_router
from backend.app.api.routes.queue import router as queue_router
from backend.app.api.routes.doctor import router as doctor_router
from backend.app.api.routes.demo import router as demo_router
from backend.app.api.routes.consultations import router as consultations_router
from backend.app.api.routes.patients import router as patients_router
from backend.app.core.config import settings
from backend.app.db.base import Base
from backend.app.db.session import engine

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


def add_column_if_missing(conn, table: str, column: str, ddl: str) -> bool:
    from sqlalchemy import text
    result = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    col_names = [row[1] for row in result]
    if col_names and column not in col_names:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
        return True
    return False


def ensure_schema_migrations(target_engine=None):
    """Ensures additive columns exist on existing SQLite databases without requiring full migrations."""
    eng = target_engine or engine
    try:
        with eng.begin() as conn:
            add_column_if_missing(conn, "consultations", "extracted_clinical_data", "TEXT")
            add_column_if_missing(conn, "consultations", "soap_draft", "TEXT")
            add_column_if_missing(conn, "consultations", "verification_results", "TEXT")
            add_column_if_missing(conn, "consultations", "comparison_results", "TEXT")
            add_column_if_missing(conn, "consultations", "final_record", "TEXT")
            add_column_if_missing(conn, "consultations", "finalized_at", "TIMESTAMP")
            add_column_if_missing(conn, "consultations", "transcript_segments", "TEXT")
    except Exception:
        logger.exception("Failed to run additive schema migrations")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations()
    yield



app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    description=(
        "Medscribe-Verify: A source-aware, conflict-aware clinical documentation workflow API. "
        "Module 1: Patient Intake & Pre-Consultation."
    ),
    lifespan=lifespan,
)

# CORS middleware for React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register routes under /api
app.include_router(health_router, prefix=settings.API_V1_STR)
app.include_router(intake_router, prefix=settings.API_V1_STR)
app.include_router(queue_router, prefix=settings.API_V1_STR)
app.include_router(doctor_router, prefix=settings.API_V1_STR)
app.include_router(demo_router, prefix=settings.API_V1_STR)
app.include_router(consultations_router, prefix=settings.API_V1_STR)
app.include_router(patients_router, prefix=settings.API_V1_STR)


@app.get("/")
def root():
    return {
        "message": "Welcome to Medscribe-Verify API",
        "health": "/api/health",
        "docs": "/docs",
    }
