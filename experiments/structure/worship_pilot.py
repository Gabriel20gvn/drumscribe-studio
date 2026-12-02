"""Research-only Portuguese worship probe. Public mode uses licensed CBS recordings.
Private mode requires a local manifest with explicit permission and optional human annotations.
No upload, publication, library modification or production integration.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from evaluate_real import metrics, canonical
from songformer_pilot import validated
from context_rules import revise

PUBLIC=[
    ("26B","https://salterio.com.br/salmos/26B/salmo_26B_cantado.mp3"),
    ("30B","https://salterio.com.br/salmos/30B/salmo_30B_cantado.mp3"),
    ("140B","https://salterio.com.br/salmos/140B/salmo_140B_cantado.mp3"),
]
LABELS={"intro","verse","chorus","bridge","instrumental","solo","break","outro","pre-chorus","post-chorus","unknown"}
MAX_BYTES=40*1024*1024

def checked_reference(raw,duration):
    if not isinstance(raw,list) or not 1<=len(raw)<=1000:
        raise ValueError("Reference must be a nonempty list of annotated sections")
    result=[];prev=0.
    for s in raw:
        a,b=float(s["start"]),float(s["end"]);label=s["label"]
        if not math.isfinite(a) or not math.isfinite(b) or a<0 or b<=a or b>duration+.1 or abs(a-prev)>.1 or label not in LABELS:
            raise ValueError("Reference must cover the exact recording in ordered, contiguous intervals")
        result.append((a,min(b,duration),label));prev=b
    if abs(prev-duration)>.1:raise ValueError("Reference does not cover recording duration")
    return result

def private_manifest(path):
    data=json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data,list) or not 1<=len(data)<=10:raise ValueError("Expected 1-10 local recordings")
    seen=set()
    for row in data:
        name=row["id"]
        if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,50}",name) or name in seen:
            raise ValueError("Invalid or duplicate local recording ID")
        seen.add(name)
        if row.get("authorized_for_research") is not True:raise ValueError("Explicit permission required")
        source=(path.parent/row["audio"]).resolve()
        if not source.is_file() or source.stat().st_size>MAX_BYTES or source.suffix.lower() not in {".wav",".mp3",".flac",".m4a",".ogg"}:
            raise ValueError("Missing or oversized local audio")
        yield name,source,row.get("reference")

def public_download(url,path):
    import requests
    with requests.get(url,stream=True,timeout=(20,60)) as r:
        r.raise_for_status()
        if not r.url.startswith("https://salterio.com.br/"):raise RuntimeError("Unexpected download host")
        total=0
        with path.open("wb") as out:
            for chunk in r.iter_content(1024*1024):
                total+=len(chunk)
                if total>MAX_BYTES:raise ValueError("Public audio exceeds limit")
                out.write(chunk)
        if total<1024:raise ValueError("Empty public audio")
    return path

def normalize(source,dest):
    import soundfile as sf
    # Decode only local media, cap decode at 601 seconds, then reject oversize.
    subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-protocol_whitelist","file,pipe",
        "-i",str(source),"-t","601","-vn","-ac","2","-ar","44100","-c:a","pcm_s16le",str(dest)],
        check=True,timeout=120)
    info=sf.info(dest)
    if not 8<=info.duration<=600:raise ValueError("Expected 8-600 seconds of audio")
    return info.duration

def run(args):
    import torch
    from demucs.pretrained import get_model
    from processor import separate_with_demucs
    from context_pilot import features
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
    report={"status":"running","mode":"public_psalm_probe" if args.public else "private_annotated",
      "attribution":"Comissão Brasileira de Salmodia, salterio.com.br, CC0 1.0 public material; All-in-One research-only weights.",
      "limitations":"Public examples have no verified time annotations, and instrumentation/recording style is unverified. No accuracy claim for public mode. Private references must be annotated independently before viewing predictions. No ADTOF modifications or new boundary detection.",
      "tracks":[]}
    def persist():(out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    persist()
    worker=Path(__file__).with_name("analyze_stems.py").resolve()
    with tempfile.TemporaryDirectory(prefix="worship-research-") as tmp:
        root=Path(tmp)
        if args.public:
            inputs=[(name,public_download(url,root/(name+".mp3")),None) for name,url in PUBLIC]
        else:inputs=list(private_manifest(args.manifest.resolve()))
        model=get_model("htdemucs").to("cpu").eval()
        for name,source,annotation in inputs:
            folder=root/name;folder.mkdir()
            wav=folder/"raw_audio.wav";duration=normalize(source,wav)
            digest=hashlib.sha256(source.read_bytes()).hexdigest()
            ref=checked_reference(annotation,duration) if annotation is not None else None
            started=time.monotonic()
            separate_with_demucs(str(wav),str(folder),model="htdemucs",preloaded=model)
            sep=time.monotonic()-started
            started=time.monotonic()
            subprocess.run([os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"],str(worker),"--job",str(folder),"--research-only"],
                           cwd=folder,check=True,timeout=480)
            elapsed=time.monotonic()-started
            raw=json.loads((folder/"structure-worker.json").read_text())
            pred=validated(raw["segments"],duration)
            started=time.monotonic()
            f,sim=features(folder,pred,[])
            vocal,changes=revise(pred,f,sim)
            context=time.monotonic()-started
            labels={}
            for a,b,label in pred:labels[label]=round(labels.get(label,0.)+b-a,3)
            row={"id":name,"sha256":digest,"audio_seconds":duration,"separation_seconds":round(sep,3),
                 "analysis_seconds":round(elapsed,3),"vocal_context_seconds":round(context,3),
                 "segment_count":len(pred),"predicted_label_seconds":labels,"changed_labels":len(changes),
                 "detected_bpm":raw["detected_bpm"],"accuracy_status":"unannotated" if ref is None else "evaluated"}
            if ref is not None:
                row["metrics"]={"baseline":metrics(ref,pred),"vocal_context":metrics(ref,vocal)}
            if not args.public:
                # Local report only, never a GitHub artifact: allows review against the same audio.
                row["predictions"]=pred
                row["context_predictions"]=vocal
            report["tracks"].append(row);persist()
            print(json.dumps({k:v for k,v in row.items() if k not in ("predictions","context_predictions")}),flush=True)
            shutil.rmtree(folder)
    report["status"]="completed"
    evaluated=[r for r in report["tracks"] if "metrics" in r]
    report["annotated_count"]=len(evaluated)
    if evaluated:
        report["mean_label_accuracy"]={mode:round(sum(r["metrics"][mode]["label_accuracy"] for r in evaluated)/len(evaluated),4) for mode in ("baseline","vocal_context")}
    persist()

def main():
    p=argparse.ArgumentParser()
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--public",action="store_true")
    mode.add_argument("--manifest",type=Path)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    if args.manifest and os.environ.get("GITHUB_ACTIONS")=="true":
        raise RuntimeError("Private audio must never run on public GitHub Actions")
    try:run(args)
    except Exception as exc:
        path=args.out/"report.json"
        if path.is_file():
            r=json.loads(path.read_text());r.update(status="failed",error_type=type(exc).__name__,error=str(exc)[:1000]);path.write_text(json.dumps(r,indent=2))
        raise
if __name__=="__main__":main()
