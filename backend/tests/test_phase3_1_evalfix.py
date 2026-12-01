"""Tests for Phase 3.1 (F1, F2, F3)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_diarization_eval_dry_run_with_audio_pairs(tmp_path):
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    # Two tiny synthetic dummy wav + rttm pairs (no real audio/network calls made under --dry-run)
    for stem in ("sample1", "sample2"):
        (audio_dir / f"{stem}.wav").write_bytes(b"RIFF" + b"\x00" * 40)
        (audio_dir / f"{stem}.rttm").write_text(
            f"SPEAKER {stem} 1 0.00 1.00 <NA> <NA> doctor <NA> <NA>\n",
            encoding="utf-8",
        )

    p_text = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "evaluation" / "run_diarization_eval.py"),
            "--audio-dir",
            str(audio_dir),
            "--backend",
            "text_llm",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_text.returncode == 0, p_text.stderr
    assert "Audio files: 2" in p_text.stdout
    assert "Estimated" in p_text.stdout
    assert "Estimated Groq LLM API calls: 4" in p_text.stdout

    p_pyannote_no_vote = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "evaluation" / "run_diarization_eval.py"),
            "--audio-dir",
            str(audio_dir),
            "--backend",
            "pyannote",
            "--no-text-vote",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert p_pyannote_no_vote.returncode == 0, p_pyannote_no_vote.stderr
    assert "Audio files: 2" in p_pyannote_no_vote.stdout
    assert "Estimated Groq LLM API calls: 0" in p_pyannote_no_vote.stdout


def test_diarization_eval_refuses_live_without_yes(tmp_path):
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    (audio_dir / "s1.wav").write_bytes(b"RIFF" + b"\x00" * 40)
    (audio_dir / "s1.rttm").write_text(
        "SPEAKER s1 1 0.00 1.00 <NA> <NA> doctor <NA> <NA>\n",
        encoding="utf-8",
    )

    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "evaluation" / "run_diarization_eval.py"),
            "--audio-dir",
            str(audio_dir),
            "--backend",
            "text_llm",
            "--output",
            str(tmp_path / "diar_out.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert "Estimated" in proc.stdout
    assert "--yes" in proc.stdout


def test_diarization_eval_missing_folder_exits_cleanly(tmp_path):
    missing = tmp_path / "does_not_exist"
    proc = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "evaluation" / "run_diarization_eval.py"),
            "--audio-dir",
            str(missing),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "does not exist" in proc.stdout
