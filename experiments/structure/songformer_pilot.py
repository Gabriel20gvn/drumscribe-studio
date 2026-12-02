"""CPU-only comparison of the official SongFormer checkpoint with the existing RWC pilot.
No uploads, production integration, or redistribution of model weights or audio.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import resource
import shutil
import sys
import tempfile
import time
import zipfile

from evaluate_real import AUDIO_URL, ANN_BASE, ANN_REV, TRACKS, MAX_MEMBER, RangeReader, reference, canonical, metrics

MODEL="ASLP-lab/SongFormer"
REV="d0690fda4b3f29f88b03018f37e86f44f3765bf2"
HASHES={
 "001":"59d9deb0eb2cc1b79dc78ea93ea385225a29779cba7fce5bcae369bff4c3ad99",
 "002":"fe852b1b33c7f619ed80a32a47f1a28ce0fc8b54d00f3dcbcef852c715862f0f",
 "003":"616975c69a27b48f6777d17c9528efb1995a7d15a488326460b290e8e3ae12b6",
}
BASELINE={"mean_label_accuracy":.5513,"mean_raw_boundary_f1_0_5s":.6247,
          "track_label_accuracy":[.5624,.609,.4826],"track_chorus_f1":[.6592,.7215,.7578],
          "track_analysis_seconds":[57.825,57.463,50.696],
          "source_run":46858360764}

def validated(raw,duration):
    if not isinstance(raw,list) or not 1<=len(raw)<=10000:
        raise ValueError("Unexpected SongFormer result")
    result=[]
    last=0.
    for s in raw:
        a,b=float(s["start"]),float(s["end"])
        label=s["label"]
        if not isinstance(label,str) or not label or not math.isfinite(a) or not math.isfinite(b) or a<0 or b<=a or a<last-1e-6 or b>duration+1:
            raise ValueError("Invalid segment timing or label")
        result.append((a,b,canonical(label)))
        last=b
    return result

def main():
    import numpy as np
    import requests
    import soundfile as sf
    import torch
    from huggingface_hub import snapshot_download
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    out=Path("songformer-results").resolve();out.mkdir(exist_ok=True)
    report={"status":"running","model":MODEL,"revision":REV,"device":"cpu","torch":torch.__version__,
            "dataset":"RWC Popular 2.0 P001-P003","annotation_revision":ANN_REV,
            "attribution":"RWC Music Database (Goto et al., ISMIR 2002); AIST Annotation (Goto, ISMIR 2006); RWC Revisited (Balke et al., TISMIR 2026); SongFormer (Hao et al., arXiv:2510.02797). Noncommercial research only.",
            "baseline":BASELINE,"tracks":[]}
    def persist(): (out/"report.json").write_text(json.dumps(report,indent=2))
    persist()
    with tempfile.TemporaryDirectory(prefix="songformer-research-") as tmp:
        root=Path(tmp)
        started=time.monotonic()
        local=Path(snapshot_download(repo_id=MODEL,revision=REV,local_dir=str(root/"model"),
            allow_patterns=["*.py","*.json","model.safetensors","dataset/*","musicfm/*","postprocessing/*"],
            ignore_patterns=["*.pt","*.bin","*.pth","SongFormer.safetensors"],max_workers=2)).resolve()
        assert (local/"model.safetensors").stat().st_size>2_000_000_000
        report["download_seconds"]=round(time.monotonic()-started,3);persist()
        sys.path.insert(0,str(local))
        os.environ["SONGFORMER_LOCAL_DIR"]=str(local)
        # Official implementation reads configuration files relative to working directory.
        os.chdir(local)
        from modeling_songformer import SongFormerModel
        started=time.monotonic()
        model,loading=SongFormerModel.from_pretrained(str(local),use_safetensors=True,
            local_files_only=True,low_cpu_mem_usage=False,output_loading_info=True)
        if any(loading.get(k) for k in ("missing_keys","mismatched_keys","error_msgs")):
            raise RuntimeError("Checkpoint loading incomplete: "+str(loading)[:2000])
        model.to("cpu").eval()
        report["model_load_seconds"]=round(time.monotonic()-started,3)
        report["unexpected_keys"]=loading.get("unexpected_keys",[])
        print("Checkpoint loaded",report["model_load_seconds"],flush=True)
        # Prove the official checkpoint runs before downloading any research recordings.
        t=np.arange(24_000*12,dtype=np.float32)/24_000
        fixture=(.1*np.sin(2*np.pi*220*t)+.1*np.sin(2*np.pi*55*t)*np.exp(-30*(t%.5))).astype(np.float32)
        started=time.monotonic()
        with torch.inference_mode():
            pred=validated(model(fixture),12)
        report["smoke"]={"status":"passed","audio_seconds":12,"inference_seconds":round(time.monotonic()-started,3),
            "segment_count":len(pred),"peak_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1)}
        persist();print("Synthetic CPU smoke",json.dumps(report["smoke"]),flush=True)
        with requests.Session() as session,zipfile.ZipFile(RangeReader(AUDIO_URL,session)) as archive:
            for track,duration in TRACKS.items():
                matches=[m for m in archive.infolist() if Path(m.filename).name.lower()==f"rwc_p{track}.wav"]
                if len(matches)!=1:raise RuntimeError("Unexpected archive member")
                member=matches[0]
                if member.file_size>MAX_MEMBER or member.compress_size>MAX_MEMBER:raise RuntimeError("Oversized audio")
                source=root/(track+".wav")
                with archive.open(member) as src,source.open("wb") as dst:
                    shutil.copyfileobj(src,dst,1024*1024)
                digest=hashlib.sha256(source.read_bytes()).hexdigest()
                if digest!=HASHES[track] or abs(sf.info(source).duration-duration)>.1:
                    raise RuntimeError("Audio differs from baseline")
                response=session.get(ANN_BASE+f"RM-P{track}.CHORUS.TXT",timeout=(20,60));response.raise_for_status()
                ref=reference(response.text,duration)
                started=time.monotonic()
                with torch.inference_mode():
                    pred=validated(model(str(source)),duration)
                elapsed=time.monotonic()-started
                row={"track_id":"RWC_P"+track,"audio_seconds":duration,"sha256":digest,
                     "analysis_seconds":round(elapsed,3),"peak_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1),
                     "metrics":metrics(ref,pred)}
                report["tracks"].append(row);persist()
                print(json.dumps(row),flush=True)
                source.unlink()
        report["status"]="passed"
        report["mean_label_accuracy"]=round(sum(t["metrics"]["label_accuracy"] for t in report["tracks"])/len(TRACKS),4)
        report["mean_raw_boundary_f1_0_5s"]=round(sum(t["metrics"]["boundaries_raw_0_5s"]["f1"] for t in report["tracks"])/len(TRACKS),4)
        report["limitations"]="Same three RWC recordings and strict metric functions as prior All-in-One pilot, not independent held-out proof. Original full-mix input; no Demucs needed for SongFormer. CPU memory and timing specific to runner. Not production or ZeroGPU validation. Weight license not established by source-code license."
        persist();print(json.dumps(report,indent=2),flush=True)

if __name__=="__main__":
    report_path=Path("songformer-results/report.json").resolve()
    try:main()
    except Exception as exc:
        if report_path.is_file():
            report=json.loads(report_path.read_text());report.update(status="failed",error_type=type(exc).__name__,error=str(exc)[:2000])
            report_path.write_text(json.dumps(report,indent=2))
        raise
