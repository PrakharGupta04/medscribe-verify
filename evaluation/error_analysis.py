"""Error analysis Markdown generator from per-item evaluation results."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evaluation.metrics import normalize_term

MAX_ITEMS_PER_GROUP = 15


def _load_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _load_split_json(results_dir: Path, stem: str, split: str) -> Optional[Dict[str, Any]]:
    split_path = results_dir / f"{stem}_{split}.json"
    if split_path.exists():
        return _load_json(split_path)
    if split == "dev":
        legacy = results_dir / f"{stem}.json"
        if legacy.exists():
            return _load_json(legacy)
    return None


def _find_latest_role_json(results_dir: Path, role_results_dir: Optional[Path], split: str) -> Optional[Dict[str, Any]]:
    candidates: List[Path] = []
    for folder in (results_dir, role_results_dir):
        if folder and folder.exists():
            candidates.extend(folder.glob(f"role_labeling_{split}*.json"))
    if not candidates:
        return None
    latest = sorted(candidates, key=lambda p: (p.stat().st_mtime, p.name))[-1]
    return _load_json(latest)


def _emit_capped_lines(lines: List[str], entries: List[str], cap: int = MAX_ITEMS_PER_GROUP) -> None:
    shown = entries[:cap]
    lines.extend(shown)
    omitted = len(entries) - len(shown)
    if omitted > 0:
        lines.append(f"- ... ({omitted} more omitted)")


def generate_error_analysis(
    *,
    split: str = "dev",
    results_dir: Optional[Path] = None,
    role_results_dir: Optional[Path] = None,
    output_path: Optional[Path] = None,
) -> str:
    res_dir = results_dir or (REPO_ROOT / "evaluation" / "results")
    r_dir = role_results_dir if role_results_dir is not None else (REPO_ROOT / "scripts" / "results")

    lines: List[str] = [f"# Error Analysis (split={split})", ""]

    # Choose verifier_current if present, otherwise verifier_baseline
    v_curr = _load_split_json(res_dir, "verifier_current", split)
    v_base = _load_split_json(res_dir, "verifier_baseline", split)
    v_data = v_curr or v_base
    v_label = "verifier_current" if v_curr else ("verifier_baseline" if v_base else None)

    # 1. Verifier Misses (injected claims not flagged) grouped by error type
    lines.append("## 1. Verifier Misses (Injected Claims Not Flagged)")
    if not v_data or not isinstance(v_data.get("items"), list):
        lines.append("Count: 0 (not run yet or no per-item records)")
        lines.append("")
    else:
        misses_by_type: Dict[str, List[str]] = defaultdict(list)
        grouped_injected: Dict[tuple, List[Dict[str, Any]]] = defaultdict(list)
        for item in v_data["items"]:
            if item.get("error_type") == "clean":
                continue
            is_inj = item["injected"] if "injected" in item else bool(item.get("expected_flag"))
            if is_inj:
                grouped_injected[(item.get("id"), str(item.get("error_type")))].append(item)

        total_misses = 0
        for (_rid, etype), grp in grouped_injected.items():
            if any(it.get("status") in {"unsupported", "conflicting"} for it in grp):
                continue
            rep = grp[0]
            total_misses += 1
            misses_by_type[etype].append(
                f"- [{rep.get('id')}] ({rep.get('section')}, status={rep.get('status')}): {rep.get('claim')}"
            )
        lines.append(f"Total misses ({v_label}): {total_misses}")
        for etype in sorted(misses_by_type.keys()):
            group = misses_by_type[etype]
            lines.append(f"### {etype} (count={len(group)})")
            _emit_capped_lines(lines, group)
        lines.append("")

    # 2. Verifier False Positives on Clean Claims
    lines.append("## 2. Verifier False Positives on Clean Claims")
    if not v_data or not isinstance(v_data.get("items"), list):
        lines.append("Count: 0 (not run yet or no per-item records)")
        lines.append("")
    else:
        clean_fps = [
            f"- [{item.get('id')}] ({item.get('section')}, status={item.get('status')}): {item.get('claim')}"
            for item in v_data["items"]
            if item.get("error_type") == "clean" and item.get("status") in {"unsupported", "conflicting"}
        ]
        lines.append(f"Total clean false positives ({v_label}): {len(clean_fps)}")
        _emit_capped_lines(lines, clean_fps)
        lines.append("")

    # 3. Hinglish Detector Errors (frozen versus current)
    lines.append("## 3. Hinglish Detector Errors (Frozen vs Current)")
    hing = _load_json(res_dir / "hinglish_detection.json")
    if not hing or not isinstance(hing.get("items"), list):
        lines.append("Count: 0 (not run yet or no per-item records)")
        lines.append("")
    else:
        frozen_errs: List[str] = []
        current_errs: List[str] = []
        for item in hing["items"]:
            expected = item.get("label") == "hinglish"
            sent = item.get("sentence")
            if bool(item.get("frozen_pred")) != expected:
                kind = "FN" if expected else "FP"
                frozen_errs.append(f"- [{kind}] ({item.get('label')}): {sent}")
            if bool(item.get("current_pred")) != expected:
                kind = "FN" if expected else "FP"
                current_errs.append(f"- [{kind}] ({item.get('label')}): {sent}")
        lines.append(f"Counts: frozen_errors={len(frozen_errs)}, current_errors={len(current_errs)}")
        lines.append(f"### Frozen Errors (count={len(frozen_errs)})")
        _emit_capped_lines(lines, frozen_errs)
        lines.append(f"### Current Errors (count={len(current_errs)})")
        _emit_capped_lines(lines, current_errs)
        lines.append("")

    # 4. Extraction False Negatives and False Positives per Category (Strict)
    lines.append("## 4. Extraction Errors per Category (Strict)")
    ext = _load_split_json(res_dir, "extraction", split)
    if not ext or not isinstance(ext.get("items"), list):
        lines.append("Count: 0 (not run yet or no per-item records)")
        lines.append("")
    else:
        fn_by_cat: Dict[str, List[str]] = defaultdict(list)
        fp_by_cat: Dict[str, List[str]] = defaultdict(list)
        total_fn = 0
        total_fp = 0
        for item in ext["items"]:
            cat = str(item.get("category"))
            rid = item.get("id")
            lang = item.get("language")
            gold_raw = list(item.get("gold", []))
            pred_raw = list(item.get("predicted", []))
            gold_norm = {normalize_term(g): g for g in gold_raw if normalize_term(g)}
            pred_norm = {normalize_term(p): p for p in pred_raw if normalize_term(p)}
            for g_k, g_txt in gold_norm.items():
                if g_k not in pred_norm:
                    total_fn += 1
                    fn_by_cat[cat].append(f"- [{rid} ({lang})] missing gold: {g_txt}")
            for p_k, p_txt in pred_norm.items():
                if p_k not in gold_norm:
                    total_fp += 1
                    fp_by_cat[cat].append(f"- [{rid} ({lang})] extra predicted: {p_txt}")

        lines.append(f"Total strict errors: fn={total_fn}, fp={total_fp}")
        for cat in sorted(set(fn_by_cat.keys()) | set(fp_by_cat.keys())):
            fns = fn_by_cat[cat]
            fps = fp_by_cat[cat]
            lines.append(f"### Category {cat} (FN={len(fns)}, FP={len(fps)})")
            if fns:
                lines.append("False Negatives:")
                _emit_capped_lines(lines, fns)
            if fps:
                lines.append("False Positives:")
                _emit_capped_lines(lines, fps)
        lines.append("")

    # 5. Role Labeling Errors (Old vs New)
    lines.append("## 5. Role Labeling Errors (Old vs New)")
    role = _find_latest_role_json(res_dir, r_dir, split)
    if not role or not isinstance(role.get("items"), list):
        lines.append("Count: 0 (not run yet or no per-item records)")
        lines.append("")
    else:
        old_errs: List[str] = []
        new_errs: List[str] = []
        for item in role["items"]:
            gold_role = str(item.get("gold_role", "")).lower()
            did = item.get("dialogue_id")
            seg_i = item.get("i")
            txt = item.get("text")
            pred_old = str(item.get("pred_old", "")).lower()
            pred_new = str(item.get("pred_new", "")).lower()
            if pred_old != gold_role:
                old_errs.append(f"- [{did}#{seg_i}] gold={gold_role} pred_old={pred_old}: {txt}")
            if pred_new != gold_role:
                new_errs.append(f"- [{did}#{seg_i}] gold={gold_role} pred_new={pred_new}: {txt}")
        lines.append(f"Counts: old_errors={len(old_errs)}, new_errors={len(new_errs)}")
        lines.append(f"### Old Prompt Errors (count={len(old_errs)})")
        _emit_capped_lines(lines, old_errs)
        lines.append(f"### New Prompt Errors (count={len(new_errs)})")
        _emit_capped_lines(lines, new_errs)
        lines.append("")

    text = "\n".join(lines) + "\n"
    out = output_path or (res_dir / f"errors_{split}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return text


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Write Markdown error analysis report from evaluation JSON items.")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    parser.add_argument("--results-dir", default=str(REPO_ROOT / "evaluation" / "results"))
    parser.add_argument("--role-results-dir", default=str(REPO_ROOT / "scripts" / "results"))
    args = parser.parse_args(argv)

    out_path = Path(args.results_dir) / f"errors_{args.split}.md"
    generate_error_analysis(
        split=args.split,
        results_dir=Path(args.results_dir),
        role_results_dir=Path(args.role_results_dir),
        output_path=out_path,
    )
    print(f"Wrote error analysis report to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
