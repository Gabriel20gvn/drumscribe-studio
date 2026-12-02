"""Local, explicit research-only score generation; never publish to cloud."""
import json
import os
from pathlib import Path
import sys
import torch
from processor import process_full_pipeline
from experiments.structure.pipeline_sections import add_sections

def main():
    job=Path(sys.argv[1]).resolve()
    torch.set_num_threads(2)
    assert not torch.cuda.is_available()
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"zerogpu"))
    from probe_models import load_models
    def progress(stage):
        temp=job/"phase.tmp";temp.write_text(stage);temp.replace(job/"phase.txt")
    progress("Carregando modelos")
    models=load_models("cpu")
    result=process_full_pipeline(url="",job_dir=str(job),uploaded_media_path=str(job/"upload.wav"),
        uploaded_media_name="audio.wav",preloaded_models=models,base_dir=None,github_token=None,
        progress_cb=lambda pct,msg:progress(f"Gerando partitura · {pct}%"))
    if result.get("cloud_synced") or result.get("library_id"):raise RuntimeError("Unexpected publication")
    progress("Identificando seções musicais")
    analysis=add_sections(result,job,os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"],research_only=True,timeout=180)
    (job/"result.json").write_text(json.dumps({"result":result,"section_status":analysis["status"],"section_error_type":analysis.get("error_type")}))
if __name__=="__main__":main()
