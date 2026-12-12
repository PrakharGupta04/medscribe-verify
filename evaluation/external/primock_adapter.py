"""Convert PriMock57 real audio pairs and TextGrid transcripts to mixed mono 16kHz WAV + RTTM."""

from __future__ import annotations

import argparse
import array
import json
import re
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.core.config import settings

DEFAULT_PRIMOCK_ROOT = REPO_ROOT / "external_data" / "primock57"
DEFAULT_OUT_DIR = REPO_ROOT / "evaluation" / "data" / "audio"

LFS_PREFIX = b"version https://git-lfs"
ANGLE_TAG_RE = re.compile(r"<[^>]+>")


def _format_primock_id(stem: str) -> str:
    m = re.match(r"^(day\d+)_consultation(\d+)$", stem)
    if m:
        return f"primock-{m.group(1)}-c{m.group(2)}"
    return f"primock-{stem.replace('_', '-')}"


def _is_real_audio(path: Path, min_real_bytes: int = 1024 * 1024) -> bool:
    if not path.exists() or not path.is_file():
        return False
    size = path.stat().st_size
    with path.open("rb") as fh:
        head = fh.read(64)
    if head.startswith(LFS_PREFIX):
        return False
    return size >= min_real_bytes


def parse_textgrid_intervals(path: Path, role: str) -> List[Tuple[float, float, str]]:
    """Parse Praat TextGrid IntervalTier utterances, skipping empty or non-speech-only items."""
    text = path.read_text(encoding="utf-8", errors="replace")
    intervals: List[Tuple[float, float, str]] = []

    curr_xmin: Optional[float] = None
    curr_xmax: Optional[float] = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("xmin ="):
            try:
                curr_xmin = float(line.split("=", 1)[1].strip())
            except ValueError:
                curr_xmin = None
        elif line.startswith("xmax ="):
            try:
                curr_xmax = float(line.split("=", 1)[1].strip())
            except ValueError:
                curr_xmax = None
        elif line.startswith("text ="):
            raw_val = line.split("=", 1)[1].strip()
            if len(raw_val) >= 2 and raw_val.startswith('"') and raw_val.endswith('"'):
                raw_val = raw_val[1:-1]
            cleaned = ANGLE_TAG_RE.sub("", raw_val).strip()
            if (
                cleaned
                and curr_xmin is not None
                and curr_xmax is not None
                and curr_xmax > curr_xmin
            ):
                intervals.append((curr_xmin, curr_xmax, role))
            curr_xmin = None
            curr_xmax = None

    return intervals


def _mix_wav_pair(doc_wav: Path, pat_wav: Path, out_wav: Path) -> Tuple[str, float]:
    """Mix doctor and patient WAV files into a single mono 16kHz PCM16 WAV."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(doc_wav), "rb") as dw, wave.open(str(pat_wav), "rb") as pw:
        d_params = (dw.getnchannels(), dw.getsampwidth(), dw.getframerate())
        p_params = (pw.getnchannels(), pw.getsampwidth(), pw.getframerate())
        if d_params == p_params == (1, 2, 16000):
            d_arr = array.array("h")
            d_arr.frombytes(dw.readframes(dw.getnframes()))
            p_arr = array.array("h")
            p_arr.frombytes(pw.readframes(pw.getnframes()))
            if sys.byteorder != "little":
                d_arr.byteswap()
                p_arr.byteswap()

            max_len = max(len(d_arr), len(p_arr))
            if len(d_arr) < max_len:
                d_arr.extend([0] * (max_len - len(d_arr)))
            if len(p_arr) < max_len:
                p_arr.extend([0] * (max_len - len(p_arr)))

            mixed = array.array("h")
            for a, b in zip(d_arr, p_arr):
                s = a + b
                if s > 32767:
                    s = 32767
                elif s < -32768:
                    s = -32768
                mixed.append(s)

            if sys.byteorder != "little":
                mixed.byteswap()
            with wave.open(str(out_wav), "wb") as ow:
                ow.setnchannels(1)
                ow.setsampwidth(2)
                ow.setframerate(16000)
                ow.writeframes(mixed.tobytes())
            return "stdlib wave PCM16 mixer", round(max_len / 16000.0, 3)

    # Fallback: use ffmpeg if channels/rates/widths differ
    cmd = [
        "ffmpeg", "-y",
        "-i", str(doc_wav),
        "-i", str(pat_wav),
        "-filter_complex", "amix=inputs=2:duration=longest:normalize=0",
        "-ac", "1",
        "-ar", "16000",
        "-sample_fmt", "s16",
        str(out_wav),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    with wave.open(str(out_wav), "rb") as ow:
        dur = round(ow.getnframes() / float(ow.getframerate()), 3)
    return "ffmpeg", dur


def convert_primock57(
    primock_root: Path | str = DEFAULT_PRIMOCK_ROOT,
    output_dir: Path | str = DEFAULT_OUT_DIR,
    *,
    min_real_bytes: int = 1024 * 1024,
) -> Dict[str, Any]:
    """Convert PriMock57 real doctor/patient audio pairs and transcripts into mixed WAV + RTTM."""
    root = Path(primock_root)
    aud_dir = root / "audio"
    tr_dir = root / "transcripts"
    out_dir = Path(output_dir)
    if not aud_dir.exists() or not tr_dir.exists():
        raise FileNotFoundError(f"Expected audio/ and transcripts/ under {root}")

    doc_files = sorted(aud_dir.glob("*_doctor.wav"))
    stems = [p.name[: -len("_doctor.wav")] for p in doc_files]

    converted: List[Dict[str, Any]] = []
    skipped_lfs: List[str] = []
    skipped_missing_pair: List[str] = []
    warnings: List[str] = []
    max_bytes = int(settings.DIARIZATION_MAX_AUDIO_MB) * 1024 * 1024

    for stem in stems:
        doc_wav = aud_dir / f"{stem}_doctor.wav"
        pat_wav = aud_dir / f"{stem}_patient.wav"
        doc_tg = tr_dir / f"{stem}_doctor.TextGrid"
        pat_tg = tr_dir / f"{stem}_patient.TextGrid"

        if not pat_wav.exists():
            skipped_missing_pair.append(stem)
            continue

        if not (_is_real_audio(doc_wav, min_real_bytes) and _is_real_audio(pat_wav, min_real_bytes)):
            skipped_lfs.append(stem)
            continue

        if not doc_tg.exists() or not pat_tg.exists():
            skipped_missing_pair.append(stem)
            continue

        out_id = _format_primock_id(stem)
        out_wav = out_dir / f"{out_id}.wav"
        out_rttm = out_dir / f"{out_id}.rttm"

        mixer_used, duration_s = _mix_wav_pair(doc_wav, pat_wav, out_wav)
        size_bytes = out_wav.stat().st_size
        exceeds_limit = size_bytes > max_bytes
        if exceeds_limit:
            msg = (
                f"WARNING: {out_wav.name} is {size_bytes / (1024 * 1024):.2f} MB, "
                f"exceeding DIARIZATION_MAX_AUDIO_MB ({settings.DIARIZATION_MAX_AUDIO_MB} MB)."
            )
            warnings.append(msg)
            print(msg)

        turns = (
            parse_textgrid_intervals(doc_tg, "doctor")
            + parse_textgrid_intervals(pat_tg, "patient")
        )
        turns.sort(key=lambda t: (t[0], t[1], t[2]))
        rttm_lines = [
            f"SPEAKER {out_id} 1 {s:.3f} {max(0.001, e - s):.3f} <NA> <NA> {r} <NA> <NA>"
            for s, e, r in turns
        ]
        out_rttm.write_text("\n".join(rttm_lines) + ("\n" if rttm_lines else ""), encoding="utf-8")

        converted.append({
            "id": out_id,
            "source_stem": stem,
            "mixer": mixer_used,
            "duration_seconds": duration_s,
            "size_bytes": size_bytes,
            "size_mb": round(size_bytes / (1024 * 1024), 2),
            "exceeds_upload_limit": exceeds_limit,
            "rttm_turns": len(rttm_lines),
        })

    return {
        "converted": converted,
        "skipped_lfs": skipped_lfs,
        "skipped_lfs_count": len(skipped_lfs),
        "skipped_missing_pair": skipped_missing_pair,
        "warnings": warnings,
        "output_dir": str(out_dir),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Convert real PriMock57 audio+TextGrid pairs to WAV+RTTM.")
    parser.add_argument("--primock-root", default=str(DEFAULT_PRIMOCK_ROOT))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUT_DIR))
    args = parser.parse_args(argv)

    stats = convert_primock57(args.primock_root, args.output_dir)
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
