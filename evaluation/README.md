# Medscribe Evaluation Harness

Offline and live evaluation scripts for measuring Medscribe's clinical extraction, SOAP sentinel enforcement, claim verification, Hinglish detection, and speaker diarization.

## Directory Layout

- `data/` — Evaluation datasets (user-supplied JSONL/TXT/audio files + 3 tiny synthetic smoke-test fixtures).
- `legacy/` — Frozen verbatim baselines copied from git tag `baseline-100-tests` (do not edit; never imported by `backend/app`).
- `results/` — Generated JSON metrics and LaTeX tables (`results/tables/*.tex`).
- `loader.py` — Schema-validating JSONL loader.
- `metrics.py` — Term normalization, micro P/R/F1, rates, RTTM parser, and pure-Python 10ms frame-level DER.
- `inject_errors.py` — Deterministic seeded SOAP error injection across 6 perturbation classes.

## Scripts

### Offline (no network / no API calls)
- `python evaluation/run_verifier_eval.py --variant baseline|current`
- `python evaluation/run_hinglish_detection_eval.py`
- `python evaluation/make_tables.py`

### Live Groq API (require `--yes`, support `--dry-run`, stop cleanly on HTTP 429 and resume)
- `python evaluation/run_extraction_eval.py [--dry-run] [--yes]`
- `python evaluation/run_ablation.py [--dry-run] [--yes]`
- `python evaluation/run_llm_judge_eval.py [--max-claims N] [--dry-run] [--yes]`

### Diarization (local audio + RTTM folder)
- `python evaluation/run_diarization_eval.py --audio-dir <dir> --backend text_llm|pyannote`

## Scoring conventions

Diarization Error Rate (`evaluation/metrics.py::compute_der`) follows frame-level NIST-style scoring without forgiveness collars:
- **Frame size & collar**: Discretizes timelines into `10 ms` (`0.01 s`) frames with **no collar** (`0.0 s`).
- **Non-speech frames**: Silence frames (`0` reference speakers) contribute `0` to the denominator (`total_ref_seconds`), and any hypothesized speaker active on those frames counts toward `false_alarm`.
- **Overlapping reference speech**: Each active speaker per frame counts separately toward reference speaker time (`nr = len(ref_frames[t])`). If `nr > nh`, `(nr - nh)` frames are counted as `miss` (so single-speaker diarization outputs incur miss error on overlap intervals); if `nh > nr`, `(nh - nr)` count as `false_alarm`.
- **Speaker mapping**: Optimal one-to-one mapping from hypothesis speakers to reference speakers is found by brute-force permutation search over all injective mappings (for up to `3` speakers), maximizing matched speaker frames; remaining matched overlap `min(nr, nh) - matched` counts as `confusion`.

