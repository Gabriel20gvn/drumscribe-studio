"""Opt-in research adapter for the existing pipeline. No main app or library writes."""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import time
from .library_store import timing_from_score, StoreError

COLORS={"intro":"#2563eb","verse":"#15803d","prechorus":"#0e7490","chorus":"#b45309","bridge":"#7e22ce",
        "instrumental":"#c2410c","solo":"#c2410c","outro":"#b91c1c","break":"#475569","unknown":"#64748b"}

def make_record(raw,score,timing):
    score_bytes=Path(score).read_bytes()
    timing=timing_from_score(score_bytes,timing)
    segments=raw["segments"]
    bpm,offset,n=timing["bpm"],timing["offset"],timing["measures"]
    if not math.isfinite(bpm) or bpm<=0 or not math.isfinite(offset) or offset<0 or not 1<=n<=10000:
        raise ValueError("Invalid score timing")
    if not isinstance(segments,list) or not 1<=len(segments)<=10000:
        raise ValueError("Invalid segments")
    cleaned=[]
    previous=0
    for i,s in enumerate(segments,1):
        a,b=s["start"],s["end"]
        if not math.isfinite(a) or not math.isfinite(b) or a<previous-1e-6 or a<0 or b<=a or b>raw["audio_seconds"]+1:
            raise ValueError("Invalid segment timing")
        key=re.sub(r"[\s_-]","",str(s["label"]).lower())
        if key not in COLORS:
            key="unknown"
        cleaned.append((a,b,key,i))
        previous=b
    bars=[]
    span=240/bpm
    starts=[offset+i*span for i in range(n+1)]
    if "measureBpms" in timing:
        starts=[offset]
        for tempo in timing["measureBpms"]:
            starts.append(starts[-1]+240/tempo)
    first=0
    for i in range(n):
        lo,hi=starts[i:i+2]
        while first<len(cleaned) and cleaned[first][1]<=lo:
            first+=1
        best=None
        overlap=0
        for a,b,label,sid in cleaned[first:]:
            if a>=hi:
                break
            amount=min(hi,b)-max(lo,a)
            if amount>overlap+1e-9:
                best=(label,sid)
                overlap=amount
        bars.append({"measure":i+1,"label":best[0] if best else "unknown",
          "segmentId":best[1] if best else None,"source":"suggestion" if best else "unclassified"})
    return {"version":2,"fingerprint":hashlib.sha256(score_bytes).hexdigest(),
            "timing":timing,"bars":bars,"palette":dict(COLORS),"enabled":True}

def add_sections(result,job,worker_python,*,research_only=False,timeout=240):
    """Returns status separately. Never changes score, MIDI, audio, ZIP or library."""
    if not research_only:
        return {"status":"disabled"}
    job=Path(job).resolve()
    out=job/"drumscribe-sections.json"
    raw=job/"structure-worker.json"
    start=time.monotonic()
    try:
        if result.get("library_id") or result.get("cloud_synced"):
            raise ValueError("Research adapter cannot publish to library")
        if not all((job/(k+".wav")).is_file() for k in ("bass","drums","other","vocals")):
            raise ValueError("Missing separated stems")
        out.unlink(missing_ok=True)
        raw.unlink(missing_ok=True)
        worker=Path(__file__).with_name("analyze_stems.py")
        env={**os.environ,"CUDA_VISIBLE_DEVICES":"","OMP_NUM_THREADS":"2","MKL_NUM_THREADS":"2"}
        subprocess.run([str(worker_python),str(worker),"--job",str(job),"--research-only"],
                       cwd=job,env=env,check=True,timeout=timeout)
        if raw.stat().st_size>1024*1024:
            raise ValueError("Report too large")
        data=json.loads(raw.read_text(encoding="utf-8"))
        timing={"bpm":result["bpm"],"offset":result["audio_offset_seconds"],"measures":result["measures"]}
        record=make_record(data,job/result["musicxml"],timing)
        temp=out.with_suffix(".tmp")
        temp.write_text(json.dumps(record,ensure_ascii=False),encoding="utf-8")
        temp.replace(out)
        return {"status":"passed","record_file":out.name,"elapsed_seconds":round(time.monotonic()-start,3),
                "model_report":data,"mapped_bars":len(record["bars"])}
    except (OSError,ValueError,TypeError,KeyError,StoreError,subprocess.SubprocessError) as exc:
        # Preserve generated music even if inference or model availability fails.
        return {"status":"unavailable","error_type":type(exc).__name__,"elapsed_seconds":round(time.monotonic()-start,3)}
