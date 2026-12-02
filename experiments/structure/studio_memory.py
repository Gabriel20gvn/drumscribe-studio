"""Linux sampled RSS for the API process and descendants, including the current worker."""
import os
from pathlib import Path
import threading
import time

def tree_rss(pid):
    rows={}
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():continue
        try:
            fields=(d/"stat").read_text().rsplit(")",1)[1].split()
            rows[int(d.name)]=(int(fields[1]),max(0,int(fields[21]))*os.sysconf("SC_PAGE_SIZE"))
        except (OSError,ValueError,IndexError):continue
    included={pid}
    while True:
        grown=included|{p for p,(parent,_) in rows.items() if parent in included}
        if grown==included:break
        included=grown
    return sum(rows[p][1] for p in included if p in rows)

class MemorySample:
    def __init__(self,pid,interval=.25):
        self.pid=pid;self.interval=interval;self.peak=0;self.samples=0;self.stop=threading.Event()
    def sample(self):
        self.peak=max(self.peak,tree_rss(self.pid));self.samples+=1
    def loop(self):
        while not self.stop.wait(self.interval):self.sample()
    def __enter__(self):
        self.sample();self.thread=threading.Thread(target=self.loop,daemon=True);self.thread.start();return self
    def __exit__(self,*exc):
        self.stop.set();self.thread.join();self.sample()
    def report(self):
        return {"sampled_server_tree_rss_mib":round(self.peak/1048576,1),"rss_samples":self.samples,
                "rss_interval_seconds":self.interval,
                "rss_definition":"Sampled sum of simultaneous server and descendant RSS; shared pages may be double counted; brief peaks can be missed."}
