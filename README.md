# Medscribe-Verify

**Source-aware, conflict-aware clinical documentation and verification platform for outpatient consultations.**

Medscribe-Verify bridges multilingual patient intake (English, Hindi, Hinglish), optional speaker-diarized consultation transcription, structured clinical extraction, conservative SOAP drafting, deterministic claim-level transcript verification, cross-visit discrepancy comparison, and longitudinal patient records.

---

## Core Clinical Invariants

- **Conservative Sentinel Values**: Unmentioned clinical sections are strictly preserved as `"Not documented."` (Objective, Plan) or `"Not explicitly documented."` (Assessment).
- **Explicit Provenance Chain**: Records track `patient-reported`, `ai-extracted`, `ai-generated-draft-unverified`, `doctor-edited-draft`, `ai-verified`, and `doctor-approved-final-record`. AI outputs are never automatically labelled doctor-approved.
- **No Auto-Resolution**: Longitudinal problems track `mentioned_in_latest_visit` vs. `not_mentioned_in_latest_visit` and never mark problems as `"resolved"`. Discrepancies are surfaced to the clinician rather than auto-resolved.
- **Non-Overwritable Raw Transcripts**: `PUT /api/consultations/{consultation_id}/transcript` requires `allow_clear=true` before clearing an existing transcript.
- **Explicit Non-Repeatable Finalization**: Finalizing a consultation locks it (`HTTP 400` on repeat attempts).
- **Strict Patient Isolation**: Database queries filter explicitly by `patient_id` or `consultation_id`.
- **Visible AI Failures**: Translation fallbacks and diarization warnings remain visible in UI responses.

---

## Repository Structure

```text
Medscribe/
├── backend/
│   ├── app/
│   │   ├── api/routes/          # health, intake, queue, doctor, demo, consultations, patients
│   │   ├── core/                # Pydantic Settings (LLM/Whisper, Groq URL, Diarization)
│   │   ├── db/                  # SQLAlchemy models, session management, SQLite schema guards
│   │   ├── schemas/             # Pydantic v2 request/response schemas
│   │   └── services/            # llm_client, intake, normalization, extraction, soap,
│   │                            # verification, comparison, consultation, diarization,
│   │                            # speech_segments, queue, record_service, summary
│   ├── requirements.txt         # Core Python dependencies
│   └── tests/                   # Automated pytest suite (197 fast + 15 live_llm = 212 total)
├── Frontend/
│   ├── src/
│   │   ├── components/doctor/   # PatientQueue, PatientOverview, SpeakerReview, DoctorLogin
│   │   ├── components/patient/  # Multilingual intake flow (EN / HI / Hinglish)
│   │   ├── services/api.ts      # Typed REST client
│   │   └── types/intake.ts      # TypeScript interfaces
│   ├── package.json
│   └── vite.config.ts           # Vite dev server on port 8443
├── evaluation/                  # Reproducible offline & live evaluation harness + frozen baselines
├── scripts/                     # Utility and role-labeling evaluation scripts
├── docs/archive/                # Historical audits and earlier roadmaps
├── requirements-diarization.txt # Optional pyannote.audio + torch dependencies
└── README.md
```

---

## Getting Started

### Prerequisites

- Python 3.10+ (`.medscribe` virtual environment)
- Node.js 18+ and `npm`
- A Groq API key (`GROQ_API_KEY`) for LLM extraction, SOAP drafting, translation, and Whisper transcription

### Backend (Port `8000`)

1. Activate your virtual environment and install core dependencies:
   ```powershell
   .\.medscribe\Scripts\Activate.ps1
   pip install -r backend\requirements.txt
   ```
2. Copy `.env.example` to `.env` in the repository root and set `GROQ_API_KEY`.
3. Start FastAPI with Uvicorn:
   ```powershell
   uvicorn backend.app.main:app --reload --port 8000
   ```
   API docs: `http://localhost:8000/docs` and `http://localhost:8000/redoc`.

### Frontend (Port `8443`)

```powershell
cd Frontend
npm install
npm run dev
```
Accessible at `http://localhost:8443`.

---

## API Endpoints

All endpoints are mounted under `/api` (except `/`):

| Group | Method & Path | Purpose |
|---|---|---|
| Health | `GET /` | API welcome and links |
| Health | `GET /api/health` | Service and database health check |
| Demo | `POST /api/demo/seed` | Seed synthetic demo patients and visits |
| Intake | `POST /api/intake/sessions` | Create a new intake session |
| Intake | `GET /api/intake/sessions/{session_token}` | Retrieve intake session & draft |
| Intake | `PUT /api/intake/sessions/{session_token}` | Save intake draft |
| Intake | `POST /api/intake/sessions/{session_token}/submit` | Submit intake & enqueue patient |
| Intake | `POST /api/intake/transcribe` | Transcribe patient voice recording (Whisper) |
| Queue | `GET /api/queue` | List waiting patient queue entries |
| Queue | `DELETE /api/queue/{queue_entry_id}` | Remove entry from queue |
| Queue | `POST /api/queue/{queue_entry_id}/remove` | Remove entry from queue (POST alias) |
| Doctor | `GET /api/doctor/intake/{identifier}` | Pre-consultation summary by session/patient/MRN |
| Consultations | `POST /api/consultations` | Start a new consultation |
| Consultations | `GET /api/consultations/{consultation_id}` | Fetch consultation record |
| Consultations | `GET /api/consultations/patient/{patient_id}` | List consultations for a patient |
| Consultations | `PUT /api/consultations/{consultation_id}/transcript` | Save reviewed transcript & optional speaker segments |
| Consultations | `POST /api/consultations/{consultation_id}/diarize` | Return non-mutating speaker diarization proposal |
| Consultations | `POST /api/consultations/{consultation_id}/extract` | Extract structured clinical facts |
| Consultations | `POST /api/consultations/{consultation_id}/soap-draft` | Generate guarded SOAP draft |
| Consultations | `PUT /api/consultations/{consultation_id}/soap-draft` | Save clinician edits to SOAP draft |
| Consultations | `POST /api/consultations/{consultation_id}/verify` | Verify SOAP claims against transcript |
| Consultations | `POST /api/consultations/{consultation_id}/compare` | Compare intake vs. consultation facts |
| Consultations | `PUT /api/consultations/{consultation_id}/discrepancies/{item_id}/resolve` | Record clinician resolution for a discrepancy |
| Consultations | `POST /api/consultations/{consultation_id}/finalize` | Lock consultation & save final doctor-approved record |
| Consultations | `POST /api/consultations/{consultation_id}/complete` | Mark consultation completed |
| Consultations | `POST /api/consultations/{consultation_id}/run-pipeline` | Run extraction, SOAP, verify, and compare pipeline |
| Patients | `GET /api/patients/{patient_id}/record` | Return longitudinal record JSON & computed `problem_list` |
| Patients | `GET /api/patients/{patient_id}/record/pdf` | Export longitudinal patient record PDF |

---

## Optional Speaker Diarization Setup

`POST /api/consultations/{consultation_id}/diarize` returns a candidate `DiarizationProposal` (`doctor`, `patient`, or `unknown` turns) and never saves or overwrites the consultation transcript without clinician confirmation in the Speaker Review UI.

- **`text_llm` (Default)**: Uses Groq Whisper segment transcription + two-pass Groq dialogue role assignment. Requires only `GROQ_API_KEY`.
- **`pyannote` (Optional acoustic clustering)**: Runs CPU-only `pyannote/speaker-diarization-community-1` alongside Whisper alignment and role voting, falling back to `text_llm` if unavailable.
  1. Install optional heavy dependencies (kept out of `requirements.txt`):
     ```powershell
     pip install -r requirements-diarization.txt
     ```
  2. Ensure `ffmpeg` is available on `PATH`.
  3. Configure `.env`:
     ```env
     DIARIZATION_BACKEND=pyannote
     HF_TOKEN=your_huggingface_token_here
     DIARIZATION_MODEL=pyannote/speaker-diarization-community-1
     DIARIZATION_MAX_AUDIO_MB=24
     DIARIZATION_NUM_SPEAKERS=2
     ```
- **`off`**: Disables the diarization endpoint (`HTTP 400`).

---

## Testing

All test commands run from the repository root using `.medscribe`:

```powershell
# Fast offline suite (excludes live Groq API calls): 197 passed (15 deselected)
.\.medscribe\Scripts\python.exe -m pytest backend/tests -m "not live_llm" -q

# Full suite including live Groq API tests: 212 passed
.\.medscribe\Scripts\python.exe -m pytest backend/tests -q
```

Frontend checks:
```powershell
cd Frontend
npx tsc --noEmit
npm run build
```

---

## Evaluation Harness (`evaluation/`)

The top-level `evaluation/` directory provides offline benchmarks, frozen baselines from tag `baseline-100-tests` (`evaluation/legacy/`), live Groq experiment scripts, and LaTeX table generation. See `evaluation/README.md` and `evaluation/schema.md` for dataset schemas.

### Offline Scripts (No Network)

```powershell
# Compare baseline vs. current deterministic claim verifier on clean & perturbed SOAP notes
.\.medscribe\Scripts\python.exe evaluation/run_verifier_eval.py --variant baseline
.\.medscribe\Scripts\python.exe evaluation/run_verifier_eval.py --variant current

# Compare frozen vs. current Hinglish detector on English and Hinglish sentence lists
.\.medscribe\Scripts\python.exe evaluation/run_hinglish_detection_eval.py

# Render LaTeX tables from evaluation/results/*.json into evaluation/results/tables/*.tex
.\.medscribe\Scripts\python.exe evaluation/make_tables.py
```

### Diarization Evaluation

```powershell
# Evaluate DER (10ms frame-level, no collar) and role accuracy against matching .rttm files
.\.medscribe\Scripts\python.exe evaluation/run_diarization_eval.py --audio-dir evaluation/data/audio --backend text_llm
```

### Live Groq Scripts (`--dry-run` / `--yes`, Resumable, Stop Cleanly on HTTP 429)

Every live script prints the estimated Groq API call count and requires `--yes` to execute live calls (`--dry-run` prints only the estimate):

```powershell
# Extraction micro P/R/F1 across symptoms, medications, allergies, negative findings, diagnoses, plan
.\.medscribe\Scripts\python.exe evaluation/run_extraction_eval.py --dry-run

# Ablation: raw SOAP generation without Python sentinel enforcement vs. generate_soap_draft_groq
.\.medscribe\Scripts\python.exe evaluation/run_ablation.py --dry-run

# Resumable LLM-as-judge baseline over clean & perturbed SOAP claims
.\.medscribe\Scripts\python.exe evaluation/run_llm_judge_eval.py --dry-run --max-claims 50

# Role-labeling evaluation over legacy vs. unit-merged + two-pass prompts
.\.medscribe\Scripts\python.exe scripts/eval_role_labeling.py
```

---

## Known Limitations

- **No Authentication or Authorization**: Doctor sign-in is simulated for demo purposes; REST endpoints and PDF exports do not enforce JWT/session authentication or RBAC.
- **No Audit Log or Encryption at Rest**: Patient records and sessions are stored without a clinical audit trail or field-level encryption.
- **External Data Transmission to Groq**: Transcripts, audio recordings, and patient-reported text (for non-English normalization) are transmitted to the Groq Cloud API for inference.
- **Keyword-Based Deterministic Verification**: `verification_service.py` checks claim grounding via sentence overlap, word boundaries, and negation cues rather than full medical NLI or ontology reasoning.
- **SQLite Single-Writer Persistence**: Configured by default with local SQLite (`sqlite:///./medscribe.db`), suitable for single-user development and academic demonstration rather than concurrent production deployment.
- **Two-Speaker Consultation Assumption**: Diarization defaults to two speakers (`DIARIZATION_NUM_SPEAKERS=2`: doctor and patient) and maps multi-party consultations onto `doctor`, `patient`, or `unknown` turns.
