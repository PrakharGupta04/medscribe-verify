# Evaluation Datasets

The user supplies real/full evaluation datasets in this directory:
- `evaluation/data/transcripts.jsonl` (see `../schema.md`)
- `evaluation/data/english_sentences.txt` (English sentences for false-positive rate checks; user will supply the full list)
- `evaluation/data/hinglish_sentences.txt` (Hinglish sentences for recall checks; user will supply the full list)
- Optional folder of matching audio files and `.rttm` files for `run_diarization_eval.py`.

## Included Synthetic Fixtures (Tests Only)
- `sample_transcripts.jsonl`: 3 tiny synthetic examples (`en`, `hi`, `hinglish`) marked `"synthetic": true`.
- `english_sentences.txt` & `hinglish_sentences.txt`: 5 synthetic sentences each marked with a `# synthetic` header for offline tests only.
