"""Development experiment on previously unused RWC P004-P006. Research only."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
import numpy as np
from evaluate_real import AUDIO_URL,ANN_BASE,ANN_REV,MAX_MEMBER,RangeReader,reference,metrics
from songformer_pilot import validated
from pattern_rules import group_patterns,consensus,partition_metrics

TRACKS={"004":240.46739229024945,"005":226.0788662131519,"006":204.5380498866213}

def features(folder,segments):
    import librosa
    import soundfile as sf
    sr=22050;hop=512
    stems={}
    for k in ("bass","other","vocals","drums"):
        y,rate=sf.read(folder/(k+".wav"),dtype="float32",always_2d=True)
        stems[k]=librosa.resample(y.mean(axis=1),orig_sr=rate,target_sr=sr)
    harmonic=librosa.feature.chroma_stft(y=stems["bass"]+stems["other"]+.5*stems["vocals"],sr=sr,n_fft=4096,hop_length=hop)
    mel=librosa.feature.melspectrogram(y=stems["drums"],sr=sr,n_fft=2048,hop_length=hop,n_mels=24)
    # Spectral flux across six groups of four mel bands, preserving percussion changes.
    flux=np.maximum(0,np.diff(np.log1p(1000*mel),axis=1,prepend=np.log1p(1000*mel[:,:1])))
    rhythm=flux.reshape(6,4,-1).mean(axis=1)
    power={k:librosa.feature.rms(y=v,frame_length=2048,hop_length=hop)[0]**2 for k,v in stems.items()}
    n=min(harmonic.shape[1],rhythm.shape[1],*(len(v) for v in power.values()))
    total=sum(v[:n] for v in power.values());vocal=power["vocals"][:n]
    floor=max(float(np.quantile(vocal,.9))*.04,1e-9)
    active=(vocal>=floor)&(vocal/np.maximum(total,1e-12)>=.12)
    hs=[];rs=[];vs=[]
    def vector(x,lo,hi):
        return np.concatenate([b.mean(axis=1) if b.shape[1] else np.zeros(x.shape[0]) for b in np.array_split(x[:,lo:hi],24,axis=1)])
    for a,b,_ in segments:
        lo=max(0,min(n-1,int(a*sr/hop)));hi=min(n,max(lo+1,int(b*sr/hop)))
        hs.append(vector(harmonic,lo,hi));rs.append(vector(rhythm,lo,hi));vs.append(float(active[lo:hi].mean()))
    def sim(vectors):
        v=np.asarray(vectors);v/=np.maximum(np.linalg.norm(v,axis=1,keepdims=True),1e-12)
        return (v@v.T).tolist()
    return sim(hs),sim(rs),vs

def fine_reference(txt,duration):
    coarse=reference(txt,duration)
    labels=[]
    for line in txt.splitlines():
        if line.strip():
            m=re.match(r'^\s*\d+\s+\d+\s+"([^"]+)"',line)
            if not m:raise ValueError("Unexpected fine annotation")
            labels.append(m[1].strip().casefold())
    if len(labels)!=len(coarse):raise ValueError("Reference mismatch")
    return [(a,b,label) for (a,b,_),label in zip(coarse,labels)]

def main():
    import torch
    import requests
    import soundfile as sf
    from demucs.pretrained import get_model
    from processor import separate_with_demucs
    torch.set_num_threads(2);assert not torch.cuda.is_available()
    out=Path("pattern-results");out.mkdir(exist_ok=True)
    report={"status":"running","dataset":"RWC Popular 2.0 P004-P006, not previously evaluated by this project",
       "annotation_revision":ANN_REV,
       "method":"All-in-One boundaries; independent complete-link grouping by harmonic and percussion similarity, duration and vocal activity. Fixed threshold .85 harmonic/.70 rhythm, duration ratio .75, vocal difference .35. Conservative majority labels. No annotation access during prediction.",
       "attribution":"RWC Music Database (Goto et al., ISMIR 2002); AIST Annotation (Goto, ISMIR 2006); RWC Revisited (Balke et al., TISMIR 2026). Noncommercial research only.",
       "tracks":[]}
    def persist(): (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    persist()
    worker=Path(__file__).with_name("analyze_stems.py").resolve()
    with tempfile.TemporaryDirectory(prefix="pattern-research-") as tmp,requests.Session() as session:
        root=Path(tmp);model=get_model("htdemucs").to("cpu").eval()
        with zipfile.ZipFile(RangeReader(AUDIO_URL,session)) as archive:
            for track,duration in TRACKS.items():
                folder=root/track;folder.mkdir()
                matches=[m for m in archive.infolist() if Path(m.filename).name.lower()==f"rwc_p{track}.wav"]
                if len(matches)!=1:raise RuntimeError("Unexpected audio archive member")
                member=matches[0]
                if member.file_size>MAX_MEMBER or member.compress_size>MAX_MEMBER:raise RuntimeError("Oversized research audio")
                source=folder/"raw_audio.wav"
                with archive.open(member) as src,source.open("wb") as dst:shutil.copyfileobj(src,dst,1024*1024)
                if abs(sf.info(source).duration-duration)>.1:raise RuntimeError("Audio duration mismatch")
                digest=hashlib.sha256(source.read_bytes()).hexdigest()
                started=time.monotonic()
                separate_with_demucs(str(source),str(folder),model="htdemucs",preloaded=model)
                sep=time.monotonic()-started
                started=time.monotonic()
                subprocess.run([os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"],str(worker),"--job",str(folder),"--research-only"],cwd=folder,check=True,timeout=300)
                elapsed=time.monotonic()-started
                raw=json.loads((folder/"structure-worker.json").read_text());pred=validated(raw["segments"],duration)
                started=time.monotonic()
                h,r,v=features(folder,pred)
                ids=group_patterns(pred,h,r,v);new,changed=consensus(pred,ids)
                pattern_seconds=time.monotonic()-started
                groups=[(a,b,g) for (a,b,_),g in zip(pred,ids)]
                # Retrieve human annotations only after both predictions are complete.
                response=session.get(ANN_BASE+f"RM-P{track}.CHORUS.TXT",timeout=(20,60));response.raise_for_status()
                ref=reference(response.text,duration);fine=fine_reference(response.text,duration)
                row={"track_id":"RWC_P"+track,"sha256":digest,"audio_seconds":duration,
                    "separation_seconds":round(sep,3),"allinone_seconds":round(elapsed,3),"pattern_seconds":round(pattern_seconds,3),
                    "pattern_groups":len(set(ids)),"repeated_group_count":sum(ids.count(g)>1 for g in set(ids)),
                    "segment_count":len(ids),"label_changes":changed,
                    "classification":{"baseline":metrics(ref,pred),"consensus":metrics(ref,new)},
                    "partition":{"coarse_baseline":partition_metrics(ref,pred),"coarse_patterns":partition_metrics(ref,groups),
                                 "fine_baseline":partition_metrics(fine,pred),"fine_patterns":partition_metrics(fine,groups)}}
                report["tracks"].append(row);persist();print(json.dumps(row),flush=True)
                shutil.rmtree(folder)
    rows=report["tracks"]
    report["summary"]={"mean_label_accuracy":{k:round(sum(r["classification"][k]["label_accuracy"] for r in rows)/len(rows),4) for k in ("baseline","consensus")},
       "mean_chorus_f1":{k:round(sum(r["classification"][k]["chorus_duration"]["f1"] for r in rows)/len(rows),4) for k in ("baseline","consensus")},
       "mean_partition_f1":{k:round(sum(r["partition"][k]["f1"] for r in rows)/len(rows),4) for k in ("coarse_baseline","coarse_patterns","fine_baseline","fine_patterns")},
       "mean_pattern_seconds":round(sum(r["pattern_seconds"] for r in rows)/len(rows),3)}
    report["status"]="completed"
    report["limitations"]="Three newly evaluated Japanese pop songs, not proven absent from model training. Grouping retains All-in-One boundaries and uses coarse chord and percussion descriptors; it is not independent segmentation, melody transcription, or ADTOF note-level comparison. Pattern IDs have no semantic label. Pairwise F1 measured at 0.5-second sampling; fine labels retain reference subtypes, not transposition suffixes. No commercial approval, no audio or reference annotations exported."
    persist();print(json.dumps(report["summary"]),flush=True)

if __name__=="__main__":
    try:main()
    except Exception as exc:
        p=Path("pattern-results/report.json")
        if p.is_file():
            r=json.loads(p.read_text());r.update(status="failed",error_type=type(exc).__name__,error=str(exc)[:1000]);p.write_text(json.dumps(r,indent=2))
        raise
