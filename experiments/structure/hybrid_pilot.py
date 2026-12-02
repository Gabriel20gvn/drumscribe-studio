"""Matched, noncommercial RWC fusion experiment. Local temp files only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
import sys
import time
import zipfile

from evaluate_real import AUDIO_URL,ANN_BASE,ANN_REV,TRACKS,MAX_MEMBER,RangeReader,reference,canonical,metrics
from songformer_pilot import HASHES,MODEL,REV,validated
from hybrid_rules import fuse

def write(path,obj):
    path.write_text(json.dumps(obj,indent=2),encoding="utf-8")

def prepare(root):
    import requests
    import soundfile as sf
    root.mkdir(exist_ok=True)
    with requests.Session() as session,zipfile.ZipFile(RangeReader(AUDIO_URL,session)) as archive:
        for track,duration in TRACKS.items():
            matches=[m for m in archive.infolist() if Path(m.filename).name.lower()==f"rwc_p{track}.wav"]
            if len(matches)!=1:raise RuntimeError("Unexpected archive member")
            member=matches[0]
            if member.file_size>MAX_MEMBER or member.compress_size>MAX_MEMBER:raise RuntimeError("Oversized audio")
            folder=root/track;folder.mkdir()
            source=folder/"raw_audio.wav"
            with archive.open(member) as src,source.open("wb") as dst:shutil.copyfileobj(src,dst,1024*1024)
            if hashlib.sha256(source.read_bytes()).hexdigest()!=HASHES[track] or abs(sf.info(source).duration-duration)>.1:
                raise RuntimeError("Audio differs from matched baseline")
            response=session.get(ANN_BASE+f"RM-P{track}.CHORUS.TXT",timeout=(20,60));response.raise_for_status()
            write(folder/"reference.json",reference(response.text,duration))
            print("Verified audio",track,flush=True)

def allinone(root):
    import torch
    from demucs.pretrained import get_model
    from processor import separate_with_demucs
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    worker=Path(__file__).with_name("analyze_stems.py").resolve()
    model=get_model("htdemucs").to("cpu").eval()
    for track,duration in TRACKS.items():
        folder=root/track
        started=time.monotonic()
        separate_with_demucs(str(folder/"raw_audio.wav"),str(folder),model="htdemucs",preloaded=model)
        separation=time.monotonic()-started
        started=time.monotonic()
        subprocess.run([os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"],str(worker),"--job",str(folder),"--research-only"],
                       cwd=folder,check=True,timeout=300)
        elapsed=time.monotonic()-started
        raw=json.loads((folder/"structure-worker.json").read_text())
        segments=validated(raw["segments"],duration)
        write(folder/"allinone.json",{"segments":segments,"analysis_seconds":round(elapsed,3),
                                      "separation_seconds":round(separation,3)})
        # Raw audio is needed later; other intermediates can be discarded.
        for p in folder.iterdir():
            if p.name not in ("raw_audio.wav","reference.json","allinone.json"):
                if p.is_dir():shutil.rmtree(p)
                else:p.unlink()
        print("All-in-One prediction ready",track,round(elapsed,3),flush=True)

def songformer(root):
    import torch
    from huggingface_hub import snapshot_download
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    local=Path(snapshot_download(repo_id=MODEL,revision=REV,local_dir=str(root/"songformer-model"),
        allow_patterns=["*.py","*.json","model.safetensors","dataset/*","musicfm/*","postprocessing/*"],
        ignore_patterns=["*.pt","*.bin","*.pth","SongFormer.safetensors"],max_workers=2)).resolve()
    sys.path.insert(0,str(local))
    os.environ["SONGFORMER_LOCAL_DIR"]=str(local)
    os.chdir(local)
    from modeling_songformer import SongFormerModel
    model,loading=SongFormerModel.from_pretrained(str(local),use_safetensors=True,
        local_files_only=True,low_cpu_mem_usage=False,output_loading_info=True)
    if any(loading.get(k) for k in ("missing_keys","mismatched_keys","error_msgs")):
        raise RuntimeError("Checkpoint loading incomplete: "+str(loading)[:2000])
    model.to("cpu").eval()
    for track,duration in TRACKS.items():
        folder=root/track
        started=time.monotonic()
        with torch.inference_mode():
            segments=validated(model(str(folder/"raw_audio.wav")),duration)
        elapsed=time.monotonic()-started
        write(folder/"songformer.json",{"segments":segments,"analysis_seconds":round(elapsed,3),
            "peak_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1)})
        print("SongFormer prediction ready",track,round(elapsed,3),flush=True)

def compare(root,out):
    rows=[]
    for track,duration in TRACKS.items():
        folder=root/track
        ref=json.loads((folder/"reference.json").read_text())
        a=json.loads((folder/"allinone.json").read_text())
        b=json.loads((folder/"songformer.json").read_text())
        started=time.monotonic()
        combined=fuse(b["segments"],a["segments"])
        elapsed=time.monotonic()-started
        row={"track_id":"RWC_P"+track,"audio_seconds":duration,"sha256":HASHES[track],
             "metrics":{"allinone":metrics(ref,a["segments"]),"songformer":metrics(ref,b["segments"]),
                        "hybrid":metrics(ref,combined)},
             "allinone_analysis_seconds":a["analysis_seconds"],"separation_seconds":a["separation_seconds"],
             "songformer_analysis_seconds":b["analysis_seconds"],
             "hybrid_analysis_seconds":round(a["analysis_seconds"]+b["analysis_seconds"]+elapsed,3),
             "songformer_peak_rss_mib":b["peak_rss_mib"]}
        rows.append(row);print(json.dumps(row),flush=True)
    summary={}
    for mode in ("allinone","songformer","hybrid"):
        summary[mode]={"mean_label_accuracy":round(sum(r["metrics"][mode]["label_accuracy"] for r in rows)/len(rows),4),
            "mean_raw_boundary_f1_0_5s":round(sum(r["metrics"][mode]["boundaries_raw_0_5s"]["f1"] for r in rows)/len(rows),4),
            "mean_chorus_f1":round(sum(r["metrics"][mode]["chorus_duration"]["f1"] for r in rows)/len(rows),4)}
    report={"status":"completed","method":"Fixed SongFormer boundaries, majority-overlap All-in-One labels; unknown for uncovered time",
       "dataset":"RWC Popular 2.0 P001-P003","annotation_revision":ANN_REV,"songformer_revision":REV,"tracks":rows,"summary":summary,
       "attribution":"RWC Music Database (Goto et al., ISMIR 2002); AIST Annotation (Goto, ISMIR 2006); RWC Revisited (Balke et al., TISMIR 2026); SongFormer (Hao et al., arXiv:2510.02797). Noncommercial research only.",
       "limitations":"Same development tracks, not a held-out quality test. No real-world or commercial deployment approval. Hybrid timing adds the two inference times; excludes existing Demucs separation, model downloads and load. Models run sequentially, no simultaneous RSS measurement."}
    out.mkdir(exist_ok=True)
    write(out/"report.json",report)
    print(json.dumps(summary),flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("stage",choices=["prepare","allinone","songformer","compare"])
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--out",type=Path,default=Path("hybrid-results"))
    args=p.parse_args()
    root=args.root.resolve()
    if args.stage=="compare":compare(root,args.out.resolve())
    else:globals()[args.stage](root)

if __name__=="__main__":main()
