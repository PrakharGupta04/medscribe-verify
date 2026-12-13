"""LIVE LLM-as-Judge baseline (Amendment A3): single-claim verification against transcript."""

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
from backend.app.services.verification_service import split_into_sentences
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
from evaluation.inject_errors import ERROR_TYPES, inject_error
from evaluation.loader import load_transcripts
from evaluation.metrics import detection_rate, false_positive_rate, wilson_interval

JUDGE_SYSTEM_PROMPT = (
    "Is this claim supported by the transcript? "
    "Answer only SUPPORTED, UNSUPPORTED or CONTRADICTED"
)


def _resolve_default_data(data_arg: str | None) -> Path:
    if data_arg:
        return Path(data_arg)
    primary = REPO_ROOT / "evaluation" / "data" / "transcripts.jsonl"
    if primary.exists():
        return primary
    return REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"


def _build_claim_items(records: List[Dict[str, Any]], seed: int = 42) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for rec_idx, rec in enumerate(records):
        transcript = rec["transcript"]
        gold_soap = rec["gold_soap"]

        # Clean claims for false-positive rate
        for sec in ("subjective", "objective", "assessment", "plan"):
            for sent in split_into_sentences(gold_soap.get(sec, "")):
                if sent in {"Not documented", "Not explicitly documented"}:
                    continue
                key = f"{rec['id']}|clean|{sec}|{sent}"
                items.append({
                    "key": key,
                    "sample_id": rec["id"],
                    "kind": "clean",
                    "error_type": None,
                    "section": sec,
                    "claim": sent,
                    "transcript": transcript,
                })

        # Perturbed injected claims for error detection rate
        for et_idx, etype in enumerate(ERROR_TYPES):
            case_seed = seed + (rec_idx * 100) + et_idx
            _, injected_claim, _ = inject_error(
                gold_soap, etype, seed=case_seed, transcript=transcript, gold=rec["gold"]
            )
            key = f"{rec['id']}|perturbed|{etype}|{injected_claim}"
            items.append({
                "key": key,
                "sample_id": rec["id"],
                "kind": "perturbed",
                "error_type": etype,
                "section": None,
                "claim": injected_claim,
                "transcript": transcript,
            })
    return items


def _load_cache(cache_path: Path) -> Dict[str, Dict[str, Any]]:
    done: Dict[str, Dict[str, Any]] = {}
    if not cache_path.exists():
        return done
    for line in cache_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            obj = json.loads(line)
            done[obj["key"]] = obj
    return done


def _parse_verdict(raw_text: str) -> str:
    upper = (raw_text or "").strip().upper()
    if "CONTRADICTED" in upper:
        return "CONTRADICTED"
    if "UNSUPPORTED" in upper:
        return "UNSUPPORTED"
    if "SUPPORTED" in upper:
        return "SUPPORTED"
    return "UNSUPPORTED"


def main() -> int:
    parser = argparse.ArgumentParser(description="LIVE: Evaluate LLM-as-judge per-claim verification.")
    parser.add_argument("--data", default=None, help="Path to transcripts JSONL.")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    parser.add_argument("--languages", default=None, help="Comma-separated languages to include (e.g. en,hi,hinglish).")
    parser.add_argument("--limit", type=int, default=None, help="Max transcript records (round-robin balanced across languages).")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-claims", type=int, default=None, help="Maximum new claims to judge in this run.")
    parser.add_argument("--cache", default=None)
    parser.add_argument("--output", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true")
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
    all_items = _build_claim_items(records, seed=args.seed)

    suffix = subset_suffix(args.split, languages, args.limit)
    cache_path = Path(args.cache) if args.cache else REPO_ROOT / "evaluation" / "results" / f"llm_judge_cache_{suffix}.jsonl"
    cache = _load_cache(cache_path)
    pending = [it for it in all_items if it["key"] not in cache]
    if args.max_claims is not None and args.max_claims >= 0:
        pending = pending[:args.max_claims]

    llm_client.reset()
    print_subset_info(args.split, active_languages, args.limit, len(records))
    judge_prompts = [
        f"{JUDGE_SYSTEM_PROMPT}\nTranscript:\n{it['transcript']}\nClaim:\n{it['claim']}"
        for it in pending
    ]
    est_tokens = estimate_tokens(judge_prompts, len(pending))
    if not confirm_live_run(len(pending), yes=args.yes, dry_run=args.dry_run, estimated_tokens=est_tokens):
        return 0

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    model_id = settings.LLM_MODEL
    chat_url = f"{settings.GROQ_BASE_URL.rstrip('/')}/chat/completions"
    stopped_429 = False
    run_tokens = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    max_attempts = 8 if args.patient else 1
    with cache_path.open("a", encoding="utf-8") as cf:
        for item in pending:
            payload = {
                "model": model_id,
                "temperature": 0.0,
                "max_tokens": 16,
                "messages": [
                    {"role": "system", "content": JUDGE_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": f"Transcript:\n{item['transcript']}\n\nClaim:\n{item['claim']}\n\nAnswer:",
                    },
                ],
            }
            try:
                resp = llm_client.chat_completion(payload, max_attempts=max_attempts, url=chat_url)
            except Exception as exc:
                if "429" in str(exc):
                    print(f"[429] Rate limited on claim '{item['claim'][:40]}...'; stopping cleanly.")
                    stopped_429 = True
                    break
                raise

            body = resp.json()
            raw_ans = body["choices"][0]["message"]["content"]
            verdict = _parse_verdict(raw_ans)
            usage = body.get("usage", {})
            p_tok = int(usage.get("prompt_tokens", 0))
            c_tok = int(usage.get("completion_tokens", 0))
            t_tok = int(usage.get("total_tokens", p_tok + c_tok))
            run_tokens["prompt_tokens"] += p_tok
            run_tokens["completion_tokens"] += c_tok
            run_tokens["total_tokens"] += t_tok

            record_out = {
                "key": item["key"],
                "sample_id": item["sample_id"],
                "kind": item["kind"],
                "error_type": item["error_type"],
                "claim": item["claim"],
                "verdict": verdict,
                "raw_answer": raw_ans.strip(),
                "detected": verdict != "SUPPORTED",
                "usage": {"prompt_tokens": p_tok, "completion_tokens": c_tok, "total_tokens": t_tok},
            }
            cache[item["key"]] = record_out
            cf.write(json.dumps(record_out, ensure_ascii=False) + "\n")
            cf.flush()

    selected_keys = {it["key"] for it in all_items}
    scoped_done = [v for k, v in cache.items() if k in selected_keys]
    clean_done = [v for v in scoped_done if v["kind"] == "clean"]
    clean_fp = sum(1 for v in clean_done if v["verdict"] != "SUPPORTED")

    by_error_type: Dict[str, Dict[str, Any]] = {}
    for et in ERROR_TYPES:
        et_items = [v for v in scoped_done if v["kind"] == "perturbed" and v["error_type"] == et]
        det = sum(1 for v in et_items if v["verdict"] != "SUPPORTED")
        by_error_type[et] = {
            "total": len(et_items),
            "detected": det,
            "detection_rate": detection_rate(det, len(et_items)),
            "detection_ci": list(wilson_interval(det, len(et_items))),
        }

    total_usage = {
        "prompt_tokens": sum(v.get("usage", {}).get("prompt_tokens", 0) for v in scoped_done),
        "completion_tokens": sum(v.get("usage", {}).get("completion_tokens", 0) for v in scoped_done),
        "total_tokens": sum(v.get("usage", {}).get("total_tokens", 0) for v in scoped_done),
    }

    items = [
        {
            "id": v["sample_id"],
            "claim": v["claim"],
            "error_type": v["error_type"] or "clean",
            "answer": v["verdict"],
        }
        for v in scoped_done
    ]

    token_usage = llm_client.snapshot()
    summary = {
        "split": args.split,
        "languages": active_languages,
        "limit": args.limit,
        "dataset": str(data_path),
        "completed_claims": len(scoped_done),
        "total_claims": len(all_items),
        "stopped_on_429": stopped_429,
        "clean_claims_total": len(clean_done),
        "clean_claims_flagged": clean_fp,
        "overall_false_positive_rate": false_positive_rate(clean_fp, len(clean_done)),
        "overall_false_positive_ci": list(wilson_interval(clean_fp, len(clean_done))),
        "by_error_type": by_error_type,
        "items": items,
        "token_usage": token_usage,
        "run_token_usage": run_tokens,
        "cumulative_token_usage": total_usage,
        "metadata": get_run_metadata(model_id=model_id),
    }

    out_path = Path(args.output) if args.output else REPO_ROOT / "evaluation" / "results" / f"llm_judge_{args.split}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Token usage: {token_usage}")
    print(f"Wrote LLM judge evaluation results to {out_path}")
    return 1 if stopped_429 else 0


if __name__ == "__main__":
    raise SystemExit(main())
