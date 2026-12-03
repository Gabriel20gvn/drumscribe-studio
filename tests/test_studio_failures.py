"""Exercise failure and single-job guard without real media or model downloads."""
import hashlib
import io
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from experiments.structure.studio_api import Studio
from experiments.structure.studio_coordinator import output_digest
from experiments.structure.library_store import StoreError

def audio():
    out=io.BytesIO()
    with wave.open(out,"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000)
        w.writeframes(bytes(8*8000*2))
    return out.getvalue()

class FailureTests(unittest.TestCase):
    def test_worker_failure_cleanup_and_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio=Studio(Path(tmp)/"studio",sys.executable)
            job=studio.start(audio(),"Synthetic")
            self.assertEqual(studio.status()["status"],"running")
            with self.assertRaises(StoreError) as busy:
                studio.start(audio(),"Second")
            self.assertEqual(busy.exception.status,429)
            with patch("experiments.structure.studio_api.subprocess.Popen",side_effect=OSError("simulated launch failure")):
                studio.run(job,"Synthetic")
            self.assertEqual(studio.status()["status"],"failed")
            self.assertEqual(list(studio.library.iterdir()),[])
            self.assertEqual(list(studio.jobs.iterdir()),[])
            self.assertEqual(studio.store.catalog(),{"items":[]})
            retry=studio.start(audio(),"Retry")
            self.assertNotEqual(job,retry)

    def test_score_grid_is_forwarded_only_for_research(self):
        # Inspect the real subprocess environment without launching models.
        for mode in ("split", "combined"):
            for research, grid, expected in (
                ("1", "adaptive", "adaptive"), ("1", "auto", "auto"),
                ("1", "12", "12"), ("1", "4", None),
                ("1", "invalid", None), ("0", "adaptive", None),
            ):
                with self.subTest(mode=mode, research=research, grid=grid):
                    with tempfile.TemporaryDirectory() as tmp:
                        studio=Studio(Path(tmp)/"studio",sys.executable,mode=mode)
                        job=studio.start(audio(),"Synthetic")
                        with patch.dict(os.environ, {
                            "DRUMSCRIBE_RESEARCH_ONLY":research,
                            "DRUMSCRIBE_SCORE_GRID":grid,
                            "DRUMSCRIBE_TEST_PRIVATE_VALUE":"not-forwarded",
                        }), patch("experiments.structure.studio_api.subprocess.Popen",
                                  side_effect=OSError("simulated launch failure")) as launch:
                            studio.run(job,"Synthetic")
                        launch.assert_called_once()
                        env=launch.call_args.kwargs["env"]
                        self.assertEqual(env.get("DRUMSCRIBE_SCORE_GRID"),expected)
                        self.assertNotIn("DRUMSCRIBE_TEST_PRIVATE_VALUE",env)
                        self.assertEqual(studio.status()["status"],"failed")

    def test_output_digest_streams_and_preserves_file(self):
        data=(b"score-output" * 200000) + b"end"
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"output.bin"
            path.write_bytes(data)
            expected=hashlib.sha256(data).hexdigest()
            with patch.object(Path,"read_bytes",side_effect=AssertionError("unbounded read")):
                self.assertEqual(output_digest(path),expected)
                with patch("os.posix_fadvise",create=True) as advise, \
                     patch("os.POSIX_FADV_DONTNEED",6,create=True):
                    self.assertEqual(output_digest(path),expected)
                    advise.assert_not_called()
                    self.assertEqual(output_digest(path,release_cache=True),expected)
                    advise.assert_called_once()
                    self.assertEqual(advise.call_args.args[1:],(0,0,6))
                    advise.side_effect=OSError("advice unavailable")
                    self.assertEqual(output_digest(path,release_cache=True),expected)
            self.assertEqual(path.read_bytes(),data)
            with path.open("ab") as f:
                f.write(b"changed")
            self.assertNotEqual(output_digest(path),expected)
