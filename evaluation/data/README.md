# Evaluation Datasets

This directory contains synthetic evaluation datasets covering English (`en`), Devanagari Hindi (`hi`), and Romanized Hindi (`hinglish`), plus validation rules documented in `../schema.md`.

## Files

- `transcripts.jsonl`: 60 synthetic outpatient consultations (`20 en`, `20 hi`, `20 hinglish`), 12–24 turns each, with gold structured clinical extractions, spoken evidence mappings (for Hindi/Hinglish), and English clinical `gold_soap` notes.
- `sample_transcripts.jsonl`: 3 tiny synthetic smoke-test fixtures (`en`, `hi`, `hinglish`) marked `"synthetic": true` used by unit tests.
- `english_sentences.txt`: 40 synthetic plain-English sentences containing Hinglish homographs (`me`, `sir`, `pet`, `kam`, `din`, `le`, `se`, `pe`, `ko`, `sar`) to measure detector false-positive rates.
- `hinglish_sentences.txt`: 40 synthetic Hinglish sentences (mix of short, long, and single-marker cases) to measure detector recall.

## Train / Dev / Test Split Discipline

- Records whose `id` ends in `0–7` carry `"split": "dev"` (48 consultations / 80%).
- Records whose `id` ends in `8–9` carry `"split": "test"` (12 consultations / 20%).
- **Strict Rule**: Thresholds, prompts, keyword lists, and verification heuristics must be tuned on the **`dev` split only**. The `test` split is held out strictly for final evaluation after freezing code and prompts.

## Validation

Run the strict schema and clinical-grounding validator before running experiments:

```powershell
.\.medscribe\Scripts\python.exe evaluation/validate_data.py --data evaluation/data/transcripts.jsonl
```
