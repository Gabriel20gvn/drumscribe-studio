"""Reproducible development benchmark; no network audio or library writes."""
import argparse
from collections import Counter
from fractions import Fraction
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import resource
import shutil
import tempfile
import time
import xml.etree.ElementTree as ET

import numpy as np
import soundfile as sf

SR = 44100
BPM = 120
DURATION = 300

def fixture(path):
    rng = np.random.default_rng(42)
    mix = np.zeros(SR * DURATION, dtype=np.float32)
    expected = []
    def hit(piece, position, signal):
        start = round(position * SR)
        stop = min(len(mix), start + len(signal))
        if stop > start:
            mix[start:stop] += signal[:stop-start]
            expected.append((piece, position))
    t = np.arange(round(.18 * SR)) / SR
    kick = .55 * np.sin(2*np.pi*(55*t+22*(1-np.exp(-18*t))/18))*np.exp(-24*t)
    for bar in range(150):
        base = bar * 2
        for beat in range(4):
            pos = base + beat * .5
            if beat in (0, 2) or (bar % 4 == 3 and beat == 3):
                hit("kick", pos, kick)
            if beat in (1, 3):
                hit("snare", pos, .19*rng.normal(0, 1, len(t))*np.exp(-32*t))
            for offset in (0, .25):
                n = round(.045 * SR)
                noise = rng.normal(0, 1, n)
                hit("hihat", pos+offset, .05*np.diff(noise, prepend=0)*np.exp(-np.arange(n)/SR*95))
        if bar % 8 == 0:
            tc = np.arange(round(.35 * SR))/SR
            noise = rng.normal(0, 1, len(tc))
            hit("crash", base, .08*np.diff(noise, prepend=0)*np.exp(-12*tc))
        if bar % 8 == 7:
            hit("tom", base+1.75, .24*np.sin(2*np.pi*115*t)*np.exp(-20*t))
        x = np.arange(2*SR)/SR
        mix[bar*2*SR:(bar+1)*2*SR] += .05*np.sin(2*np.pi*[110, 130.81, 146.83, 98][bar%4]*x)
    mix /= max(1, float(np.max(np.abs(mix))))
    sf.write(path, np.column_stack([mix,mix]), SR, subtype="PCM_16")
    return expected

def events_from_score(root, bpm, offset):
    mapping = {"P1-I37":"kick","P1-I39":"snare","P1-I43":"hihat","P1-I48":"tom","P1-I50":"crash"}
    # The research exporter uses 4/4; MusicXML durations are in declared divisions,
    # not necessarily sixteenth-note ticks. Keep positions exact for tuplets.
    events = []
    divisions = None
    measure_start = offset
    bar_bpm = bpm
    for measure in root.findall("./part/measure"):
        # The research exporter emits tempo changes at bar starts only.
        for sound in measure.findall("direction/sound"):
            if sound.get("tempo") is not None:
                bar_bpm = float(sound.get("tempo"))
                if not np.isfinite(bar_bpm) or bar_bpm <= 0:
                    raise ValueError("Invalid MusicXML tempo")
        cursor = last = Fraction(0)
        for node in measure:
            if node.tag == "attributes":
                value = node.findtext("divisions")
                if value is not None:
                    divisions = int(value)
                    if divisions <= 0:
                        raise ValueError("MusicXML divisions must be positive")
                continue
            if node.tag not in ("backup", "forward", "note"):
                continue
            if divisions is None:
                raise ValueError("Missing MusicXML divisions")
            if node.tag == "backup":
                cursor -= Fraction(int(node.findtext("duration")), divisions)
            elif node.tag == "forward":
                cursor += Fraction(int(node.findtext("duration")), divisions)
            elif node.tag == "note":
                chord = node.find("chord") is not None
                start = last if chord else cursor
                inst = node.find("instrument")
                if inst is not None and inst.get("id") in mapping:
                    events.append((mapping[inst.get("id")], measure_start+float(start)*60/bar_bpm))
                if not chord:
                    last = cursor
                    cursor += Fraction(int(node.findtext("duration")), divisions)
        measure_start += 240/bar_bpm
    return events

def compare(expected, actual, tolerance=.10):
    # One-to-one matching of each instrument, on absolute audio time.
    scores = {}
    for piece in ("kick","snare","hihat","tom","crash"):
        a = sorted(t for p,t in expected if p == piece)
        b = sorted(t for p,t in actual if p == piece)
        i = j = tp = 0
        while i < len(a) and j < len(b):
            delta = b[j]-a[i]
            if abs(delta) <= tolerance:
                tp += 1
                i += 1
                j += 1
            elif delta < 0:
                j += 1
            else:
                i += 1
        scores[piece] = {"expected":len(a),"detected":len(b),"matched":tp,
                         "precision":round(tp/len(b),3) if b else 0,
                         "recall":round(tp/len(a),3) if a else 0,
                         "f1":round(2*tp/(len(a)+len(b)),3) if a or b else 0}
    return scores

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", choices=["cpu","cuda"], required=True)
    parser.add_argument("--out", type=Path, default=Path("benchmark-results"))
    parser.add_argument("--preloaded", action="store_true", help="Experimental in-process model execution")
    args = parser.parse_args()
    if args.device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = ""
    os.environ.setdefault("OMP_NUM_THREADS","2")
    os.environ.setdefault("MKL_NUM_THREADS","2")
    import torch
    from processor import process_full_pipeline
    torch.set_num_threads(2)
    if torch.cuda.is_available() != (args.device == "cuda"):
        raise RuntimeError(f"Requested {args.device} not available")
    models = None
    model_load_seconds = None
    if args.preloaded:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent / "experiments" / "zerogpu"))
        from probe_models import load_models
        load_start = time.monotonic()
        models = load_models(args.device)
        model_load_seconds = round(time.monotonic() - load_start, 3)
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="drumscribe-benchmark-") as tmp:
        root = Path(tmp)
        source = root/"synthetic.wav"
        expected = fixture(source)
        checksum = hashlib.sha256(source.read_bytes()).hexdigest()
        job = root/"job"
        job.mkdir()
        stages = {}
        started = time.monotonic()
        def progress(pct, msg):
            stages[str(pct)] = round(time.monotonic()-started, 3)
            print(f"{stages[str(pct)]:.3f}s | {pct}% {msg}", flush=True)
        result = process_full_pipeline(
            url="", job_dir=str(job), uploaded_media_path=str(source),
            uploaded_media_name="synthetic.wav", demucs_model="htdemucs",
            whisper_model="small", language="pt", base_dir=None,
            github_token=None, progress_cb=progress, preloaded_models=models)
        elapsed = time.monotonic()-started
        for name in [result["musicxml"],result["midi"],result["zip"],*result["audio_mp3"].values()]:
            assert (job/name).stat().st_size > 0, name
        score = ET.parse(job/result["musicxml"]).getroot()
        assert score.tag == "score-partwise"
        assert len(score.findall("./part/measure")) > 0
        actual = events_from_score(score,result["bpm"],result["audio_offset_seconds"])
        assert actual, "No drum notes detected"
        boundaries = [("conversion","12","30"),("demucs_and_mp3","30","60"),
                      ("beat_and_adtof","60","75"),("whisper","75","86"),
                      ("score_export","86","91")]
        timings = {label:round(stages[b]-stages[a],3) for label,a,b in boundaries}
        timings["packaging"] = round(elapsed-stages["91"],3)
        report = {
            "fixture":"synthetic-v1-no-vocals","sha256":checksum,"audio_seconds":DURATION,
            "reference_bpm":BPM,"reference_measures":150,"device":args.device,
            "gpu":torch.cuda.get_device_name(0) if args.device=="cuda" else None,
            "torch_threads":torch.get_num_threads(),"logical_cpus":os.cpu_count(),
            "versions":{p:importlib.metadata.version(p) for p in
                ("torch","torchaudio","demucs","adtof-pytorch","openai-whisper","librosa","numpy","music21")},
            "pipeline_seconds":round(elapsed,3),"stage_seconds":timings,
            "architecture":"preloaded" if args.preloaded else "default",
            "model_load_seconds":model_load_seconds,
            "cold_total_seconds":round(elapsed+(model_load_seconds or 0),3),
            "audio_seconds_per_processing_second":round(DURATION/elapsed,3),
            "bpm":result["bpm"],"measures":result["measures"],
            "offset_seconds":result["audio_offset_seconds"],
            "expected_notes":len(expected),"detected_notes":len(actual),
            "note_matching_tolerance_seconds":.1,"synthetic_note_metrics":compare(expected,actual),
            "peak_rss_python_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1),
            "peak_rss_largest_child_mib":round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024,1),
            "limitations":"No singing or speech, no YouTube test. For preloaded architecture model load/download is reported separately; cold_total_seconds includes it. Dependency setup excluded. RSS values are separate process peaks on Linux, not total simultaneous memory. Synthetic note metrics do not establish real-song accuracy."
        }
        shutil.copyfile(job/result["musicxml"],args.out/"synthetic.musicxml")
        (args.out/"report.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
        print(json.dumps(report,indent=2),flush=True)
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"],"a",encoding="utf-8") as f:
                f.write("## Five-minute CPU benchmark\n\n")
                f.write(f"Pipeline: {elapsed:.2f} s for {DURATION} s of audio.\n\n")
                f.write("\x60\x60\x60json\n"+json.dumps(report,indent=2)+"\n\x60\x60\x60\n")

if __name__ == "__main__":
    main()
