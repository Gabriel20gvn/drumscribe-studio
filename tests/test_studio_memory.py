import os
import subprocess
import sys
import unittest
from experiments.structure.studio_memory import tree_rss,MemorySample

class MemoryTests(unittest.TestCase):
    def test_tree_includes_child(self):
        before=tree_rss(os.getpid())
        with subprocess.Popen([sys.executable,"-c","import time; a=bytearray(32*1024*1024); print('ready',flush=True); time.sleep(10)"],stdout=subprocess.PIPE,text=True) as p:
            try:
                self.assertEqual(p.stdout.readline().strip(),"ready")
                self.assertGreater(tree_rss(os.getpid()),before+24*1024*1024)
                with MemorySample(os.getpid(),interval=.05) as sampler:
                    self.assertGreater(sampler.peak,before)
                self.assertGreaterEqual(sampler.report()["rss_samples"],2)
            finally:p.terminate();p.wait()
