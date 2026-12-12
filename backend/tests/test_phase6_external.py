"""Tests for Phase 6A external data adapters using tiny hand-made fixtures."""

import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def test_aci_adapter_converts_tiny_fixture_and_maps_headings(tmp_path):
    from evaluation.external.aci_adapter import convert_aci_bench
    from evaluation.loader import load_transcripts

    aci_root = tmp_path / "aci-bench"
    jdir = aci_root / "data" / "challenge_data_json"
    jdir.mkdir(parents=True)

    sample_note = (
        "CHIEF COMPLAINT\n\n"
        "Cough for 3 days.\n\n"
        "HISTORY OF PRESENT ILLNESS\n\n"
        "Patient reports dry cough since Tuesday.\n\n"
        "PHYSICAL EXAM\n\n"
        "Lungs clear bilaterally.\n\n"
        "VITALS\n\n"
        "BP 120/78.\n\n"
        "RESULTS\n\n"
        "Chest X-ray normal.\n\n"
        "ASSESSMENT AND PLAN\n\n"
        "Viral bronchitis. Rest and fluids.\n"
    )
    sample_src = (
        "[doctor] hello , what brings you in ?\n"
        "[patient] i have had a cough for 3 days .\n"
        "still dry at night .\n"
        "[patient_guest] yes it keeps her awake .\n"
        "[doctor] let me listen to your lungs .\n"
    )

    (jdir / "train_full.json").write_text(
        json.dumps({"data": [{"src": sample_src, "tgt": sample_note, "file": "D2N001"}]}),
        encoding="utf-8",
    )
    # Minimal note with no objective section
    (jdir / "valid_full.json").write_text(
        json.dumps({
            "data": [{
                "src": "[doctor] how are you ?\n[patient] fever today .\n",
                "tgt": "CHIEF COMPLAINT\n\nFever.\n\nASSESSMENT\n\nViral syndrome.\n",
                "file": "D2N002",
            }]
        }),
        encoding="utf-8",
    )

    out_jsonl = tmp_path / "out" / "aci_bench.jsonl"
    stats = convert_aci_bench(aci_root, out_jsonl)

    assert stats["encounters_written"] == 2
    assert stats["no_subjective_count"] == 0
    assert stats["no_objective_count"] == 1

    loaded = load_transcripts(out_jsonl, split="test")
    assert len(loaded) == 2

    rec1 = loaded[0]
    assert rec1["id"].startswith("aci-")
    assert rec1["language"] == "en"
    assert rec1["split"] == "test"
    # Every turn preserved; [patient_guest] mapped to Patient: and untagged line kept
    tr_lines = rec1["transcript"].splitlines()
    assert len(tr_lines) == 5
    assert tr_lines[0].startswith("Doctor:")
    assert tr_lines[1].startswith("Patient:")
    assert tr_lines[2].startswith("Patient:")
    assert tr_lines[3].startswith("Patient:")
    assert tr_lines[4].startswith("Doctor:")

    for k in ("symptoms", "medications", "allergies", "negative_findings", "diagnoses", "plan"):
        assert rec1["gold"][k] == []

    assert "Cough for 3 days." in rec1["gold_soap"]["subjective"]
    assert "Patient reports dry cough since Tuesday." in rec1["gold_soap"]["subjective"]
    assert "Lungs clear bilaterally." in rec1["gold_soap"]["objective"]
    assert "BP 120/78." in rec1["gold_soap"]["objective"]
    assert "Chest X-ray normal." in rec1["gold_soap"]["objective"]
    assert "Viral bronchitis" not in rec1["gold_soap"]["subjective"]
    assert "Viral bronchitis" not in rec1["gold_soap"]["objective"]
    assert rec1["gold_soap"]["assessment"] == "Not explicitly documented."
    assert rec1["gold_soap"]["plan"] == "Not documented."

    rec2 = loaded[1]
    assert rec2["gold_soap"]["objective"] == "Not documented."


def test_verifier_eval_sections_filter_and_empty_extraction_metadata(tmp_path):
    from evaluation.run_verifier_eval import run_verifier_evaluation

    p = tmp_path / "ext_sample.jsonl"
    rec = {
        "id": "aci-test-001",
        "language": "en",
        "split": "test",
        "transcript": "Doctor: How are you?\nPatient: I have a mild fever today.\nDoctor: Lungs are clear.",
        "gold": {
            "symptoms": [],
            "medications": [],
            "allergies": [],
            "negative_findings": [],
            "diagnoses": [],
            "plan": [],
        },
        "gold_soap": {
            "subjective": "Patient reports mild fever today.",
            "objective": "Lungs clear.",
            "assessment": "Simulated unverified assessment claim.",
            "plan": "Simulated unverified plan claim.",
        },
    }
    p.write_text(json.dumps(rec) + "\n", encoding="utf-8")

    out_path = tmp_path / "ext_res.json"
    res = run_verifier_evaluation(
        data_path=p,
        variant="current",
        output_path=out_path,
        split="test",
        sections=["subjective", "objective"],
    )
    assert res["metadata"].get("extraction") == "none (transcript matching tier only)"
    assert set(res["by_error_type"].keys()) == {
        "fabricated_vital",
        "negation_flip",
        "medication_swap",
        "unrelated_sentence",
    }
    clean_sections = {it["section"] for it in res["items"] if it["error_type"] == "clean"}
    assert clean_sections.issubset({"subjective", "objective"})


def test_summary_includes_external_aci_bench_section(tmp_path):
    from evaluation.summary import generate_summary

    res_dir = tmp_path / "results"
    res_dir.mkdir()

    # When external ACI files are absent, section still renders with "not run yet"
    text_missing = generate_summary(split="dev", results_dir=res_dir, role_results_dir=tmp_path / "no_role")
    assert "External ACI-Bench" in text_missing
    assert "External ACI-Bench Baseline: not run yet" in text_missing or "not run yet" in text_missing.split("External ACI-Bench")[1]

    # With hand-made external_aci_baseline.json & external_aci_current.json
    (res_dir / "external_aci_baseline.json").write_text(
        json.dumps({
            "variant": "baseline",
            "split": "test",
            "sample_count": 2,
            "clean_claims_total": 10,
            "clean_claims_flagged": 2,
            "overall_false_positive_rate": 0.2,
            "overall_false_positive_ci": [0.06, 0.51],
            "by_error_type": {
                "fabricated_vital": {"total": 2, "detected": 2, "detection_rate": 1.0, "detection_ci": [0.34, 1.0]}
            },
            "metadata": {"date": "2026-12-12T00:00:00Z", "extraction": "none (transcript matching tier only)"},
        }),
        encoding="utf-8",
    )
    (res_dir / "external_aci_current.json").write_text(
        json.dumps({
            "variant": "current",
            "split": "test",
            "sample_count": 2,
            "clean_claims_total": 10,
            "clean_claims_flagged": 3,
            "overall_false_positive_rate": 0.3,
            "overall_false_positive_ci": [0.11, 0.60],
            "by_error_type": {
                "fabricated_vital": {"total": 2, "detected": 2, "detection_rate": 1.0, "detection_ci": [0.34, 1.0]}
            },
            "metadata": {"date": "2026-12-12T00:01:00Z", "extraction": "none (transcript matching tier only)"},
        }),
        encoding="utf-8",
    )

    text_present = generate_summary(split="dev", results_dir=res_dir, role_results_dir=tmp_path / "no_role")
    ext_part = text_present.split("External ACI-Bench:", 1)[1]
    assert "2/10" in ext_part
    assert "3/10" in ext_part
    assert "2/2" in ext_part


def test_primock_adapter_mixes_pcm16_wav_and_writes_rttm(tmp_path):
    import array
    import wave
    from evaluation.external.primock_adapter import convert_primock57
    from evaluation.metrics import parse_rttm

    pm_root = tmp_path / "primock57"
    aud_dir = pm_root / "audio"
    tr_dir = pm_root / "transcripts"
    aud_dir.mkdir(parents=True)
    tr_dir.mkdir(parents=True)

    def _write_pcm16(path: Path, samples: list[int], sr: int = 16000):
        with wave.open(str(path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(array.array("h", samples).tobytes())

    # Real consultation 01: slight length diff (0.5s doc, 0.4s pat)
    _write_pcm16(aud_dir / "day1_consultation01_doctor.wav", [1000] * 8000)
    _write_pcm16(aud_dir / "day1_consultation01_patient.wav", [500] * 6400)

    # LFS pointer consultation 06: should be skipped cleanly
    lfs_body = "version https://git-lfs.github.com/spec/v1\noid sha256:abc\nsize 1000\n"
    (aud_dir / "day1_consultation06_doctor.wav").write_text(lfs_body, encoding="utf-8")
    (aud_dir / "day1_consultation06_patient.wav").write_text(lfs_body, encoding="utf-8")

    doc_tg = (
        'File type = "ooTextFile"\nObject class = "TextGrid"\n\n'
        "xmin = 0 \nxmax = 0.5 \ntiers? <exists> \nsize = 1 \nitem []: \n"
        '    item [1]:\n        class = "IntervalTier" \n        name = "Doctor" \n'
        "        xmin = 0 \n        xmax = 0.5 \n        intervals: size = 3 \n"
        '        intervals [1]:\n            xmin = 0.0 \n            xmax = 0.1 \n            text = "" \n'
        '        intervals [2]:\n            xmin = 0.1 \n            xmax = 0.35 \n            text = "Hello there" \n'
        '        intervals [3]:\n            xmin = 0.35 \n            xmax = 0.5 \n            text = "<UNIN/>" \n'
    )
    pat_tg = (
        'File type = "ooTextFile"\nObject class = "TextGrid"\n\n'
        "xmin = 0 \nxmax = 0.4 \ntiers? <exists> \nsize = 1 \nitem []: \n"
        '    item [1]:\n        class = "IntervalTier" \n        name = "Patient" \n'
        "        xmin = 0 \n        xmax = 0.4 \n        intervals: size = 2 \n"
        '        intervals [1]:\n            xmin = 0.2 \n            xmax = 0.4 \n            text = "Hi doctor" \n'
        '        intervals [2]:\n            xmin = 0.4 \n            xmax = 0.45 \n            text = "<INAUDIBLE_SPEECH/>" \n'
    )
    (tr_dir / "day1_consultation01_doctor.TextGrid").write_text(doc_tg, encoding="utf-8")
    (tr_dir / "day1_consultation01_patient.TextGrid").write_text(pat_tg, encoding="utf-8")

    out_dir = tmp_path / "audio_out"
    res = convert_primock57(pm_root, out_dir, min_real_bytes=100)

    assert len(res["converted"]) == 1
    assert "day1_consultation06" in res["skipped_lfs"]
    item = res["converted"][0]
    assert item["id"] == "primock-day1-c01"
    assert (out_dir / "primock-day1-c01.wav").exists()
    assert (out_dir / "primock-day1-c01.rttm").exists()

    # Check mono 16kHz PCM16 length == max(8000, 6400) = 8000 frames (0.5s)
    with wave.open(str(out_dir / "primock-day1-c01.wav"), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 16000
        assert wf.getnframes() == 8000

    # RTTM skips empty / <UNIN/> / <INAUDIBLE_SPEECH/> and keeps overlap [0.1..0.35] & [0.2..0.4]
    turns = parse_rttm(out_dir / "primock-day1-c01.rttm")
    assert len(turns) == 2
    assert turns[0]["speaker"] == "doctor" and abs(turns[0]["start"] - 0.1) < 1e-3
    assert turns[1]["speaker"] == "patient" and abs(turns[1]["start"] - 0.2) < 1e-3


def test_der_with_doctor_patient_overlap_and_nonspeech():
    from evaluation.metrics import compute_der

    # Ref: doctor [0, 2) = 2.0s, patient [1, 2) = 1.0s (1.0s overlap), [2, 3) silence -> 3.0s total ref speech
    ref = [
        {"start": 0.0, "end": 2.0, "speaker": "doctor"},
        {"start": 1.0, "end": 2.0, "speaker": "patient"},
    ]
    # Single-speaker hypothesis covering [0, 2) plus 0.3s false alarm during [2.0, 2.3) silence
    hyp = [
        {"start": 0.0, "end": 2.3, "speaker": "SPEAKER_00"},
    ]
    res = compute_der(ref, hyp)
    # 1.0s overlap missed / 3.0s ref = 0.333333; 0.3s FA / 3.0s ref = 0.1; 0 confusion
    assert res["total_ref_seconds"] == 3.0
    assert abs(res["miss"] - round(1.0 / 3.0, 6)) < 1e-6
    assert abs(res["false_alarm"] - 0.1) < 1e-6
    assert res["confusion"] == 0.0
    assert abs(res["der"] - round((1.0 + 0.3) / 3.0, 6)) < 1e-6




