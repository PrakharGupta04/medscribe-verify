"""Tests for the Phase 4 D4 sentence lists used in Hinglish detection evaluation."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
EN_PATH = REPO_ROOT / "evaluation" / "data" / "english_sentences.txt"
HI_PATH = REPO_ROOT / "evaluation" / "data" / "hinglish_sentences.txt"


def _load_lines(path: Path) -> list[str]:
    assert path.exists(), f"Missing sentence file: {path}"
    raw_lines = path.read_text(encoding="utf-8").splitlines()
    non_empty = [line.strip() for line in raw_lines if line.strip()]
    assert len(raw_lines) == len(non_empty), f"{path.name} must not contain blank lines"
    return non_empty


def test_sentence_lists_have_40_unique_nonempty_lines():
    en_lines = _load_lines(EN_PATH)
    hi_lines = _load_lines(HI_PATH)

    assert len(en_lines) == 40
    assert len(hi_lines) == 40
    assert len(set(en_lines)) == 40
    assert len(set(hi_lines)) == 40


def test_english_list_covers_homographs():
    en_tokens = set()
    for line in _load_lines(EN_PATH):
        en_tokens.update(re.findall(r"[a-zA-Z]+", line.lower()))

    required_homographs = {"me", "sir", "pet", "kam", "din", "le", "se", "pe", "ko", "sar"}
    assert required_homographs.issubset(en_tokens)
