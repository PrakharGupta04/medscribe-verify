"""LIVE evaluation script: Clinical extraction P/R/F1 per category, per language, and overall."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import settings
from backend.app.services import llm_client
from backend.app.services.extraction_service import (
    EXTRACTION_MODEL,
    EXTRACTION_SYSTEM_PROMPT,
    extract_clinical_facts_groq,
)
from evaluation.common import (
    confirm_live_run,
    estimate_tokens,
    filter_and_limit_records,
    get_run_metadata,
    parse_languages_arg,
    print_subset_info,
    subset_suffix,
    warn_if_test_split,
)
from evaluation.loader import load_transcripts
from evaluation.metrics import micro_prf1, micro_prf1_lenient, prf1

CATEGORIES = ("symptoms", "medications", "allergies", "negative_findings", "diagnoses", "plan")


def _resolve_default_data(data_arg: str | None) -> Path:
    if data_arg:
        return Path(data_arg)
    primary = REPO_ROOT / "evaluation" / "data" / "transcripts.jsonl"
    if primary.exists():
        return primary
    return REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"


def _extract_pred_by_category(ext: Any) -> Dict[str, List[str]]:
    return {
        "symptoms": [s.name for s in ext.symptoms],
        "medications": [m.name for m in ext.medications],
        "allergies": [a.substance for a in ext.allergies],
        "negative_findings": list(ext.negative_findings),
        "diagnoses": list(ext.diagnoses),
        "plan": list(ext.plan),
    }


def _load_cache(cache_path: Path) -> Dict[str, Dict[str, Any]]:
    done: Dict[str, Dict[str, Any]] = {}
    if not cache_path.exists():
        return done
    for line in cache_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        item = json.loads(line)
        done[item["id"]] = item
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description="LIVE: Evaluate clinical extraction P/R/F1.")
    parser.add_argument("--data", default=None, help="Path to transcripts JSONL.")
    parser.add_argument(
        "--split",
        choices=["dev", "test", "all"],
        default="dev",
        help="Dataset split to evaluate (default: dev).",
    )
    parser.add_argument("--languages", default=None, help="Comma-separated languages to include (e.g. en,hi,hinglish).")
    parser.add_argument("--limit", type=int, default=None, help="Max records (round-robin balanced across languages).")
    parser.add_argument(
        "--cache",
        default=None,
        help="Resumable JSONL cache path (default: evaluation/results/extraction_cache_<subset>.jsonl).",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Summary JSON output path (default: evaluation/results/extraction_<split>.json).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Print call estimate and exit.")
    parser.add_argument("--yes", action="store_true", help="Confirm live Groq API execution.")
    parser.add_argument("--patient", action="store_true", help="Retry 429 rate limits up to 8 attempts with backoff.")
    args = parser.parse_args()

    warn_if_test_split(args.split)
    data_path = _resolve_default_data(args.data)
    languages = parse_languages_arg(args.languages)
    records = filter_and_limit_records(
        load_transcripts(data_path, split=args.split),
        languages=languages,
        limit=args.limit,
    )
    active_languages = languages or sorted({str(r.get("language")) for r in records if r.get("language")})
    suffix = subset_suffix(args.split, languages, args.limit)
    cache_path = Path(args.cache) if args.cache else REPO_ROOT / "evaluation" / "results" / f"extraction_cache_{suffix}.jsonl"
    cache = _load_cache(cache_path)

    llm_client.reset()
    print_subset_info(args.split, active_languages, args.limit, len(records))
    pending = [r for r in records if r["id"] not in cache]
    est_tokens = estimate_tokens(
        [EXTRACTION_SYSTEM_PROMPT + r["transcript"] for r in pending],
        len(pending),
    )
    if not confirm_live_run(len(pending), yes=args.yes, dry_run=args.dry_run, estimated_tokens=est_tokens):
        return 0

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    orig_max_attempts = settings.LLM_MAX_ATTEMPTS
    settings.LLM_MAX_ATTEMPTS = 8 if args.patient else 1  # Single attempt by default; 8 with --patient
    stopped_429 = False
    try:
        with cache_path.open("a", encoding="utf-8") as cf:
            for rec in pending:
                try:
                    ext = extract_clinical_facts_groq(rec["transcript"])
                except Exception as exc:
                    if "429" in str(exc):
                        print(f"[429] Rate limited on id={rec['id']}; stopping cleanly to preserve progress.")
                        stopped_429 = True
                        break
                    raise
                entry = {
                    "id": rec["id"],
                    "language": rec["language"],
                    "pred": _extract_pred_by_category(ext),
                }
                cache[rec["id"]] = entry
                cf.write(json.dumps(entry, ensure_ascii=False) + "\n")
                cf.flush()
    finally:
        settings.LLM_MAX_ATTEMPTS = orig_max_attempts

    completed_records = [r for r in records if r["id"] in cache]
    by_category: Dict[str, Any] = {}
    lenient_by_category: Dict[str, Any] = {}
    for cat in CATEGORIES:
        pairs = [(r["gold"][cat], cache[r["id"]]["pred"][cat]) for r in completed_records]
        by_category[cat] = micro_prf1(pairs)
        lenient_by_category[cat] = micro_prf1_lenient(pairs)

    by_language: Dict[str, Any] = {}
    lenient_by_language: Dict[str, Any] = {}
    for lang in sorted({r["language"] for r in completed_records}):
        lang_recs = [r for r in completed_records if r["language"] == lang]
        pairs = [
            (r["gold"][cat], cache[r["id"]]["pred"][cat])
            for r in lang_recs
            for cat in CATEGORIES
        ]
        by_language[lang] = micro_prf1(pairs)
        lenient_by_language[lang] = micro_prf1_lenient(pairs)

    all_pairs = [
        (r["gold"][cat], cache[r["id"]]["pred"][cat])
        for r in completed_records
        for cat in CATEGORIES
    ]
    overall = micro_prf1(all_pairs)
    lenient_overall = micro_prf1_lenient(all_pairs)

    items: List[Dict[str, Any]] = []
    for r in completed_records:
        pred_map = cache[r["id"]]["pred"]
        for cat in CATEGORIES:
            m = prf1(r["gold"][cat], pred_map[cat])
            items.append({
                "id": r["id"],
                "language": r["language"],
                "category": cat,
                "gold": list(r["gold"][cat]),
                "predicted": list(pred_map[cat]),
                "strict_tp": m["tp"],
                "strict_fp": m["fp"],
                "strict_fn": m["fn"],
            })

    token_usage = llm_client.snapshot()
    summary = {
        "split": args.split,
        "languages": active_languages,
        "limit": args.limit,
        "dataset": str(data_path),
        "completed_samples": len(completed_records),
        "total_samples": len(records),
        "stopped_on_429": stopped_429,
        "by_category": by_category,
        "by_language": by_language,
        "overall": overall,
        "lenient_by_category": lenient_by_category,
        "lenient_by_language": lenient_by_language,
        "lenient_overall": lenient_overall,
        "items": items,
        "token_usage": token_usage,
        "metadata": get_run_metadata(model_id=EXTRACTION_MODEL),
    }

    out_path = Path(args.output) if args.output else REPO_ROOT / "evaluation" / "results" / f"extraction_{args.split}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Token usage: {token_usage}")
    print(f"Wrote extraction evaluation results to {out_path}")
    return 1 if stopped_429 else 0


if __name__ == "__main__":
    raise SystemExit(main())
