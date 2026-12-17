# Evaluation Data Schemas

## `transcripts.jsonl`

One JSON object per line with the following required fields:

```json
{
  "id": "unique-sample-id",
  "language": "en|hi|hinglish",
  "transcript": "Doctor: ...\nPatient: ...",
  "gold": {
    "symptoms": ["Fever"],
    "medications": ["Paracetamol"],
    "allergies": ["Penicillin"],
    "negative_findings": ["No nausea"],
    "diagnoses": [],
    "plan": []
  },
  "gold_soap": {
    "subjective": "...",
    "objective": "Not documented.",
    "assessment": "Not explicitly documented.",
    "plan": "Not documented."
  }
}
```

### Validation Rules (`evaluation/loader.py`)
- `id`: non-empty string, must be unique across the file (duplicate `id` raises `ValueError`).
- `language`: must be one of `"en"`, `"hi"`, `"hinglish"`.
- `transcript`: non-empty string.
- `gold`: dict containing all 6 list fields: `symptoms`, `medications`, `allergies`, `negative_findings`, `diagnoses`, `plan`.
- `gold_soap`: dict containing all 4 string fields: `subjective`, `objective`, `assessment`, `plan`.

## `english_sentences.txt` & `hinglish_sentences.txt`
- Plain UTF-8 text files, one sentence per line. Blank lines and `#` comment lines are ignored.

## Diarization Audio + RTTM Folder
- Matching basenames: `<stem>.wav` (or `.webm`, `.mp3`, `.m4a`, `.ogg`) paired with `<stem>.rttm`.
- Standard NIST RTTM `SPEAKER` records: `SPEAKER <file-id> <channel> <start> <duration> <ortho> <stype> <speaker_id> <conf> [<slat>]`.
- Optional `<stem>.roles.json` or speaker labels `doctor`/`patient` in RTTM for role accuracy scoring.
