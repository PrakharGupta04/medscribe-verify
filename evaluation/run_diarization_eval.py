"""Diarization evaluation script: DER (10ms frame-level) and doctor/patient role accuracy."""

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
from backend.app.services.diarization_service import propose_diarization
from evaluation.common import estimate_tokens, get_run_metadata
from evaluation.metrics import compute_der, parse_rttm, role_accuracy

AUDIO_EXTS = (".wav", ".webm", ".mp3", ".m4a", ".ogg")


def _max_overlap_role(seg: Dict[str, Any], ref_turns: List[Dict[str, Any]], role_map: Dict[str, str]) -> str | None:
    s0, e0 = float(seg["start"]), float(seg["end"])
    best_ov = 0.0
    best_role = None
    for rt in ref_turns:
        ov = max(0.0, min(e0, rt["end"]) - max(s0, rt["start"]))
        if ov > best_ov:
            spk = rt["speaker"]
            mapped = role_map.get(spk, spk.lower())
            if mapped in {"doctor", "patient"}:
                best_ov = ov
                best_role = mapped
    return best_role


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate diarization DER and role accuracy on audio + RTTM pairs.")
    parser.add_argument(
        "--audio-dir",
        default=str(REPO_ROOT / "evaluation" / "data" / "audio"),
        help="Folder containing audio files and matching .rttm files.",
    )
    parser.add_argument(
        "--backend",
        choices=["text_llm", "pyannote"],
        default="text_llm",
        help="Diarization backend preference.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output JSON path (default: evaluation/results/diarization_<backend>.json).",
    )
    parser.add_argument(
        "--no-text-vote",
        action="store_true",
        help="For pyannote backend, skip the text_llm role vote (0 LLM calls).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print audio file count and estimated Groq LLM calls without running inference.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Required to confirm live evaluation runs.",
    )
    parser.add_argument(
        "--patient",
        action="store_true",
        help="Retry 429 rate limits up to 8 attempts with backoff.",
    )
    args = parser.parse_args()

    audio_dir = Path(args.audio_dir)
    if not audio_dir.exists() or not audio_dir.is_dir():
        print(f"Audio directory does not exist: {audio_dir}. Supply audio + matching .rttm files first.")
        if args.dry_run:
            print("Audio files: 0")
            print("Estimated Groq LLM API calls: 0")
        return 0

    pairs = []
    for p in sorted(audio_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
            rttm_path = p.with_suffix(".rttm")
            if rttm_path.exists():
                pairs.append((p, rttm_path))

    if not pairs:
        print(f"No matching audio + .rttm file pairs found in {audio_dir}. Nothing to evaluate.")
        if args.dry_run:
            print("Audio files: 0")
            print("Estimated Groq LLM API calls: 0")
        return 0

    llm_client.reset()
    estimated_calls = 0 if (args.backend == "pyannote" and args.no_text_vote) else len(pairs) * 2
    est_tokens = estimate_tokens(["x" * 2000 for _ in range(estimated_calls)], estimated_calls)
    print(f"Audio files: {len(pairs)}")
    print(f"Estimated Groq LLM API calls: {estimated_calls}")
    print(
        f"Estimated tokens: ~{est_tokens['total_tokens']} "
        f"(prompt~{est_tokens['prompt_tokens']}, completion~{est_tokens['completion_tokens']})"
    )

    if args.dry_run:
        print("Dry run complete (--dry-run). No live API calls were made.")
        return 0

    if not args.yes:
        print("Refusing live diarization evaluation run without --yes.")
        return 1

    per_file: List[Dict[str, Any]] = []
    all_gold_roles: List[str] = []
    all_pred_roles: List[str] = []

    orig_max_attempts = settings.LLM_MAX_ATTEMPTS
    settings.LLM_MAX_ATTEMPTS = 8 if args.patient else 1  # Single attempt by default; 8 with --patient
    stopped_429 = False
    try:
        for audio_path, rttm_path in pairs:
            ref_turns = parse_rttm(rttm_path)
            roles_file = audio_path.with_suffix(".roles.json")
            role_map: Dict[str, str] = {}
            if roles_file.exists():
                role_map = json.loads(roles_file.read_text(encoding="utf-8"))

            try:
                proposal = propose_diarization(
                    audio_path.read_bytes(),
                    filename=audio_path.name,
                    backend_preference=args.backend,
                )
            except Exception as exc:
                if "429" in str(exc):
                    print(f"[429] Rate limited on {audio_path.name}; stopping cleanly.")
                    stopped_429 = True
                    break
                raise

            hyp_turns = [
                {
                    "start": s.start,
                    "end": s.end,
                    "speaker": s.speaker_label,
                    "role": s.role,
                }
                for s in proposal.segments
            ]
            der_res = compute_der(ref_turns, hyp_turns)

            file_gold_roles: List[str] = []
            file_pred_roles: List[str] = []
            for h in hyp_turns:
                g_role = _max_overlap_role(h, ref_turns, role_map)
                if g_role is not None:
                    file_gold_roles.append(g_role)
                    file_pred_roles.append(h["role"])

            r_acc = role_accuracy(file_gold_roles, file_pred_roles) if file_gold_roles else None
            all_gold_roles.extend(file_gold_roles)
            all_pred_roles.extend(file_pred_roles)

            per_file.append({
                "file": audio_path.name,
                "method_used": proposal.method,
                "der": der_res,
                "role_accuracy": r_acc,
                "warnings": proposal.warnings,
            })
    finally:
        settings.LLM_MAX_ATTEMPTS = orig_max_attempts

    n = len(per_file)
    overall = {
        "miss": round(sum(f["der"]["miss"] for f in per_file) / n, 6) if n else 0.0,
        "false_alarm": round(sum(f["der"]["false_alarm"] for f in per_file) / n, 6) if n else 0.0,
        "confusion": round(sum(f["der"]["confusion"] for f in per_file) / n, 6) if n else 0.0,
        "der": round(sum(f["der"]["der"] for f in per_file) / n, 6) if n else 0.0,
        "role_accuracy": role_accuracy(all_gold_roles, all_pred_roles) if all_gold_roles else None,
    }

    token_usage = llm_client.snapshot()
    payload = {
        "backend": args.backend,
        "audio_dir": str(audio_dir),
        "file_count": n,
        "stopped_on_429": stopped_429,
        "per_file": per_file,
        "items": per_file,
        "overall": overall,
        "token_usage": token_usage,
        "metadata": get_run_metadata(model_id=settings.LLM_MODEL),
    }

    out = Path(args.output) if args.output else REPO_ROOT / "evaluation" / "results" / f"diarization_{args.backend}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Token usage: {token_usage}")
    print(f"Wrote diarization evaluation results to {out}")
    return 1 if stopped_429 else 0


if __name__ == "__main__":
    raise SystemExit(main())
