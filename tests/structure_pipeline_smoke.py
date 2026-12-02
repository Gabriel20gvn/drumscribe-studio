"""Noncommercial full pipeline test with original synthetic audio, CPU only."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET

import numpy as np
import soundfile as sf
import torch
from processor import process_full_pipeline
from experiments.structure.pipeline_sections import add_sections, make_record
from experiments.structure.library_store import SectionStore

def main():
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"experiments"/"zerogpu"))
    from probe_models import load_models
    models=load_models("cpu")
    worker=os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"]
    with tempfile.TemporaryDirectory(prefix="structure-full-") as tmp:
        root=Path(tmp);job=root/"job";job.mkdir()
        sr=44100;duration=64
        t=np.arange(sr*duration,dtype=np.float32)/sr
        phase=t%.5;beat=np.floor(t*2).astype(int);section=np.minimum((t//16).astype(int),3)
        rng=np.random.default_rng(42)
        drums=(.45*np.sin(2*np.pi*(55*phase+1-np.exp(-25*phase)))*np.exp(-28*phase)*(beat%2==0)
              +.18*rng.uniform(-1,1,len(t))*np.exp(-32*phase)*(beat%2==1)
              +.04*rng.uniform(-1,1,len(t))*np.exp(-95*(t%.25)))*np.take([.35,.65,1.,.3],section)
        bass=.09*np.sin(2*np.pi*110*t)*np.exp(-2*phase)*np.take([.3,1.,1.,.2],section)
        other=.06*(np.sin(2*np.pi*220*t)+np.sin(2*np.pi*330*t))*np.take([.8,.5,1.,.3],section)
        melody=.06*np.sin(2*np.pi*440*t)*np.exp(-3*phase)*np.take([0.,.65,1.,0.],section)
        mix=np.clip(drums+bass+other+melody,-1,1)
        source=root/"synthetic.wav";sf.write(source,np.column_stack([mix,mix]),sr,subtype="PCM_16")
        started=time.monotonic()
        result=process_full_pipeline(url="",job_dir=str(job),uploaded_media_path=str(source),
            uploaded_media_name="synthetic.wav",preloaded_models=models,base_dir=None,github_token=None,
            progress_cb=lambda pct,msg:print(f"{pct}% {msg}",flush=True))
        pipeline_seconds=time.monotonic()-started
        assert not result["cloud_synced"] and "library_id" not in result
        names=[result["musicxml"],result["midi"],result["zip"],*result["audio_mp3"].values(),
               "bass.wav","drums.wav","other.wav","vocals.wav"]
        def snapshot():
            return {name:hashlib.sha256((job/name).read_bytes()).hexdigest() for name in names}
        before=snapshot()
        assert len(ET.parse(job/result["musicxml"]).findall("./part/measure"))==result["measures"]
        with zipfile.ZipFile(job/result["zip"]) as z: assert z.testzip() is None
        assert add_sections(result,job,worker)["status"]=="disabled"
        assert add_sections(result,job,root/"nonexistent-worker",research_only=True)["status"]=="unavailable"
        assert snapshot()==before and not (job/"drumscribe-sections.json").exists()
        analysis=add_sections(result,job,worker,research_only=True)
        print(json.dumps(analysis,ensure_ascii=False),flush=True)
        assert analysis["status"]=="passed",analysis
        assert snapshot()==before
        record=json.loads((job/analysis["record_file"]).read_text())
        assert record["fingerprint"]==before[result["musicxml"]]
        assert len(record["bars"])==result["measures"]
        # Verify the generated record against the actual private-library schema with a temporary copy.
        library=root/"library";library.mkdir();folder=library/"synthetic";folder.mkdir()
        (folder/result["musicxml"]).write_bytes((job/result["musicxml"]).read_bytes())
        (folder/"meta.json").write_text(json.dumps({"id":"synthetic","musicxml":result["musicxml"],"bpm":result["bpm"],
            "audio_offset_seconds":result["audio_offset_seconds"],"measures":result["measures"]}))
        store=SectionStore(library,root/"private"/"sections.sqlite")
        assert store.save("synthetic",record,0)["revision"]==1
        assert store.get("synthetic")["record"]==record
        out=Path("structure-pipeline-results");out.mkdir(exist_ok=True)
        (out/"drumscribe-sections.json").write_text(json.dumps(record,indent=2))
        (out/"synthetic.musicxml").write_bytes((job/result["musicxml"]).read_bytes())
        report={"status":"passed","pipeline_seconds":round(pipeline_seconds,3),"analysis":analysis,
          "score_bpm":result["bpm"],"measures":result["measures"],"score_offset":result["audio_offset_seconds"],
          "original_files_unchanged":len(before),"failure_fallback":True,"private_schema_valid":True,
          "limitations":"Noncommercial synthetic CPU research; model labels not ground-truth validated; no production deployment."}
        (out/"report.json").write_text(json.dumps(report,indent=2))
        print(json.dumps(report,indent=2),flush=True)
if __name__=="__main__":
    main()
