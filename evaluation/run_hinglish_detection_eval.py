"""Offline evaluation comparing frozen baseline vs current Hinglish detector."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.services.normalization_service import is_hindi_or_hinglish as current_detect
from evaluation.common import get_run_metadata
from evaluation.legacy.baseline_normalization_detect import is_hindi_or_hinglish as frozen_detect
from evaluation.metrics import false_positive_rate, wilson_interval


def _load_sentences(path: Path) -> List[str]:
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if not s or s.startswith("#"):
            continue
        lines.append(s)
    return lines


def _score_detector(
    fn: Callable[[str], bool],
    english_sentences: List[str],
    hinglish_sentences: List[str],
) -> Dict[str, Any]:
    en_fp = sum(1 for s in english_sentences if fn(s))
    hi_tp = sum(1 for s in hinglish_sentences if fn(s))
    return {
        "english_count": len(english_sentences),
        "english_false_positives": en_fp,
        "english_false_positive_rate": false_positive_rate(en_fp, len(english_sentences)),
        "english_false_positive_ci": list(wilson_interval(en_fp, len(english_sentences))),
        "hinglish_count": len(hinglish_sentences),
        "hinglish_true_positives": hi_tp,
        "hinglish_recall": round(hi_tp / len(hinglish_sentences), 6) if hinglish_sentences else 0.0,
        "hinglish_recall_ci": list(wilson_interval(hi_tp, len(hinglish_sentences))),
    }


def run_hinglish_detection(
    en_path: Path,
    hi_path: Path,
    output_path: Path,
) -> Dict[str, Any]:
    if not en_path.exists():
        print(f"Missing English sentence file: {en_path}. Supply evaluation/data/english_sentences.txt first.")
        raise SystemExit(1)
    if not hi_path.exists():
        print(f"Missing Hinglish sentence file: {hi_path}. Supply evaluation/data/hinglish_sentences.txt first.")
        raise SystemExit(1)

    en_sentences = _load_sentences(en_path)
    hi_sentences = _load_sentences(hi_path)

    items = [
        {
            "sentence": s,
            "label": "english",
            "frozen_pred": bool(frozen_detect(s)),
            "current_pred": bool(current_detect(s)),
        }
        for s in en_sentences
    ] + [
        {
            "sentence": s,
            "label": "hinglish",
            "frozen_pred": bool(frozen_detect(s)),
            "current_pred": bool(current_detect(s)),
        }
        for s in hi_sentences
    ]

    payload = {
        "english_file": str(en_path),
        "hinglish_file": str(hi_path),
        "frozen": _score_detector(frozen_detect, en_sentences, hi_sentences),
        "current": _score_detector(current_detect, en_sentences, hi_sentences),
        "items": items,
        "metadata": get_run_metadata(),
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate frozen vs current Hinglish detection.")
    parser.add_argument(
        "--english",
        default=str(REPO_ROOT / "evaluation" / "data" / "english_sentences.txt"),
        help="Path to English sentences file.",
    )
    parser.add_argument(
        "--hinglish",
        default=str(REPO_ROOT / "evaluation" / "data" / "hinglish_sentences.txt"),
        help="Path to Hinglish sentences file.",
    )
    parser.add_argument(
        "--output",
        default=str(REPO_ROOT / "evaluation" / "results" / "hinglish_detection.json"),
        help="Output JSON path.",
    )
    args = parser.parse_args()

    out = Path(args.output)
    run_hinglish_detection(Path(args.english), Path(args.hinglish), out)
    print(f"Wrote Hinglish detection evaluation results to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
