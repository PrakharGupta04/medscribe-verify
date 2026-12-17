"""Generate LaTeX tabular snippets under evaluation/results/tables/*.tex from evaluation/results/*.json."""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


from evaluation.metrics import wilson_interval


def _tex_escape(s: str) -> str:
    return str(s).replace("_", "\\_").replace("%", "\\%").replace("&", "\\&")


def _fmt_pct(val: Optional[float]) -> str:
    if val is None:
        return "--"
    return f"{val * 100:.1f}\\%"


def _fmt_count_rate_ci(
    k: Optional[int],
    n: Optional[int],
    rate: Optional[float],
    ci: Optional[List[float]] = None,
) -> str:
    if rate is None:
        return "--"
    if k is None or n is None:
        return _fmt_pct(rate)
    lo, hi = (ci[0], ci[1]) if (isinstance(ci, (list, tuple)) and len(ci) == 2) else wilson_interval(int(k), int(n))
    return f"{int(k)}/{int(n)} ({_fmt_pct(rate)}, [{lo:.2f}, {hi:.2f}])"


def _load_split_json_if_exists(results_dir: Path, stem: str, split: str) -> Optional[Dict[str, Any]]:
    split_path = results_dir / f"{stem}_{split}.json"
    if split_path.exists():
        return json.loads(split_path.read_text(encoding="utf-8"))
    legacy_path = results_dir / f"{stem}.json"
    if legacy_path.exists():
        return json.loads(legacy_path.read_text(encoding="utf-8"))
    print(f"[make_tables] Missing input: {split_path} (skipping corresponding table)")
    return None


def _load_json_if_exists(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        print(f"[make_tables] Missing input: {path} (skipping corresponding table)")
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _build_verifier_table(
    baseline: Optional[Dict[str, Any]],
    current: Optional[Dict[str, Any]],
    llm_judge: Optional[Dict[str, Any]],
) -> Optional[str]:
    if not baseline and not current and not llm_judge:
        return None

    headers = ["Error Type"]
    if baseline:
        headers.append("Baseline Det.")
    if current:
        headers.append("Current Det.")
    if llm_judge:
        headers.append("LLM Judge Det.")

    col_spec = "l" + "r" * (len(headers) - 1)
    ref_dict = (current or baseline or llm_judge or {}).get("by_error_type", {})
    error_types = list(ref_dict.keys())

    lines = [
        f"\\begin{{tabular}}{{{col_spec}}}",
        "\\hline",
        " & ".join(headers) + " \\\\",
        "\\hline",
    ]
    for et in error_types:
        row = [_tex_escape(et)]
        for src in (baseline, current, llm_judge):
            if src is not None:
                entry = src.get("by_error_type", {}).get(et, {})
                row.append(
                    _fmt_count_rate_ci(
                        entry.get("detected"),
                        entry.get("total"),
                        entry.get("detection_rate"),
                        entry.get("detection_ci"),
                    )
                )
        lines.append(" & ".join(row) + " \\\\")

    fpr_row = ["Clean False-Positive Rate"]
    for src in (baseline, current, llm_judge):
        if src is not None:
            fpr_row.append(
                _fmt_count_rate_ci(
                    src.get("clean_claims_flagged"),
                    src.get("clean_claims_total"),
                    src.get("overall_false_positive_rate"),
                    src.get("overall_false_positive_ci"),
                )
            )
    lines.extend([
        "\\hline",
        " & ".join(fpr_row) + " \\\\",
        "\\hline",
        "\\end{tabular}",
    ])
    return "\n".join(lines) + "\n"


def _build_extraction_table(data: Dict[str, Any]) -> str:
    lenient_cat = data.get("lenient_by_category")
    lenient_ov = data.get("lenient_overall")
    has_lenient = isinstance(lenient_cat, dict) and isinstance(lenient_ov, dict)

    if has_lenient:
        lines = [
            "\\begin{tabular}{lrrrrrr}",
            "\\hline",
            "Category & Strict P & Strict R & Strict F1 & Lenient P & Lenient R & Lenient F1 \\\\",
            "\\hline",
        ]
        for cat, stats in data.get("by_category", {}).items():
            l_stats = lenient_cat.get(cat, {})
            lines.append(
                f"{_tex_escape(cat)} & {_fmt_pct(stats.get('precision'))} & "
                f"{_fmt_pct(stats.get('recall'))} & {_fmt_pct(stats.get('f1'))} & "
                f"{_fmt_pct(l_stats.get('precision'))} & {_fmt_pct(l_stats.get('recall'))} & "
                f"{_fmt_pct(l_stats.get('f1'))} \\\\"
            )
        ov = data.get("overall", {})
        lines.extend([
            "\\hline",
            f"Overall (Micro) & {_fmt_pct(ov.get('precision'))} & "
            f"{_fmt_pct(ov.get('recall'))} & {_fmt_pct(ov.get('f1'))} & "
            f"{_fmt_pct(lenient_ov.get('precision'))} & {_fmt_pct(lenient_ov.get('recall'))} & "
            f"{_fmt_pct(lenient_ov.get('f1'))} \\\\",
            "\\hline",
            "\\end{tabular}",
        ])
        return "\n".join(lines) + "\n"

    lines = [
        "\\begin{tabular}{lrrr}",
        "\\hline",
        "Category & Strict Precision & Strict Recall & Strict F1 \\\\",
        "\\hline",
    ]
    for cat, stats in data.get("by_category", {}).items():
        lines.append(
            f"{_tex_escape(cat)} & {_fmt_pct(stats.get('precision'))} & "
            f"{_fmt_pct(stats.get('recall'))} & {_fmt_pct(stats.get('f1'))} \\\\"
        )
    ov = data.get("overall", {})
    lines.extend([
        "\\hline",
        f"Overall (Micro) & {_fmt_pct(ov.get('precision'))} & "
        f"{_fmt_pct(ov.get('recall'))} & {_fmt_pct(ov.get('f1'))} \\\\",
        "\\hline",
        "\\end{tabular}",
    ])
    return "\n".join(lines) + "\n"


def _build_hinglish_table(data: Dict[str, Any]) -> str:
    fr = data.get("frozen", {})
    cur = data.get("current", {})
    lines = [
        "\\begin{tabular}{lrr}",
        "\\hline",
        "Detector & English FPR & Hinglish Recall \\\\",
        "\\hline",
        (
            f"Frozen Baseline & "
            f"{_fmt_count_rate_ci(fr.get('english_false_positives'), fr.get('english_count'), fr.get('english_false_positive_rate'), fr.get('english_false_positive_ci'))} & "
            f"{_fmt_count_rate_ci(fr.get('hinglish_true_positives'), fr.get('hinglish_count'), fr.get('hinglish_recall'), fr.get('hinglish_recall_ci'))} \\\\"
        ),
        (
            f"Current & "
            f"{_fmt_count_rate_ci(cur.get('english_false_positives'), cur.get('english_count'), cur.get('english_false_positive_rate'), cur.get('english_false_positive_ci'))} & "
            f"{_fmt_count_rate_ci(cur.get('hinglish_true_positives'), cur.get('hinglish_count'), cur.get('hinglish_recall'), cur.get('hinglish_recall_ci'))} \\\\"
        ),
        "\\hline",
        "\\end{tabular}",
    ]
    return "\n".join(lines) + "\n"


def _build_ablation_table(data: Dict[str, Any]) -> str:
    va = data.get("variant_a_no_sentinel", {})
    vb = data.get("variant_b_current", {})
    lines = [
        "\\begin{tabular}{lrr}",
        "\\hline",
        "Section (No Evidence) & Variant A (No Post-Proc.) Non-Sentinel & Variant B (Current) Non-Sentinel \\\\",
        "\\hline",
    ]
    for sec in ("objective", "assessment", "plan"):
        a_sec = va.get("by_section", {}).get(sec, {})
        b_sec = vb.get("by_section", {}).get(sec, {})
        lines.append(
            f"{_tex_escape(sec.title())} & "
            f"{_fmt_count_rate_ci(a_sec.get('non_sentinel'), a_sec.get('total'), a_sec.get('non_sentinel_rate'))} & "
            f"{_fmt_count_rate_ci(b_sec.get('non_sentinel'), b_sec.get('total'), b_sec.get('non_sentinel_rate'))} \\\\"
        )
    lines.extend(["\\hline", "\\end{tabular}"])
    return "\n".join(lines) + "\n"


def _build_diarization_table(files_data: List[Dict[str, Any]]) -> str:
    lines = [
        "\\begin{tabular}{lrrrrr}",
        "\\hline",
        "Backend & Miss & False Alarm & Confusion & DER & Role Accuracy \\\\",
        "\\hline",
    ]
    for d in files_data:
        ov = d.get("overall", {})
        lines.append(
            f"{_tex_escape(d.get('backend', 'unknown'))} & "
            f"{_fmt_pct(ov.get('miss'))} & {_fmt_pct(ov.get('false_alarm'))} & "
            f"{_fmt_pct(ov.get('confusion'))} & {_fmt_pct(ov.get('der'))} & "
            f"{_fmt_pct(ov.get('role_accuracy'))} \\\\"
        )
    lines.extend(["\\hline", "\\end{tabular}"])
    return "\n".join(lines) + "\n"


def _with_split_header(tex: str, split: str) -> str:
    return f"% Split: {split}\n" + tex


def generate_tables(results_dir: Path, tables_dir: Path, split: str = "test") -> List[Path]:
    tables_dir.mkdir(parents=True, exist_ok=True)
    written: List[Path] = []

    v_base = _load_split_json_if_exists(results_dir, "verifier_baseline", split)
    v_curr = _load_split_json_if_exists(results_dir, "verifier_current", split)
    v_judge = _load_split_json_if_exists(results_dir, "llm_judge", split)
    verifier_tex = _build_verifier_table(v_base, v_curr, v_judge)
    if verifier_tex:
        p = tables_dir / "verifier.tex"
        p.write_text(_with_split_header(verifier_tex, split), encoding="utf-8")
        written.append(p)

    ext = _load_split_json_if_exists(results_dir, "extraction", split)
    if ext:
        p = tables_dir / "extraction.tex"
        p.write_text(_with_split_header(_build_extraction_table(ext), split), encoding="utf-8")
        written.append(p)

    hing = _load_json_if_exists(results_dir / "hinglish_detection.json")
    if hing:
        p = tables_dir / "hinglish.tex"
        p.write_text(_with_split_header(_build_hinglish_table(hing), split), encoding="utf-8")
        written.append(p)

    ablation = _load_split_json_if_exists(results_dir, "ablation", split)
    if ablation:
        p = tables_dir / "ablation.tex"
        p.write_text(_with_split_header(_build_ablation_table(ablation), split), encoding="utf-8")
        written.append(p)

    diar_files = sorted(results_dir.glob("diarization_*.json"))
    if diar_files:
        diar_data = [json.loads(df.read_text(encoding="utf-8")) for df in diar_files]
        p = tables_dir / "diarization.tex"
        p.write_text(_with_split_header(_build_diarization_table(diar_data), split), encoding="utf-8")
        written.append(p)
    else:
        print(f"[make_tables] Missing input: {results_dir / 'diarization_*.json'} (skipping diarization table)")

    return written


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate LaTeX tables from evaluation JSON results.")
    parser.add_argument("--results-dir", default=str(REPO_ROOT / "evaluation" / "results"))
    parser.add_argument("--tables-dir", default=None)
    parser.add_argument(
        "--split",
        choices=["dev", "test", "all"],
        default="test",
        help="Split results to tabulate (default: test).",
    )
    args = parser.parse_args()

    res_dir = Path(args.results_dir)
    tbl_dir = Path(args.tables_dir) if args.tables_dir else res_dir / "tables"
    written = generate_tables(res_dir, tbl_dir, split=args.split)
    print(f"Generated {len(written)} LaTeX table file(s) in {tbl_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
