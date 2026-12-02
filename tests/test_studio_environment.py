"""A real venv symlink must preserve its Python environment."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import venv
from experiments.structure.studio_api import Studio

class StudioEnvironmentTests(unittest.TestCase):
    def test_preserve_venv_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            env=root/"venv"
            venv.EnvBuilder(with_pip=False,symlinks=True).create(env)
            python=env/"bin"/"python"
            self.assertTrue(python.is_symlink())
            studio=Studio(root/"studio",str(python))
            self.assertEqual(studio.worker_python,str(python))
            prefix=subprocess.check_output([studio.worker_python,"-c","import sys;print(sys.prefix)"],text=True).strip()
            self.assertEqual(Path(prefix),env)
            self.assertNotEqual(Path(prefix),Path(sys.base_prefix))
