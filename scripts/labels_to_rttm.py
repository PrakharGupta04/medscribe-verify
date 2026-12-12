"""Convert Audacity tab-separated label export to RTTM speaker turn format."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List, Optional

VALID_ROLES = {"doctor", "patient"}


def convert_labels_to_rttm(
    labels_path: Path | str,
    file_id: str,
    out_path: Path | str,
) -> List[str]:
    """Read Audacity labels (start<TAB>end<TAB>label) and write SPEAKER RTTM lines."""
    src = Path(labels_path)
    if not src.exists():
        raise FileNotFoundError(f"Labels file not found: {src}")

    clean_file_id = str(file_id).strip()
    if not clean_file_id or any(ch.isspace() for ch in clean_file_id):
        raise ValueError(f"Invalid file-id {file_id!r}; must be non-empty without whitespace.")

    rttm_lines: List[str] = []
    for line_no, raw_line in enumerate(src.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = raw_line.split("\t")
        if len(parts) < 3:
            raise ValueError(
                f"Line {line_no}: expected 3 tab-separated columns (start, end, label), got {len(parts)}."
            )
        try:
            start = float(parts[0].strip())
            end = float(parts[1].strip())
        except ValueError as exc:
            raise ValueError(f"Line {line_no}: invalid numeric timestamps ({parts[0]!r}, {parts[1]!r}).") from exc

        if start < 0:
            raise ValueError(f"Line {line_no}: start timestamp must be >= 0 (got {start}).")
        if end <= start:
            raise ValueError(
                f"Line {line_no}: end timestamp ({end}) must be strictly greater than start ({start})."
            )

        role = parts[2].strip().lower()
        if role not in VALID_ROLES:
            raise ValueError(
                f"Line {line_no}: invalid speaker label {parts[2].strip()!r}; expected 'doctor' or 'patient'."
            )

        duration = end - start
        rttm_lines.append(f"SPEAKER {clean_file_id} 1 {start:.3f} {duration:.3f} <NA> <NA> {role} <NA> <NA>")

    if not rttm_lines:
        raise ValueError(f"No valid label rows found in {src}")

    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text("\n".join(rttm_lines) + "\n", encoding="utf-8")
    return rttm_lines


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Convert Audacity tab-separated labels to RTTM.")
    parser.add_argument("--labels", required=True, help="Path to Audacity label export file.")
    parser.add_argument("--file-id", required=True, help="Recording identifier for RTTM column 2.")
    parser.add_argument("--out", required=True, help="Output .rttm file path.")
    args = parser.parse_args(argv)

    try:
        lines = convert_labels_to_rttm(args.labels, args.file_id, args.out)
    except (ValueError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(f"Wrote {len(lines)} RTTM turns to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
