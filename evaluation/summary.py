"""Plain-text & Markdown summary of evaluation results for a split."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evaluation.metrics import wilson_interval


def _fmt_rate_ci(
    k: Optional[int],
    n: Optional[int],
    rate: Optional[float],
    ci: Optional[List[float]] = None,
) -> str:
    if rate is None:
        return "n/a"
    if k is None or n is None:
        return f"{rate * 100:.1f}%"
    if isinstance(ci, (list, tuple)) and len(ci) == 2:
        lo, hi = float(ci[0]), float(ci[1])
    else:
        lo, hi = wilson_interval(int(k), int(n))
    return f"{int(k)}/{int(n)} ({rate * 100:.1f}%, [{lo:.2f}, {hi:.2f}])"


def _fmt_tokens(data: Dict[str, Any]) -> str:
    usage = data.get("token_usage") or data.get("run_token_usage")
    if not isinstance(usage, dict):
        return "n/a"
    return (
        f"total={usage.get('total_tokens', 0)} "
        f"(prompt={usage.get('prompt_tokens', 0)}, completion={usage.get('completion_tokens', 0)})"
    )


def _fmt_meta(data: Dict[str, Any]) -> str:
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    model = meta.get("model_id") or data.get("model_id") or "offline"
    date = meta.get("date") or "unknown"
    return f"model={model} | date={date}"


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


def _fmt_fp_breakdown(breakdown: Any) -> str:
    if not isinstance(breakdown, dict) or not breakdown:
        return ""
    parts = []
    for key in sorted(breakdown.keys()):
        d = breakdown[key]
        if not isinstance(d, dict):
            continue
        parts.append(f"{key}={_fmt_rate_ci(d.get('k'), d.get('n'), d.get('rate'), d.get('ci'))}")
    return ", ".join(parts)


def _append_verifier_block(
    lines: List[str],
    label: str,
    data: Optional[Dict[str, Any]],
    *,
    prefix: str = "- ",
    show_sample_count: bool = False,
) -> None:
    if not data:
        lines.append(f"{prefix}{label}: not run yet")
        return
    fpr = _fmt_rate_ci(
        data.get("clean_claims_flagged"),
        data.get("clean_claims_total"),
        data.get("overall_false_positive_rate"),
        data.get("overall_false_positive_ci"),
    )
    n_tag = f" (n={data.get('sample_count', 0)})" if show_sample_count else ""
    lines.append(
        f"{prefix}{label}{n_tag}: clean_FPR={fpr} | tokens={_fmt_tokens(data)} | {_fmt_meta(data)}"
    )
    sub_indent = "  " + ("  " if prefix.startswith("  ") else "")
    fp_lang = _fmt_fp_breakdown(data.get("fp_by_language"))
    if fp_lang:
        lines.append(f"{sub_indent}- fp_by_language: {fp_lang}")
    fp_sec = _fmt_fp_breakdown(data.get("fp_by_section"))
    if fp_sec:
        lines.append(f"{sub_indent}- fp_by_section: {fp_sec}")
    for et, stats in data.get("by_error_type", {}).items():
        det_str = _fmt_rate_ci(
            stats.get("detected"),
            stats.get("total"),
            stats.get("detection_rate"),
            stats.get("detection_ci"),
        )
        lines.append(f"{sub_indent}- {et}: {det_str}")


def generate_summary(
    *,
    split: str = "dev",
    results_dir: Optional[Path] = None,
    role_results_dir: Optional[Path] = None,
    output_path: Optional[Path] = None,
) -> str:
    res_dir = results_dir or (REPO_ROOT / "evaluation" / "results")
    r_dir = role_results_dir if role_results_dir is not None else (REPO_ROOT / "scripts" / "results")

    lines: List[str] = [f"# MedScribe Evaluation Summary (split={split})", ""]

    # 1. Verifier Baseline, v1, Current, and LLM Judge
    for label, stem in (
        ("Verifier Baseline", "verifier_baseline"),
        ("Verifier v1", "verifier_v1"),
        ("Verifier Current", "verifier_current"),
        ("LLM Judge", "llm_judge"),
    ):
        _append_verifier_block(lines, label, _load_split_json(res_dir, stem, split))

    # 2. Extraction
    ext = _load_split_json(res_dir, "extraction", split)
    if not ext:
        lines.append("- Extraction: not run yet")
    else:
        ov = ext.get("overall", {})
        lov = ext.get("lenient_overall", {})
        s_p = ov.get("precision")
        s_r = ov.get("recall")
        s_f1 = ov.get("f1")
        l_f1 = lov.get("f1")
        p_str = _fmt_rate_ci(ov.get("tp"), (ov.get("tp", 0) + ov.get("fp", 0)) if "tp" in ov else None, s_p)
        r_str = _fmt_rate_ci(ov.get("tp"), (ov.get("tp", 0) + ov.get("fn", 0)) if "tp" in ov else None, s_r)
        s_f1_str = f"{s_f1:.3f}" if isinstance(s_f1, (int, float)) else "n/a"
        l_f1_str = f"{l_f1:.3f}" if isinstance(l_f1, (int, float)) else "n/a"
        lines.append(
            f"- Extraction (n={ext.get('completed_samples', 0)}): "
            f"strict_P={p_str}, strict_R={r_str}, strict_F1={s_f1_str}, "
            f"lenient_F1={l_f1_str} | "
            f"tokens={_fmt_tokens(ext)} | {_fmt_meta(ext)}"
        )

    # 3. Hinglish detection
    hing = _load_json(res_dir / "hinglish_detection.json")
    if not hing:
        lines.append("- Hinglish Detection: not run yet")
    else:
        lines.append(f"- Hinglish Detection: tokens={_fmt_tokens(hing)} | {_fmt_meta(hing)}")
        for det_name in ("frozen", "current"):
            d = hing.get(det_name, {})
            fpr = _fmt_rate_ci(
                d.get("english_false_positives"),
                d.get("english_count"),
                d.get("english_false_positive_rate"),
                d.get("english_false_positive_ci"),
            )
            rec = _fmt_rate_ci(
                d.get("hinglish_true_positives"),
                d.get("hinglish_count"),
                d.get("hinglish_recall"),
                d.get("hinglish_recall_ci"),
            )
            lines.append(f"  - {det_name}: English_FPR={fpr}, Hinglish_Recall={rec}")

    # 4. Ablation
    abl = _load_split_json(res_dir, "ablation", split)
    if not abl:
        lines.append("- Ablation: not run yet")
    else:
        va = abl.get("variant_a_no_sentinel", {})
        vb = abl.get("variant_b_current", {})
        a_str = _fmt_rate_ci(va.get("overall_non_sentinel"), va.get("overall_total"), va.get("overall_non_sentinel_rate"))
        b_str = _fmt_rate_ci(vb.get("overall_non_sentinel"), vb.get("overall_total"), vb.get("overall_non_sentinel_rate"))
        lines.append(
            f"- Ablation (n={abl.get('completed_samples', 0)}): "
            f"VariantA_non_sentinel={a_str}, VariantB_non_sentinel={b_str} | "
            f"tokens={_fmt_tokens(abl)} | {_fmt_meta(abl)}"
        )

    # 5. Role labeling
    role = _find_latest_role_json(res_dir, r_dir, split)
    if not role:
        lines.append("- Role Labeling: not run yet")
    else:
        lines.append(f"- Role Labeling: tokens={_fmt_tokens(role)} | {_fmt_meta(role)}")
        for cfg_name in ("(1) Legacy Prompt (No Units)", "(4) New Prompt + Units + Pass 2"):
            m = role.get(cfg_name)
            if isinstance(m, dict):
                acc_str = _fmt_rate_ci(m.get("correct"), m.get("total"), m.get("accuracy"), m.get("accuracy_ci"))
                lines.append(f"  - {cfg_name}: accuracy={acc_str}")

    # 6. Diarization
    diar_files = sorted(res_dir.glob("diarization_*.json")) if res_dir.exists() else []
    if not diar_files:
        lines.append("- Diarization: not run yet")
    else:
        for df in diar_files:
            d = _load_json(df) or {}
            ov = d.get("overall", {})
            lines.append(
                f"- Diarization ({d.get('backend', df.stem)}): "
                f"files={d.get('file_count', 0)}, DER={ov.get('der')}, role_acc={ov.get('role_accuracy')} | "
                f"tokens={_fmt_tokens(d)} | {_fmt_meta(d)}"
            )

    # 7. External ACI-Bench (human notes verifier eval, offline transcript tier only)
    lines.append("- External ACI-Bench:")
    for label, fname in (
        ("Baseline", "external_aci_baseline.json"),
        ("v1", "external_aci_v1.json"),
        ("Current", "external_aci_current.json"),
    ):
        _append_verifier_block(
            lines,
            f"External ACI-Bench {label}",
            _load_json(res_dir / fname),
            prefix="  - ",
            show_sample_count=True,
        )

    text = "\n".join(lines) + "\n"
    out = output_path or (res_dir / f"summary_{split}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    return text


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Print and save compact evaluation summary.")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="dev")
    parser.add_argument("--results-dir", default=str(REPO_ROOT / "evaluation" / "results"))
    parser.add_argument("--role-results-dir", default=str(REPO_ROOT / "scripts" / "results"))
    args = parser.parse_args(argv)

    summary_text = generate_summary(
        split=args.split,
        results_dir=Path(args.results_dir),
        role_results_dir=Path(args.role_results_dir),
    )
    print(summary_text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
