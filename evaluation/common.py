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


def confirm_live_run(
    estimated_calls: int,
    *,
    yes: bool = False,
    dry_run: bool = False,
) -> bool:
    """Enforce Amendment A4: print estimated LLM calls, handle --dry-run, require --yes or interactive confirmation."""
    print(f"Estimated Groq LLM API calls: {estimated_calls}")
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
