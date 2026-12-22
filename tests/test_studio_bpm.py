"""Authenticated BPM requests and per-job forwarding with synthetic media and fake models."""
import io
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
import wave
import zipfile
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from experiments.structure.studio_api import Studio, validate_bpm_override, AUDIO_NAMES
from experiments.structure.library_api import create_app
from experiments.structure.library_store import StoreError

ORIGIN="http://127.0.0.1:8765"
AUTH=("ci-user","ci-test-password-not-real-secret")
HEADERS={"Origin":ORIGIN,"Content-Type":"audio/wav"}

def audio():
    out=io.BytesIO()
    with wave.open(out,"wb") as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(8000)
        w.writeframes(bytes(8*8000*2))
    return out.getvalue()

class StudioBpmTests(unittest.TestCase):
    def test_validation_and_authentication(self):
        with tempfile.TemporaryDirectory() as tmp:
            studio=Studio(Path(tmp)/"studio",sys.executable)
            with TestClient(create_app(studio.store,*AUTH,ORIGIN,studio=studio)) as client:
                config=client.get("/api/studio",auth=AUTH).json()
                self.assertEqual(config["bpm_override"],{"min":30,"max":300,"default":None})
                url="/api/studio/generate"
                self.assertEqual(client.post(url+"?bpm_override=140",headers=HEADERS,content=audio()).status_code,401)
                self.assertEqual(client.post(url+"?bpm_override=140",auth=AUTH,headers={"Content-Type":"audio/wav"},content=audio()).status_code,403)
                for value in ("", "29.9", "300.1", "nan", "inf", "-inf", "fast", "true", "1e1000"):
                    with self.subTest(value=value):
                        res=client.post(url,params={"bpm_override":value},auth=AUTH,headers=HEADERS,content=audio())
                        self.assertEqual(res.status_code,400,res.text)
                res=client.post(url+"?bpm_override=90&bpm_override=140",auth=AUTH,headers=HEADERS,content=audio())
                self.assertEqual(res.status_code,400)
                self.assertEqual(studio.status(),{"status":"idle"})
                self.assertEqual(list(studio.jobs.iterdir()),[])
                self.assertEqual(studio.store.catalog(),{"items":[]})
            for bad in (True,False,29,301,float("nan"),float("inf"),"fast"):
                with self.assertRaises(StoreError):studio.start(audio(),"Invalid",bad)
            for value in (30,300,120.5):
                self.assertEqual(validate_bpm_override(value),float(value))

    def test_request_is_job_scoped_and_verified_before_publication(self):
        for mode in ("split","combined"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                studio=Studio(Path(tmp)/"studio",sys.executable,mode=mode)
                captured=[]
                def fake_launch(args,**kwargs):
                    job=Path(args[-1])
                    option=json.loads((job/"options.json").read_text())
                    self.assertEqual((job/"upload.wav").read_bytes(),audio())
                    self.assertNotIn("DRUMSCRIBE_BPM_OVERRIDE",kwargs["env"])
                    self.assertEqual(args[2],"experiments.structure.studio_coordinator" if mode=="split" else "experiments.structure.studio_worker")
                    captured.append(option["bpm_override"])
                    bpm=option["bpm_override"] if option["bpm_override"] is not None else 120
                    if bpm==99:bpm=120  # simulate a worker ignoring the request
                    result={"bpm":bpm,"measures":4,"audio_offset_seconds":0,
                            "musicxml":"partitura_bateria.musicxml","midi":"partitura_bateria.mid",
                            "zip":"audio_kit_bateria.zip","audio_mp3":{n[:-4]:n for n in AUDIO_NAMES}}
                    (job/result["musicxml"]).write_text("<score-partwise><part><measure/><measure/><measure/><measure/></part></score-partwise>")
                    (job/result["midi"]).write_bytes(b"MThd")
                    for n in AUDIO_NAMES:(job/n).write_bytes(b"stub")
                    with zipfile.ZipFile(job/result["zip"],"w") as z:z.writestr("fixture.txt","synthetic")
                    (job/"result.json").write_text(json.dumps({"result":result,"section_status":"unavailable"}))
                    proc=MagicMock()
                    proc.__enter__.return_value.wait.return_value=0
                    return proc
                with TestClient(create_app(studio.store,*AUTH,ORIGIN,studio=studio)) as client, \
                     patch.dict(os.environ,{"DRUMSCRIBE_BPM_OVERRIDE":"200"}), \
                     patch("experiments.structure.studio_api.subprocess.Popen",side_effect=fake_launch):
                    for requested in (140.5,None,30,300,99):
                        params={} if requested is None else {"bpm_override":str(requested)}
                        res=client.post("/api/studio/generate",params=params,auth=AUTH,headers=HEADERS,content=audio())
                        self.assertEqual(res.status_code,202,res.text)
                        self.assertEqual(res.json()["bpm_override"],requested)
                        item=res.json()["id"]
                        state=client.get("/api/studio/status",auth=AUTH).json()
                        self.assertEqual(state["bpm_override"],requested)
                        if requested==99:
                            self.assertEqual(state["status"],"failed")
                            self.assertFalse((studio.library/item).exists())
                        else:
                            self.assertEqual(state["status"],"completed")
                            self.assertEqual(state["bpm"],requested if requested is not None else 120)
                            meta=json.loads((studio.library/item/"meta.json").read_text())
                            self.assertEqual(meta["bpm_override"],requested)
                            self.assertEqual(meta["bpm"],state["bpm"])
                        self.assertEqual(list(studio.jobs.iterdir()),[])
                self.assertEqual(captured,[140.5,None,30.,300.,99.])

    def test_worker_reads_job_option_for_both_modes(self):
        # Execute real worker entry point without importing Torch or downloading models.
        # Score timing and MusicXML are covered separately by test_score_timing.
        file=Path(__file__).resolve().parents[1]/"experiments/structure/studio_worker.py"
        torch=types.ModuleType("torch")
        torch.set_num_threads=lambda _:None
        torch.cuda=types.SimpleNamespace(is_available=lambda:False)
        processor=types.ModuleType("processor")
        processor._validate_bpm_override=validate_bpm_override
        processor.process_full_pipeline=MagicMock(return_value={})
        probe=types.ModuleType("probe_models")
        probe.load_models=lambda _:object()
        sections=types.ModuleType("experiments.structure.pipeline_sections")
        sections.add_sections=lambda *a,**kw:{"elapsed_seconds":0,"status":"unavailable"}
        with patch.dict(sys.modules,{"torch":torch,"processor":processor,"probe_models":probe,
                                    "experiments.structure.pipeline_sections":sections}):
            spec=importlib.util.spec_from_file_location("test_worker_entry",file)
            worker=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(worker)
            for split in (False,True):
                for bpm in (140.5,None):
                    with self.subTest(split=split,bpm=bpm), tempfile.TemporaryDirectory() as tmp:
                        job=Path(tmp)
                        (job/"upload.wav").write_bytes(audio())
                        (job/"options.json").write_text(json.dumps({"bpm_override":bpm}))
                        args=[str(file),tmp]+(["--pipeline-only"] if split else [])
                        with patch.object(sys,"argv",args), patch.object(sys,"path",list(sys.path)), \
                             patch.dict(os.environ,{"DRUMSCRIBE_LAZY_MODELS":"0","DRUMSCRIBE_STRUCTURE_PYTHON":sys.executable}):
                            worker.main()
                        self.assertEqual(processor.process_full_pipeline.call_args.kwargs["bpm_override"],bpm)
                        self.assertIsNone(processor.process_full_pipeline.call_args.kwargs["github_token"])
                        self.assertTrue((job/("pipeline-result.json" if split else "result.json")).is_file())
