"""Local, explicit research-only score generation; never publish to cloud."""
import json
import gc
import resource
import time
import wave
import os
from pathlib import Path
import sys
import torch
from processor import process_full_pipeline, _validate_bpm_override
from experiments.structure.pipeline_sections import add_sections

def main():
    job=Path(sys.argv[1]).resolve()
    # Both the combined worker and the split coordinator share this job directory.
    bpm_override=_validate_bpm_override(json.loads((job/"options.json").read_text(encoding="utf-8"))["bpm_override"])
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"zerogpu"))
    from probe_models import load_models
    def progress(stage):
        # cgroup counters include descendants and file cache; phase markers delimit samples.
        try:
            root=Path("/sys/fs/cgroup")
            stats=dict(line.split() for line in (root/"memory.stat").read_text().splitlines())
            print("STUDIO_PHASE "+json.dumps({"stage":stage,"monotonic":time.monotonic(),
                "current_bytes":int((root/"memory.current").read_text()),
                "peak_bytes":int((root/"memory.peak").read_text()),
                "anon_bytes":int(stats.get("anon",0)),"file_bytes":int(stats.get("file",0)),
                "worker_peak_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1)}),flush=True)
        except (OSError,ValueError):
            pass
        temp=job/"phase.tmp";temp.write_text(stage);temp.replace(job/"phase.txt")
    with wave.open(str(job/"upload.wav"),"rb") as source:
        audio_seconds=source.getnframes()/source.getframerate()
    total_started=time.monotonic()
    progress("Carregando modelos")
    if os.environ.get("DRUMSCRIBE_LAZY_MODELS") == "1":
        from probe_models import get_model, create_frame_rnn_model, calculate_n_bins, load_pytorch_weights, get_default_weights_path, whisper
        class SequentialModels:
            def __getitem__(self, index):
                gc.collect()
                if index == 0:
                    return get_model("htdemucs").eval().to("cpu")
                if index == 1:
                    return load_pytorch_weights(create_frame_rnn_model(calculate_n_bins()), get_default_weights_path(), strict=True).eval().to("cpu")
                if index == 2:
                    return whisper.load_model("small", device="cpu").eval().to("cpu")
                raise IndexError(index)
        models=SequentialModels()
    else:
        models=load_models("cpu")
    load_seconds=time.monotonic()-total_started
    pipeline_started=time.monotonic()
    result=process_full_pipeline(url="",job_dir=str(job),uploaded_media_path=str(job/"upload.wav"),
        uploaded_media_name="audio.wav",preloaded_models=models,base_dir=None,github_token=None,
        bpm_override=bpm_override,progress_cb=lambda pct,msg:progress(f"Gerando partitura · {pct}% · {msg}"))
    if result.get("cloud_synced") or result.get("library_id"):raise RuntimeError("Unexpected publication")
    pipeline_seconds=time.monotonic()-pipeline_started
    del models
    gc.collect()
    if "--pipeline-only" in sys.argv[2:]:
        (job/"pipeline-result.json").write_text(json.dumps({"result":result,"performance":{"audio_seconds":round(audio_seconds,3),"model_load_seconds":round(load_seconds,3),"pipeline_seconds":round(pipeline_seconds,3),"peak_worker_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1),"peak_largest_child_rss_mib":round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024,1)}}))
        return
    progress("Identificando seções musicais")
    analysis=add_sections(result,job,os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"],research_only=True,timeout=480)
    performance={"audio_seconds":round(audio_seconds,3),
        "model_load_seconds":round(load_seconds,3),"pipeline_seconds":round(pipeline_seconds,3),
        "sections_seconds":analysis["elapsed_seconds"],"worker_total_seconds":round(time.monotonic()-total_started,3),
        "peak_worker_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1),
        "peak_largest_child_rss_mib":round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024,1),
        "memory_definition":"Separate Linux per-process peak RSS values, not simultaneous or total server memory."}
    (job/"result.json").write_text(json.dumps({"result":result,"section_status":analysis["status"],"section_error_type":analysis.get("error_type"),"performance":performance}))
if __name__=="__main__":main()
