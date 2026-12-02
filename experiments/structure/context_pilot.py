"""Research-only contextual pilot, same three RWC recordings; no audio or lyrics exported."""
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import tempfile
import time
import numpy as np
from evaluate_real import TRACKS,ANN_REV,metrics
from hybrid_pilot import prepare
from songformer_pilot import HASHES,validated
from context_rules import revise

def features(folder,segments,words):
    import librosa
    import soundfile as sf
    # Low-rate analysis copies only. Existing full-quality stems stay unchanged.
    stems={}
    for k in ("bass","other","vocals","drums"):
        audio,sr=sf.read(folder/(k+".wav"),dtype="float32",always_2d=True)
        stems[k]=librosa.resample(audio.mean(axis=1),orig_sr=sr,target_sr=22050)
    sr=22050;hop=512
    power={k:librosa.feature.rms(y=v,frame_length=2048,hop_length=hop)[0]**2 for k,v in stems.items()}
    length=min(map(len,power.values()))
    total=sum(v[:length] for v in power.values())
    vocal=power["vocals"][:length]
    # Relative to the song's louder vocal frames; require absolute and relative evidence.
    floor=max(float(np.quantile(vocal,.9))*.04,1e-9)
    active=(vocal>=floor)&(vocal/np.maximum(total,1e-12)>=.12)
    accompaniment=stems["bass"]+stems["other"]
    chroma=librosa.feature.chroma_stft(y=accompaniment,sr=sr,n_fft=2048,hop_length=hop)
    fs=[];vectors=[]
    for a,b,label in segments:
        lo=max(0,min(length-1,int(a*sr/hop)));hi=min(length,max(lo+1,int(b*sr/hop)))
        # Eight equal relative-time bins retain coarse harmonic order.
        c=chroma[:,lo:hi]
        if c.shape[1]==0:c=np.zeros((12,1))
        bins=np.array_split(c,8,axis=1)
        vector=np.concatenate([x.mean(axis=1) if x.shape[1] else np.zeros(12) for x in bins])
        vectors.append(vector)
        selected=" ".join(w["word"] for w in words if a<=(w["start"]+w["end"])/2<b)
        fs.append({"voice_activity":float(active[lo:hi].mean()),
            "voice_ratio":float(vocal[lo:hi].sum()/max(1e-12,total[lo:hi].sum())),
            "lyrics":selected})
    matrix=np.asarray(vectors);matrix/=np.maximum(np.linalg.norm(matrix,axis=1,keepdims=True),1e-12)
    return fs,(matrix@matrix.T).tolist()

def main():
    import torch
    import whisper
    from demucs.pretrained import get_model
    from processor import separate_with_demucs
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    out=Path("context-results");out.mkdir(exist_ok=True)
    report={"status":"running","dataset":"RWC Popular 2.0 P001-P003, development set","annotation_revision":ANN_REV,
        "method":"Fixed rules before inference. A: All-in-One. B: quiet vocal context. C: B plus repeated lyrics and chroma similarity to existing chorus. No reference labels used for prediction.",
        "attribution":"RWC Music Database (Goto et al., ISMIR 2002); AIST Annotation (Goto, ISMIR 2006); RWC Revisited (Balke et al., TISMIR 2026). Research only.",
        "tracks":[]}
    def persist(): (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    persist()
    worker=Path(__file__).with_name("analyze_stems.py").resolve()
    with tempfile.TemporaryDirectory(prefix="context-research-") as tmp:
        root=Path(tmp);prepare(root)
        demucs=get_model("htdemucs").to("cpu").eval()
        wmodel=whisper.load_model("small",device="cpu")
        for track,duration in TRACKS.items():
            folder=root/track
            start=time.monotonic()
            separate_with_demucs(str(folder/"raw_audio.wav"),str(folder),model="htdemucs",preloaded=demucs)
            sep=time.monotonic()-start
            start=time.monotonic()
            subprocess.run([os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"],str(worker),"--job",str(folder),"--research-only"],cwd=folder,check=True,timeout=300)
            analysis=time.monotonic()-start
            raw=json.loads((folder/"structure-worker.json").read_text())
            pred=validated(raw["segments"],duration)
            start=time.monotonic()
            result=wmodel.transcribe(str(folder/"vocals.wav"),language=None,word_timestamps=True,fp16=False)
            whisper_seconds=time.monotonic()-start
            words=[]
            for s in result.get("segments",[]):
                for w in s.get("words",[]):
                    try:
                        a,b=float(w["start"]),float(w["end"])
                        if 0<=a<b<=duration+1 and w.get("probability",0)>=.5:
                            words.append({"start":a,"end":b,"word":str(w["word"])})
                    except (KeyError,ValueError,TypeError):continue
            start=time.monotonic()
            f,sim=features(folder,pred,words)
            vocal,changes_v=revise(pred,f,sim)
            context,changes_c=revise(pred,f,sim,use_lyrics=True)
            elapsed=time.monotonic()-start
            # Only after predictions have been fixed, load the human annotations.
            ref=json.loads((folder/"reference.json").read_text())
            row={"track_id":"RWC_P"+track,"sha256":HASHES[track],"audio_seconds":duration,
                 "separation_seconds":round(sep,3),"allinone_seconds":round(analysis,3),
                 "whisper_seconds":round(whisper_seconds,3),"context_seconds":round(elapsed,3),
                 "peak_parent_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1),
                 "usable_word_count":len(words),"detected_language":result.get("language"),
                 "vocal_changes":changes_v,"context_changes":changes_c,
                 "metrics":{"baseline":metrics(ref,pred),"vocal":metrics(ref,vocal),"vocal_lyrics_chroma":metrics(ref,context)}}
            report["tracks"].append(row);persist();print(json.dumps(row),flush=True)
            import shutil
            shutil.rmtree(folder)
    report["summary"]={}
    for mode in ("baseline","vocal","vocal_lyrics_chroma"):
        report["summary"][mode]={"mean_label_accuracy":round(sum(r["metrics"][mode]["label_accuracy"] for r in report["tracks"])/len(TRACKS),4),
            "mean_chorus_f1":round(sum(r["metrics"][mode]["chorus_duration"]["f1"] for r in report["tracks"])/len(TRACKS),4),
            "mean_raw_boundary_f1_0_5s":round(sum(r["metrics"][mode]["boundaries_raw_0_5s"]["f1"] for r in report["tracks"])/len(TRACKS),4)}
    report["status"]="completed"
    report["limitations"]="Three previously evaluated tracks; development only. Vocal energy is not verified voice detection, Whisper words may be wrong; chroma is a coarse proxy for harmonic repetition. No ADTOF features or new boundary detection in this phase. Existing pipeline already runs Whisper, but this separate test reruns it to collect timestamps. Context overhead measured separately from Whisper and Demucs. No audio, lyrics or reference annotations exported. No production or license approval."
    persist();print(json.dumps(report["summary"]),flush=True)
if __name__=="__main__":
    try:main()
    except Exception as exc:
        p=Path("context-results/report.json")
        if p.is_file():
            r=json.loads(p.read_text());r.update(status="failed",error_type=type(exc).__name__,error=str(exc)[:1000]);p.write_text(json.dumps(r,indent=2))
        raise
