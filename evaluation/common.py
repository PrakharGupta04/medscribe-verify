"""Shared CLI, metadata, confirmation, and HTTP 429 stop helpers for evaluation scripts."""

import datetime
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
VALID_SPLITS = ("dev", "test", "all")


def warn_if_test_split(split: str) -> None:
    if split not in VALID_SPLITS:
        raise ValueError(f"Invalid split '{split}'; expected one of {VALID_SPLITS}")
    if split in {"test", "all"}:
        print("Test split: do not tune prompts or code after seeing these results.")


def filter_records_by_split(records: List[Dict[str, Any]], split: str = "dev") -> List[Dict[str, Any]]:
    if split not in VALID_SPLITS:
        raise ValueError(f"Invalid split '{split}'; expected one of {VALID_SPLITS}")
    for rec in records:
        rec_split = rec.get("split")
        if rec_split is not None and rec_split not in {"dev", "test"}:
            raise ValueError(
                f"Invalid record split '{rec_split}' for id '{rec.get('id', '?')}'; expected 'dev' or 'test'"
            )
    if split == "all":
        return list(records)
    return [r for r in records if (r.get("split") or "dev") == split]


def parse_languages_arg(languages_arg: Optional[str]) -> Optional[List[str]]:
    if not languages_arg:
        return None
    seen: List[str] = []
    for raw in str(languages_arg).split(","):
        item = raw.strip()
        if item and item not in seen:
            seen.append(item)
    return seen or None


def filter_and_limit_records(
    records: List[Dict[str, Any]],
    *,
    languages: Optional[List[str]] = None,
    limit: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Filter by language, sort each language bucket by id, and pick round-robin up to limit."""
    if limit is not None and limit < 0:
        raise ValueError(f"limit must be >= 0, got {limit}")

    allowed = set(languages) if languages else None
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for rec in records:
        lang = str(rec.get("language") or "unknown")
        if allowed is not None and lang not in allowed:
            continue
        buckets.setdefault(lang, []).append(rec)

    ordered_langs = sorted(buckets.keys())
    for lang in ordered_langs:
        buckets[lang].sort(key=lambda r: str(r.get("id", "")))

    selected: List[Dict[str, Any]] = []
    idx = 0
    while True:
        added = False
        for lang in ordered_langs:
            bucket = buckets[lang]
            if idx < len(bucket):
                selected.append(bucket[idx])
                added = True
                if limit is not None and len(selected) >= limit:
                    return selected
        if not added:
            break
        idx += 1
    return selected[:limit] if limit is not None else selected


def subset_suffix(
    split: str,
    languages: Optional[List[str]] = None,
    limit: Optional[int] = None,
) -> str:
    parts = [split]
    if languages:
        parts.append("-".join(sorted(set(languages))))
    if limit is not None:
        parts.append(f"limit{limit}")
    return "_".join(parts)


def print_subset_info(
    split: str,
    languages: Optional[List[str]],
    limit: Optional[int],
    sample_count: int,
) -> None:
    lang_str = ",".join(languages) if languages else "all"
    limit_str = str(limit) if limit is not None else "none"
    print(f"Subset: split={split}, languages={lang_str}, limit={limit_str}, samples={sample_count}")


def ensure_repo_on_path() -> Path:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    return REPO_ROOT


def get_git_commit_hash() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
        )
        return out.decode("utf-8").strip()
    except Exception:
        return "unknown"


def get_run_metadata(model_id: Optional[str] = None) -> Dict[str, Any]:
    meta: Dict[str, Any] = {
        "git_commit_hash": get_git_commit_hash(),
        "date": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "python_version": platform.python_version(),
    }
    if model_id is not None:
        meta["model_id"] = model_id
    return meta


def estimate_tokens(prompts: List[str], num_calls: int) -> Dict[str, int]:
    """Rough dry-run token estimate: sum(prompt chars)/4 + 500 output tokens per call."""
    prompt_tokens = sum(len(p) for p in prompts) // 4
    completion_tokens = max(0, int(num_calls)) * 500
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }


def confirm_live_run(
    estimated_calls: int,
    *,
    yes: bool = False,
    dry_run: bool = False,
    estimated_tokens: Optional[Dict[str, int]] = None,
) -> bool:
    """Enforce Amendment A4: print estimated LLM calls, handle --dry-run, require --yes or interactive confirmation."""
    print(f"Estimated Groq LLM API calls: {estimated_calls}")
    if estimated_tokens is not None:
        print(
            f"Estimated tokens: ~{estimated_tokens['total_tokens']} "
            f"(prompt~{estimated_tokens['prompt_tokens']}, completion~{estimated_tokens['completion_tokens']})"
        )
    if dry_run:
        print("Dry run complete (--dry-run). No live API calls were made.")
        return False
    if yes:
        return True
    try:
        answer = input(f"Proceed with ~{estimated_calls} live Groq API calls? [y/N]: ").strip().lower()
    except EOFError:
        answer = ""
    if answer not in {"y", "yes"}:
        print("Aborted by user (pass --yes to run non-interactively).")
        return False
    return True
