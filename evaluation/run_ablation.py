"""LIVE ablation script: SOAP sentinel enforcement (Variant A raw LLM vs Variant B current)."""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import settings
from backend.app.schemas.consultation import (
    ClinicalExtraction,
    ExtractedAllergy,
    ExtractedMedication,
    ExtractedSymptom,
)
from backend.app.services import llm_client
from backend.app.services.soap_service import (
    GROQ_CHAT_URL,
    SENTINEL_ASSESSMENT,
    SENTINEL_OBJECTIVE,
    SENTINEL_PLAN,
    SOAP_MAX_TOKENS,
    SOAP_MODEL,
    SOAP_SYSTEM_PROMPT,
    generate_soap_draft_groq,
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

SENTINELS = {
    "objective": SENTINEL_OBJECTIVE,
    "assessment": SENTINEL_ASSESSMENT,
    "plan": SENTINEL_PLAN,
}


def _resolve_default_data(data_arg: str | None) -> Path:
    if data_arg:
        return Path(data_arg)
    primary = REPO_ROOT / "evaluation" / "data" / "transcripts.jsonl"
    if primary.exists():
        return primary
    return REPO_ROOT / "evaluation" / "data" / "sample_transcripts.jsonl"


def _build_clinical_extraction(gold: Dict[str, Any]) -> ClinicalExtraction:
    return ClinicalExtraction(
        symptoms=[ExtractedSymptom(name=str(s)) for s in gold.get("symptoms", [])],
        medications=[ExtractedMedication(name=str(m)) for m in gold.get("medications", [])],
        allergies=[ExtractedAllergy(substance=str(a)) for a in gold.get("allergies", [])],
        negative_findings=[str(n) for n in gold.get("negative_findings", [])],
        diagnoses=[str(d) for d in gold.get("diagnoses", [])],
        plan=[str(p) for p in gold.get("plan", [])],
    )


def _generate_variant_a_raw(transcript: str, clinical_data: ClinicalExtraction) -> Dict[str, str]:
    """Variant A: same prompt & model as soap_service, NO Python sentinel post-processing."""
    clinical_summary = json.dumps(clinical_data.model_dump(mode="json"), indent=2)
    user_prompt = (
        f"Generate a strict, conservative SOAP draft note based ONLY on the consultation transcript "
        f"and structured clinical extraction provided below.\n\n"
        f"--- RAW TRANSCRIPT ---\n{transcript.strip()}\n\n"
        f"--- STRUCTURED CLINICAL EXTRACTION ---\n{clinical_summary}\n\n"
        f"JSON Output:"
    )
    payload = {
        "model": SOAP_MODEL,
        "temperature": 0.0,
        "max_tokens": SOAP_MAX_TOKENS,
        "messages": [
            {"role": "system", "content": SOAP_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }
    resp = llm_client.chat_completion(payload, url=GROQ_CHAT_URL)
    raw = resp.json()["choices"][0]["message"]["content"].strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    parsed = json.loads(raw.strip())
    return {
        "subjective": (parsed.get("subjective") or "").strip(),
        "objective": (parsed.get("objective") or "").strip(),
        "assessment": (parsed.get("assessment") or "").strip(),
        "plan": (parsed.get("plan") or "").strip(),
    }


def _eligible_sections(rec: Dict[str, Any]) -> List[str]:
    eligible = []
    gold = rec["gold"]
    gold_soap = rec["gold_soap"]
    if gold_soap.get("objective", "").strip() == SENTINEL_OBJECTIVE:
        eligible.append("objective")
    if len(gold.get("diagnoses", [])) == 0:
        eligible.append("assessment")
    if len(gold.get("plan", [])) == 0:
        eligible.append("plan")
    return eligible


def _load_cache(cache_path: Path) -> Dict[str, Dict[str, Any]]:
    done: Dict[str, Dict[str, Any]] = {}
    if not cache_path.exists():
        return done
    for line in cache_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            item = json.loads(line)
            done[item["id"]] = item
    return done


def main() -> int:
    parser = argparse.ArgumentParser(description="LIVE ablation: Variant A (no sentinel post-proc) vs Variant B (current).")
    parser.add_argument("--data", default=None, help="Path to transcripts JSONL.")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    parser.add_argument("--languages", default=None, help="Comma-separated languages to include (e.g. en,hi,hinglish).")
    parser.add_argument("--limit", type=int, default=None, help="Max records (round-robin balanced across languages).")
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
    eligible_recs = [r for r in records if _eligible_sections(r)]
    eligible_ids = {r["id"] for r in eligible_recs}

    suffix = subset_suffix(args.split, languages, args.limit)
    cache_path = Path(args.cache) if args.cache else REPO_ROOT / "evaluation" / "results" / f"ablation_cache_{suffix}.jsonl"
    cache = _load_cache(cache_path)
    pending = [r for r in eligible_recs if r["id"] not in cache]

    llm_client.reset()
    print_subset_info(args.split, active_languages, args.limit, len(records))
    ablation_prompts = [
        SOAP_SYSTEM_PROMPT + r["transcript"] + json.dumps(r["gold"])
        for r in pending
        for _ in range(2)
    ]
    est_tokens = estimate_tokens(ablation_prompts, len(pending) * 2)
    # 2 LLM calls per sample (Variant A + Variant B)
    if not confirm_live_run(len(pending) * 2, yes=args.yes, dry_run=args.dry_run, estimated_tokens=est_tokens):
        return 0

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    orig_max_attempts = settings.LLM_MAX_ATTEMPTS
    settings.LLM_MAX_ATTEMPTS = 8 if args.patient else 1
    stopped_429 = False
    try:
        with cache_path.open("a", encoding="utf-8") as cf:
            for rec in pending:
                cdata = _build_clinical_extraction(rec["gold"])
                try:
                    out_a = _generate_variant_a_raw(rec["transcript"], cdata)
                    out_b_draft = generate_soap_draft_groq(rec["transcript"], cdata)
                except Exception as exc:
                    if "429" in str(exc):
                        print(f"[429] Rate limited on id={rec['id']}; stopping cleanly.")
                        stopped_429 = True
                        break
                    raise
                entry = {
                    "id": rec["id"],
                    "eligible": _eligible_sections(rec),
                    "variant_a": out_a,
                    "variant_b": {
                        "objective": out_b_draft.objective,
                        "assessment": out_b_draft.assessment,
                        "plan": out_b_draft.plan,
                    },
                }
                cache[rec["id"]] = entry
                cf.write(json.dumps(entry, ensure_ascii=False) + "\n")
                cf.flush()
    finally:
        settings.LLM_MAX_ATTEMPTS = orig_max_attempts

    def _summarize(variant_key: str) -> Dict[str, Any]:
        by_sec: Dict[str, Dict[str, Any]] = {}
        total_elig = 0
        total_viol = 0
        scoped_cache = [c for c in cache.values() if c["id"] in eligible_ids]
        for sec in ("objective", "assessment", "plan"):
            elig_items = [c for c in scoped_cache if sec in c["eligible"]]
            viol = sum(
                1 for c in elig_items
                if (c[variant_key].get(sec) or "").strip() != SENTINELS[sec]
            )
            n = len(elig_items)
            total_elig += n
            total_viol += viol
            by_sec[sec] = {
                "total": n,
                "non_sentinel": viol,
                "non_sentinel_rate": round(viol / n, 6) if n > 0 else 0.0,
            }
        return {
            "by_section": by_sec,
            "overall_total": total_elig,
            "overall_non_sentinel": total_viol,
            "overall_non_sentinel_rate": round(total_viol / total_elig, 6) if total_elig > 0 else 0.0,
        }

    scoped_cache = [c for c in cache.values() if c["id"] in eligible_ids]
    items: List[Dict[str, Any]] = []
    for c in scoped_cache:
        for variant_key in ("variant_a", "variant_b"):
            for sec in c["eligible"]:
                out_text = (c[variant_key].get(sec) or "").strip()
                items.append({
                    "id": c["id"],
                    "variant": variant_key,
                    "section": sec,
                    "output": out_text,
                    "is_sentinel": out_text == SENTINELS[sec],
                })

    token_usage = llm_client.snapshot()
    summary = {
        "split": args.split,
        "languages": active_languages,
        "limit": args.limit,
        "dataset": str(data_path),
        "completed_samples": len([cid for cid in cache if cid in eligible_ids]),
        "eligible_samples": len(eligible_recs),
        "stopped_on_429": stopped_429,
        "variant_a_no_sentinel": _summarize("variant_a"),
        "variant_b_current": _summarize("variant_b"),
        "items": items,
        "token_usage": token_usage,
        "metadata": get_run_metadata(model_id=SOAP_MODEL),
    }

    out_path = Path(args.output) if args.output else REPO_ROOT / "evaluation" / "results" / f"ablation_{args.split}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Token usage: {token_usage}")
    print(f"Wrote ablation results to {out_path}")
    return 1 if stopped_429 else 0


if __name__ == "__main__":
    raise SystemExit(main())
