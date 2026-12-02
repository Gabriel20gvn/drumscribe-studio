"""Lightweight sequential coordinator: the score process exits before section inference."""
import hashlib
import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time
from experiments.structure.pipeline_sections import add_sections

def main():
    job=Path(sys.argv[1]).resolve()
    started=time.monotonic()
    subprocess.run([sys.executable,"-m","experiments.structure.studio_worker",str(job),"--pipeline-only"],check=True)
    # wait() completed: the original Python process has released its models.
    data=json.loads((job/"pipeline-result.json").read_text())
    result=data["result"]
    names=[result["musicxml"],result["midi"],result["zip"],*result["audio_mp3"].values()]
    before={n:hashlib.sha256((job/n).read_bytes()).hexdigest() for n in names}
    temp=job/"phase.tmp";temp.write_text("Identificando seções musicais");temp.replace(job/"phase.txt")
    analysis=add_sections(result,job,os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"],research_only=True,timeout=480)
    after={n:hashlib.sha256((job/n).read_bytes()).hexdigest() for n in names}
    if before!=after:raise RuntimeError("Section analysis changed original output")
    perf=data["performance"]
    perf.update(sections_seconds=analysis["elapsed_seconds"],worker_total_seconds=round(time.monotonic()-started,3),
                peak_largest_child_rss_mib=round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024,1),
                memory_definition="Separate process peaks; simultaneous sampled server-tree RSS reported by the API.",
                stages_sequential=True,original_output_hashes_verified=True)
    (job/"result.json").write_text(json.dumps({"result":result,"performance":perf,"section_status":analysis["status"],
                "section_error_type":analysis.get("error_type")}))
if __name__=="__main__":main()
