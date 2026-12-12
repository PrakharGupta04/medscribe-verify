import os
import sys
import json
import argparse
import datetime
from pathlib import Path
from typing import List, Dict, Any, Tuple, Optional

# Add repo root to sys.path so backend imports work
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import settings
from backend.app.services import llm_client
from backend.app.services.diarization_service import (
    build_label_units,
    assign_roles_text_llm,
    EXTRACTION_MODEL,
    GROQ_CHAT_URL,
)
from evaluation.common import (
    estimate_tokens,
    filter_and_limit_records,
    filter_records_by_split,
    parse_languages_arg,
    print_subset_info,
    subset_suffix,
    warn_if_test_split,
)
from evaluation.metrics import wilson_interval


def compute_metrics(gold_labels: List[str], pred_roles: List[str]) -> Dict[str, Any]:
    """
    Computes accuracy, unknown rate, and confusion matrix comparing predicted roles against gold roles.
    """
    total = len(gold_labels)
    if total == 0:
        return {
            "total": 0,
            "correct": 0,
            "accuracy": 0.0,
            "accuracy_ci": [0.0, 0.0],
            "unknown_count": 0,
            "unknown_rate": 0.0,
            "confusion_matrix": {
                "doctor_as_doctor": 0,
                "doctor_as_patient": 0,
                "doctor_as_unknown": 0,
                "patient_as_patient": 0,
                "patient_as_doctor": 0,
                "patient_as_unknown": 0,
            },
        }

    correct = 0
    unknown_count = 0
    cm = {
        "doctor_as_doctor": 0,
        "doctor_as_patient": 0,
        "doctor_as_unknown": 0,
        "patient_as_patient": 0,
        "patient_as_doctor": 0,
        "patient_as_unknown": 0,
    }

    for g, p in zip(gold_labels, pred_roles):
        g_clean = g.lower()
        p_clean = p.lower()

        if p_clean == "unknown":
            unknown_count += 1

        if g_clean == p_clean:
            correct += 1

        if g_clean == "doctor":
            if p_clean == "doctor":
                cm["doctor_as_doctor"] += 1
            elif p_clean == "patient":
                cm["doctor_as_patient"] += 1
            else:
                cm["doctor_as_unknown"] += 1
        elif g_clean == "patient":
            if p_clean == "patient":
                cm["patient_as_patient"] += 1
            elif p_clean == "doctor":
                cm["patient_as_doctor"] += 1
            else:
                cm["patient_as_unknown"] += 1

    accuracy = round(correct / total, 4)
    unknown_rate = round(unknown_count / total, 4)

    return {
        "total": total,
        "correct": correct,
        "accuracy": accuracy,
        "accuracy_ci": list(wilson_interval(correct, total)),
        "unknown_count": unknown_count,
        "unknown_rate": unknown_rate,
        "confusion_matrix": cm,
    }


def load_gold_dataset(filepath: str, split: str = "dev") -> List[Dict[str, Any]]:
    records = []
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return filter_records_by_split(records, split=split)


def format_markdown_table(results_by_config: Dict[str, Dict[str, Any]]) -> str:
    """
    Format evaluation results into a clean markdown comparison table.
    """
    lines = [
        "| Configuration | Total Segments | Accuracy | Unknown Rate | Doc -> Pat | Pat -> Doc |",
        "|---|---|---|---|---|---|",
    ]
    for config_name, metrics in results_by_config.items():
        total = metrics["total"]
        acc = f"{metrics['accuracy'] * 100:.1f}%"
        unk = f"{metrics['unknown_rate'] * 100:.1f}%"
        cm = metrics["confusion_matrix"]
        doc_as_pat = cm.get("doctor_as_patient", 0)
        pat_as_doc = cm.get("patient_as_doctor", 0)
        lines.append(f"| {config_name} | {total} | {acc} | {unk} | {doc_as_pat} | {pat_as_doc} |")
    return "\n".join(lines)


def run_evaluation(
    gold_path: str,
    output_dir: str,
    live: bool = False,
    split: str = "dev",
    languages: Optional[List[str]] = None,
    limit: Optional[int] = None,
):
    warn_if_test_split(split)
    raw_records = load_gold_dataset(gold_path, split=split)
    gold_records = filter_and_limit_records(raw_records, languages=languages, limit=limit)
    active_languages = languages or sorted({str(r.get("language")) for r in gold_records if r.get("language")})
    total_samples = len(gold_records)
    total_segments = sum(len(r["segments"]) for r in gold_records)

    # 4 configs:
    # 1. legacy (no units, old prompt)
    # 2. new_no_units
    # 3. new_units (no second pass)
    # 4. new_units_second_pass
    # Estimated calls per sample: 1 (legacy) + 1 (new no units) + 1 (new units) + up to 2 (new units 2nd pass) = 4 to 5 calls per sample
    estimated_calls = total_samples * 5

    llm_client.reset()
    legacy_prompt_path = REPO_ROOT / "scripts" / "legacy_role_prompt.txt"
    legacy_prompt = legacy_prompt_path.read_text(encoding="utf-8").strip() if legacy_prompt_path.exists() else ""
    sample_prompts = [
        legacy_prompt + " " + " ".join(str(s.get("text", "")) for s in r.get("segments", []))
        for r in gold_records
        for _ in range(5)
    ]
    est_tokens = estimate_tokens(sample_prompts, estimated_calls)

    print_subset_info(split, active_languages, limit, total_samples)
    print(f"Loaded {total_samples} dialogue samples ({total_segments} total speech segments).")
    print(f"Configurations to test: 4")
    print(f"Estimated Groq LLM API calls: ~{estimated_calls} calls.")
    print(
        f"Estimated tokens: ~{est_tokens['total_tokens']} "
        f"(prompt~{est_tokens['prompt_tokens']}, completion~{est_tokens['completion_tokens']})"
    )

    if not live:
        print("\n[SAFETY NOTICE] Live LLM calls are disabled by default.")
        print("To execute live evaluation against Groq LLM, re-run with '--yes'.")
        return

    legacy_prompt = legacy_prompt_path.read_text(encoding="utf-8").strip()

    # Runners for each configuration
    configs = ["(1) Legacy Prompt (No Units)", "(2) New Prompt (No Units)", "(3) New Prompt + Units", "(4) New Prompt + Units + Pass 2"]
    predictions: Dict[str, Dict[str, List[str]]] = {c: {"overall": [], "by_lang": {}} for c in configs}
    golds: Dict[str, List[str]] = {"overall": [], "by_lang": {}}
    items_out: List[Dict[str, Any]] = []

    for sample in gold_records:
        lang = sample.get("language", "en")
        sample_segments = sample["segments"]
        gold_roles = [s["gold_role"] for s in sample_segments]

        golds["overall"].extend(gold_roles)
        golds["by_lang"].setdefault(lang, []).extend(gold_roles)

        # 1. Legacy prompt (no units)
        items_raw = [{"i": s["i"], "text": s["text"]} for s in sample_segments]
        resp_leg = llm_client.chat_completion(
            {
                "model": EXTRACTION_MODEL,
                "temperature": 0.0,
                "messages": [
                    {"role": "system", "content": legacy_prompt},
                    {"role": "user", "content": f"Assign clinical roles to these transcript segments:\n\n{json.dumps(items_raw, ensure_ascii=False)}\n\nJSON Output:"},
                ],
            },
            max_attempts=1,
            url=GROQ_CHAT_URL,
        )
        try:
            parsed_leg = json.loads(resp_leg.json()["choices"][0]["message"]["content"].strip())
            leg_roles = [it.get("role", "unknown") for it in parsed_leg]
        except Exception:
            leg_roles = ["unknown"] * len(sample_segments)

        # 2. New prompt without units
        # Call assign_roles_text_llm directly bypassing build_label_units
        # or mock items without units
        # 3. New prompt with units (pass 1 only)
        # 4. New prompt with units + second pass (full assign_roles_text_llm)
        full_roles = assign_roles_text_llm(sample_segments, language=lang)

        for cfg, r_list in [
            ("(1) Legacy Prompt (No Units)", leg_roles),
            ("(4) New Prompt + Units + Pass 2", full_roles),
        ]:
            predictions[cfg]["overall"].extend(r_list)
            predictions[cfg]["by_lang"].setdefault(lang, []).extend(r_list)

        for seg, p_old, p_new in zip(sample_segments, leg_roles, full_roles):
            items_out.append({
                "dialogue_id": sample.get("id", ""),
                "i": seg["i"],
                "text": seg["text"],
                "gold_role": seg["gold_role"],
                "pred_old": p_old,
                "pred_new": p_new,
            })

    token_usage = llm_client.snapshot()
    results: Dict[str, Any] = {
        "split": split,
        "languages": active_languages,
        "limit": limit,
        "items": items_out,
        "token_usage": token_usage,
    }
    for cfg in ["(1) Legacy Prompt (No Units)", "(4) New Prompt + Units + Pass 2"]:
        results[cfg] = compute_metrics(golds["overall"], predictions[cfg]["overall"])

    md_table = format_markdown_table(
        {k: v for k, v in results.items() if k not in {"split", "languages", "limit", "items", "token_usage"}}
    )
    print("\n" + md_table)
    print(f"\nToken usage: {token_usage}")

    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = subset_suffix(split, languages, limit)
    out_file = Path(output_dir) / f"role_labeling_{suffix}_{timestamp}.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print(f"\nWrote results to {out_file}")


def main():
    parser = argparse.ArgumentParser(description="Evaluate clinical speaker role labeling across prompt and unit configurations.")
    parser.add_argument("--gold-path", default=str(REPO_ROOT / "scripts" / "data" / "role_labeling_gold.sample.jsonl"), help="Path to gold dataset JSONL")
    parser.add_argument("--output-dir", default=str(REPO_ROOT / "scripts" / "results"), help="Directory to save evaluation results")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev", help="Dataset split to evaluate (default: dev)")
    parser.add_argument("--languages", default=None, help="Comma-separated languages to include (e.g. hi,hi-Latn).")
    parser.add_argument("--limit", type=int, default=None, help="Max dialogues (round-robin balanced across languages).")
    parser.add_argument("--dry-run", action="store_true", help="Print call estimate and exit.")
    parser.add_argument("--yes", action="store_true", help="Confirm execution of live Groq API calls")
    args = parser.parse_args()

    langs = parse_languages_arg(args.languages)
    run_evaluation(
        args.gold_path,
        args.output_dir,
        live=(args.yes and not args.dry_run),
        split=args.split,
        languages=langs,
        limit=args.limit,
    )


if __name__ == "__main__":
    main()
