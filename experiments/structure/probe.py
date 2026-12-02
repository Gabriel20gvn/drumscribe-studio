"""Noncommercial research probe: structure inference on original synthetic stems."""
import json
import math
import resource
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
from allin1_infer import analyze, StemsInput

SR = 44100
DURATION = 64


def make_stems(root):
    rng = np.random.default_rng(42)
    t = np.arange(SR * DURATION, dtype=np.float32) / SR
    beat = np.floor(t * 2).astype(np.int32)
    phase = t % .5
    section = (t // 16).astype(np.int32)
    kick = .45 * np.sin(2*np.pi*(55*phase + (1-np.exp(-25*phase)))) * np.exp(-28*phase)
    snare = .18 * rng.uniform(-1,1,len(t)) * np.exp(-32*phase) * (beat%2==1)
    hat = .04 * rng.uniform(-1,1,len(t)) * np.exp(-95*(t%.25))
    drums = (kick*(beat%2==0)+snare+hat)*np.take([.35,.65,1.,.3],section)
    bass = .09*np.sin(2*np.pi*110*t)*np.exp(-2*phase)*np.take([.3,1.,1.,.2],section)
    other = .06*(np.sin(2*np.pi*220*t)+np.sin(2*np.pi*330*t))*np.take([.8,.5,1.,.3],section)
    # Synthetic melody, not recorded speech or copyrighted song.
    vocals = .06*np.sin(2*np.pi*440*t)*np.exp(-3*phase)*np.take([0.,.65,1.,0.],section)
    for name,x in dict(drums=drums,bass=bass,other=other,vocals=vocals).items():
        sf.write(root/(name+".wav"),np.column_stack([x,x]),SR,subtype="PCM_16")


def to_bar_labels(segments, bpm, offset, measures):
    """Use existing score timing, not estimated Allin1 BPM. Max overlap wins."""
    if not math.isfinite(bpm) or bpm <= 0 or not math.isfinite(offset) or measures < 1:
        raise ValueError("Invalid score timing")
    span = 240 / bpm
    labels = []
    for i in range(measures):
        lo, hi = offset+i*span, offset+(i+1)*span
        overlaps = [(max(0.,min(hi,s["end"])-max(lo,s["start"])),s["label"]) for s in segments]
        best = max(overlaps,key=lambda x:x[0],default=(0.,"unknown"))
        labels.append({"measure":i+1,"label":best[1] if best[0]>0 else "unknown"})
    return labels


def main():
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    # Mapping sanity check independent of AI predictions, including nonzero offset.
    assert [x["label"] for x in to_bar_labels(
        [{"start":.24,"end":4.24,"label":"intro"},{"start":4.24,"end":8.24,"label":"chorus"}],
        120,.24,5)] == ["intro","intro","chorus","chorus","unknown"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        make_stems(root)
        inputs = StemsInput(**{key:str(root/(key+".wav")) for key in ("bass","drums","other","vocals")},identifier="synthetic")
        started = time.monotonic()
        result = analyze(stems_input=inputs, model="harmonix-all", device="cpu")
        elapsed = time.monotonic()-started
        segments = [{"start":float(s.start),"end":float(s.end),"label":str(s.label)} for s in result.segments]
        assert segments and all(math.isfinite(s["start"]) and math.isfinite(s["end"]) and
            0<=s["start"]<s["end"]<=DURATION+1 and s["label"] for s in segments)
        assert all(a["end"]<=b["start"]+.05 for a,b in zip(segments,segments[1:]))
        assert math.isfinite(float(result.bpm)) and float(result.bpm)>0
        bars = to_bar_labels(segments,120,.24,32)
        report = {"status":"passed","device":"cpu","torch":torch.__version__,"model":"harmonix-all",
          "audio_seconds":DURATION,"inference_seconds_including_model_load":round(elapsed,3),
          "peak_python_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1),
          "detected_bpm":float(result.bpm),"segments":segments,"score_bar_mapping":bars,
          "input":"four synthetic pre-separated WAV stems; no Demucs requested",
          "limitations":"Synthetic sections do not establish semantic accuracy. No production integration, GPU test, commercial use or weight redistribution."}
        out=Path("structure-test-results")
        out.mkdir(exist_ok=True)
        (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps(report,indent=2),flush=True)


if __name__=="__main__":
    main()
