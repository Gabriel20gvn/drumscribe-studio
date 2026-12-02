"""Isolated CPU inference worker. Research only; no commercial weight license assumed."""
import argparse
import json
import math
from pathlib import Path
import time

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--job",type=Path,required=True)
    p.add_argument("--research-only",action="store_true",required=True)
    args=p.parse_args()
    import soundfile as sf
    import torch
    from allin1_infer import analyze, StemsInput
    torch.set_num_threads(2)
    if torch.cuda.is_available():
        raise RuntimeError("CPU research worker must not allocate GPU")
    stems={k:str(args.job/(k+".wav")) for k in ("bass","drums","other","vocals")}
    infos=[sf.info(p) for p in stems.values()]
    if any(i.samplerate!=44100 or i.channels!=2 or i.frames!=infos[0].frames for i in infos):
        raise ValueError("Expected aligned 44.1 kHz stereo stems")
    duration=infos[0].duration
    if not 0<duration<=600:
        raise ValueError("Research audio length limit: 600 seconds")
    start=time.monotonic()
    result=analyze(stems_input=StemsInput(**stems,identifier="drumscribe-research"),model="harmonix-all",device="cpu")
    segments=[]
    end=0.
    for s in result.segments:
        a,b=float(s.start),float(s.end)
        if not math.isfinite(a) or not math.isfinite(b) or a<end-.000001 or b<=a or a<0 or b>duration+1:
            raise ValueError("Invalid model segment timing")
        segments.append({"start":a,"end":b,"label":str(s.label)})
        end=b
    if not segments or len(segments)>10000:
        raise ValueError("Invalid segment count")
    bpm=float(result.bpm)
    if not math.isfinite(bpm) or bpm<=0:
        raise ValueError("Invalid model BPM")
    (args.job/"structure-worker.json").write_text(json.dumps({"segments":segments,"detected_bpm":bpm,"audio_seconds":duration,
      "inference_seconds":round(time.monotonic()-start,3),"device":"cpu","model":"harmonix-all"}),encoding="utf-8")

if __name__=="__main__":
    main()
