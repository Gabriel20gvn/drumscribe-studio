"""Run inside the restricted development container; require cgroup v2."""
import json
import os
from pathlib import Path
p=Path("/sys/fs/cgroup")
def number(name):
    return int((p/name).read_text().strip())
def counters(name):
    return {k:int(v) for k,v in (line.split() for line in (p/name).read_text().splitlines())}
report={"memory_limit_bytes":number("memory.max"),"swap_limit_bytes":number("memory.swap.max"),
        "memory_peak_bytes":number("memory.peak"),"memory_current_bytes":number("memory.current"),
        "memory_events":counters("memory.events"),
        "cpu_max":(p/"cpu.max").read_text().strip(),
        "definition":"cgroup v2 peak charged memory, including file cache and all container processes; not the browser or host RAM"}
assert report["memory_limit_bytes"]==int(os.environ.get("STUDIO_MEMORY_GIB", "6"))*1024**3,report
assert report["swap_limit_bytes"]==0,report
assert report["memory_events"]["oom"]==0 and report["memory_events"]["oom_kill"]==0,report
assert report["memory_peak_bytes"]<=report["memory_limit_bytes"],report
quota,period=map(int,report["cpu_max"].split())
assert quota/period==2,report
print(json.dumps(report,indent=2))
