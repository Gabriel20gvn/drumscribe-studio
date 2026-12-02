"""Pilot: RWC Popular music, research only. Never publish audio or reference annotations."""
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

AUDIO_URL="https://zenodo.org/records/18656623/files/RWC-P.zip?download=1"
ANN_REV="994499597853664890b517711f97df9f47c0358a"
ANN_BASE=f"https://raw.githubusercontent.com/rwc-music/rwc-annotations-archive/{ANN_REV}/AIST_RWC-MDB-P-2001_CHORUS/"
TRACKS={"001":207.16829931972788,"002":220.66913832199543,"003":193.32548752834467}
MAX_MEMBER=60*1024*1024

class RangeReader(io.RawIOBase):
    """Bounded block cache reduces HTTP requests; never download the entire archive."""
    BLOCK=16*1024*1024
    MAX_TRANSFER=256*1024*1024
    def __init__(self,url,session):
        self.url=url;self.session=session;self.pos=0
        self.cache_start=-1;self.cache=b"";self.transferred=0
        self.size=None
        self._fetch(0,0)
    def readable(self):return True
    def seekable(self):return True
    def tell(self):return self.pos
    def seek(self,n,whence=0):
        self.pos=(0 if whence==0 else self.pos if whence==1 else self.size)+n
        if self.pos<0:raise ValueError("Negative offset")
        return self.pos
    def _fetch(self,start,end):
        n=end-start+1
        if self.transferred+n>self.MAX_TRANSFER:
            raise RuntimeError("Research download transfer limit reached")
        for attempt in range(3):
            self.transferred+=n
            if self.transferred>self.MAX_TRANSFER:
                raise RuntimeError("Research download transfer limit reached")
            retry=None
            with self.session.get(self.url,headers={"Range":f"bytes={start}-{end}","Accept-Encoding":"identity"},
                                  stream=True,timeout=(20,120)) as r:
                cr=r.headers.get("Content-Range","")
                if r.status_code==206:
                    match=re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",cr)
                    if not match or int(match[1])!=start or int(match[2])!=end or (self.size is not None and int(match[3])!=self.size):
                        raise RuntimeError(f"Invalid HTTP 206 Content-Range: {cr!r}; requested {start}-{end}")
                    self.size=int(match[3])
                    data=r.raw.read(n+1)
                    if len(data)!=n:
                        raise IOError(f"Incomplete range: got {len(data)}, expected {n}")
                    return data
                if r.status_code in (429,503) and attempt<2:
                    header=r.headers.get("Retry-After","")
                    # Honor numeric server backoff; if unavailable or too long, stop rather than hammering.
                    if header.isdigit() and int(header)<=120:
                        retry=max(1,int(header))
                if retry is None:
                    raise RuntimeError(f"Archive HTTP {r.status_code}; Content-Range={cr!r}; requested {start}-{end}; Retry-After={r.headers.get('Retry-After','')!r}")
            print(f"Archive server requested retry in {retry}s",flush=True)
            time.sleep(retry)
        raise RuntimeError("Archive retry limit reached")
    def read(self,n=-1):
        n=min(self.size-self.pos,n if n>=0 else self.size-self.pos)
        if n<=0:return b""
        if n>MAX_MEMBER:raise RuntimeError("Oversized archive read")
        chunks=[]
        while n:
            if not self.cache_start<=self.pos<self.cache_start+len(self.cache):
                start=(self.pos//self.BLOCK)*self.BLOCK
                end=min(self.size,start+self.BLOCK)-1
                self.cache=self._fetch(start,end)
                self.cache_start=start
                print(f"Archive block {start}-{end}; requested {self.transferred} bytes total",flush=True)
            offset=self.pos-self.cache_start
            part=self.cache[offset:offset+n]
            chunks.append(part)
            self.pos+=len(part);n-=len(part)
        return b"".join(chunks)

def canonical(label):
    s=label.strip().lower().replace("_","-")
    first=s.split()[0] if s else ""
    if first in ("ending","end","outro"):return "outro" if first!="end" else "unknown"
    if first in ("inst","instrumental"):return "instrumental"
    if first in ("intro","verse","chorus","bridge","solo","break","pre-chorus","post-chorus"):return first
    return "unknown"

def reference(text,duration):
    out=[]
    for line in text.splitlines():
        if not line.strip():continue
        m=re.match(r'^\s*(\d+)\s+(\d+)\s+"([^"]+)"',line)
        if not m:raise ValueError("Unexpected annotation format")
        a,b=int(m[1])/100,int(m[2])/100
        if not 0<=a<b<=duration+.1 or (out and abs(out[-1][1]-a)>.03):
            raise ValueError("Reference timing incompatible")
        out.append((a,min(b,duration),canonical(m[3])))
    if not out or abs(out[-1][1]-duration)>1:raise ValueError("Reference/audio duration mismatch")
    return out

def collapse(items):
    result=[]
    for a,b,label in items:
        if result and result[-1][2]==label and abs(result[-1][1]-a)<.05:
            result[-1]=(result[-1][0],b,label)
        else:result.append((a,b,label))
    return result

def f1(tp,p,r):
    return {"precision":round(tp/p,4) if p else 0.,"recall":round(tp/r,4) if r else 0.,"f1":round(2*tp/(p+r),4) if p+r else 0.}

def boundary_metrics(ref,pred,tolerance):
    # Greedy ordered one-to-one matching of interior boundaries.
    lo,hi=ref[0][0],ref[-1][1]
    a=[s[0] for s in ref[1:] if lo<s[0]<hi]
    b=[s[0] for s in pred[1:] if lo<s[0]<hi]
    i=j=tp=0
    while i<len(a) and j<len(b):
        if abs(a[i]-b[j])<=tolerance:
            tp+=1;i+=1;j+=1
        elif a[i]<b[j]:i+=1
        else:j+=1
    return {**f1(tp,len(b),len(a)),"matched":tp,"reference_count":len(a),"predicted_count":len(b)}

def metrics(ref,pred):
    # Reference time is denominator; uncovered prediction time counts as error.
    total=sum(b-a for a,b,_ in ref)
    correct=0.;shared=0.;shared_correct=0.;confusion={}
    supported={"intro","verse","chorus","bridge","instrumental","solo","break","outro"}
    for a,b,label in ref:
        if label in supported:shared+=b-a
        covered=0.
        for c,d,p in pred:
            overlap=max(0.,min(b,d)-max(a,c))
            if overlap:
                covered+=overlap
                confusion[(label,p)]=confusion.get((label,p),0.)+overlap
                if label==p:
                    correct+=overlap
                    if label in supported:shared_correct+=overlap
        if b-a>covered:confusion[(label,"uncovered")]=confusion.get((label,"uncovered"),0.)+b-a-covered
    chorus_true=sum(v for (r,p),v in confusion.items() if r=="chorus")
    chorus_pred=sum(v for (r,p),v in confusion.items() if p=="chorus")
    chorus_tp=confusion.get(("chorus","chorus"),0.)
    return {"label_accuracy":round(correct/total,4),"shared_label_accuracy":round(shared_correct/shared,4) if shared else None,
            "shared_label_coverage":round(shared/total,4),"chorus_duration":f1(chorus_tp,chorus_pred,chorus_true),
            "boundaries_raw_0_5s":boundary_metrics(ref,pred,.5),"boundaries_raw_3s":boundary_metrics(ref,pred,3),
            "boundaries_collapsed_0_5s":boundary_metrics(collapse(ref),collapse(pred),.5),
            "boundaries_collapsed_3s":boundary_metrics(collapse(ref),collapse(pred),3),
            "confusion_seconds":{f"{r}->{p}":round(v,2) for (r,p),v in sorted(confusion.items())}}

def main():
    import requests
    import soundfile as sf
    import torch
    from demucs.pretrained import get_model
    from processor import separate_with_demucs
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    # Metric self-test; independent of downloaded files.
    sample=[(0.,4.,"intro"),(4.,8.,"chorus")]
    assert metrics(sample,sample)["label_accuracy"]==1 and metrics(sample,sample)["boundaries_raw_0_5s"]["f1"]==1
    assert metrics(sample,[(0.,8.,"intro")])["label_accuracy"]==.5
    report={"status":"running","dataset":"RWC Popular 2.0, first three tracks (fixed before inference)",
      "audio_source":AUDIO_URL,"annotation_revision":ANN_REV,
      "attribution":"RWC Music Database (Goto et al., ISMIR 2002); AIST Annotation (Goto, ISMIR 2006); RWC Revisited (Balke et al., TISMIR 2026). Research only, CC BY-NC 4.0 audio. No redistribution.",
      "model":"harmonix-all","device":"cpu","tracks":[]}
    out=Path("real-structure-results");out.mkdir(exist_ok=True)
    def persist(): (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    persist()
    worker=Path(__file__).with_name("analyze_stems.py").resolve()
    with tempfile.TemporaryDirectory(prefix="rwc-pilot-") as tmp, requests.Session() as session:
        root=Path(tmp)
        with zipfile.ZipFile(RangeReader(AUDIO_URL,session)) as archive:
            for track,expected_duration in TRACKS.items():
                matches=[m for m in archive.infolist() if Path(m.filename).name.lower()==f"rwc_p{track}.wav"]
                if len(matches)!=1:raise RuntimeError("Unexpected archive filenames for "+track)
                member=matches[0]
                if member.file_size>MAX_MEMBER or member.compress_size>MAX_MEMBER:raise RuntimeError("Track exceeds research limit")
                folder=root/track;folder.mkdir()
                print(f"Downloading RWC_P{track}: {member.file_size} uncompressed bytes",flush=True)
                with archive.open(member) as src,(folder/"raw_audio.wav").open("wb") as dst:
                    shutil.copyfileobj(src,dst,1024*1024)
                info=sf.info(folder/"raw_audio.wav")
                if abs(info.duration-expected_duration)>.1:raise RuntimeError("RWC duration mismatch")
                resp=session.get(ANN_BASE+f"RM-P{track}.CHORUS.TXT",timeout=(20,60));resp.raise_for_status()
                ref=reference(resp.text,info.duration)
                (folder/"reference.json").write_text(json.dumps(ref))
        model=get_model("htdemucs").to("cpu").eval()
        for track in TRACKS:
            folder=root/track
            source=folder/"raw_audio.wav"
            ref=json.loads((folder/"reference.json").read_text())
            started=time.monotonic()
            separate_with_demucs(str(source),str(folder),model="htdemucs",preloaded=model)
            sep=time.monotonic()-started
            started=time.monotonic()
            subprocess.run([os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"],str(worker),"--job",str(folder),"--research-only"],
                           cwd=folder,check=True,timeout=300,env={**os.environ,"CUDA_VISIBLE_DEVICES":"","OMP_NUM_THREADS":"2","MKL_NUM_THREADS":"2"})
            elapsed=time.monotonic()-started
            raw=json.loads((folder/"structure-worker.json").read_text())
            pred=[(s["start"],s["end"],canonical(s["label"])) for s in raw["segments"]]
            row={"track_id":"RWC_P"+track,"audio_seconds":raw["audio_seconds"],"separation_seconds":round(sep,3),
                 "analysis_seconds":round(elapsed,3),"sha256":hashlib.sha256(source.read_bytes()).hexdigest(),
                 "metrics":metrics(ref,pred)}
            report["tracks"].append(row);persist()
            print(json.dumps(row),flush=True)
    report["status"]="passed"
    report["mean_label_accuracy"]=round(sum(t["metrics"]["label_accuracy"] for t in report["tracks"])/len(TRACKS),4)
    report["mean_raw_boundary_f1_0_5s"]=round(sum(t["metrics"]["boundaries_raw_0_5s"]["f1"] for t in report["tracks"])/len(TRACKS),4)
    report["limitations"]="Three Japanese pop tracks; no worship-specific evaluation, no proof of training-set independence. Reference subtypes collapsed for labels; unsupported pre/post-chorus counted as misses in strict accuracy. Boundary endpoints excluded. Technical completion is not a quality pass."
    persist()
    print(json.dumps(report,indent=2),flush=True)

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        report_path=Path("real-structure-results/report.json")
        if report_path.is_file():
            report=json.loads(report_path.read_text())
            report["status"]="failed"
            report["error_type"]=type(exc).__name__
            report["error"]=str(exc)
            report_path.write_text(json.dumps(report,indent=2),encoding="utf-8")
        raise
