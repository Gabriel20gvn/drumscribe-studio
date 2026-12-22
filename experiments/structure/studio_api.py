"""Single-user loopback research application; separate experimental library."""
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import uuid
import wave
import zipfile
from fastapi import BackgroundTasks, Depends, Request
from fastapi.responses import FileResponse
from .studio_memory import MemorySample
from .library_store import SectionStore,StoreError,require,MAX_XML,MAX_RECORD,timing_from_score

REPO=Path(__file__).resolve().parents[2]
MAX_UPLOAD=64*1024*1024
MAX_SECONDS=300
MIN_FREE=2*1024*1024*1024
WORKER_TIMEOUT=1200
MAX_ITEMS=20
MAX_LIBRARY=2*1024*1024*1024
MAX_OUTPUT=384*1024*1024
AUDIO_NAMES={"drums.mp3","no_drums.mp3","vocals.mp3","bass.mp3","other.mp3"}

def validate_bpm_override(value):
    """Match the engine bounds without importing the model stack into the API."""
    if value is None:return None
    if isinstance(value,bool):raise StoreError(400,"BPM manual deve estar entre 30 e 300.")
    try:bpm=float(value)
    except (TypeError,ValueError,OverflowError) as exc:
        raise StoreError(400,"BPM manual deve estar entre 30 e 300.") from exc
    require(math.isfinite(bpm) and 30<=bpm<=300,"BPM manual deve estar entre 30 e 300.")
    return bpm

def check_wav(data):
    try:
        with wave.open(io.BytesIO(data),"rb") as w:
            rate,n,channels=w.getframerate(),w.getnframes(),w.getnchannels()
            require(w.getsampwidth()==2 and channels in (1,2) and 8000<=rate<=48000,
                "Use WAV PCM 16 bits, mono ou estéreo, 8–48 kHz",415)
            require(8<=n/rate<=MAX_SECONDS,f"Duração permitida: 8 a {MAX_SECONDS} segundos",400)
            require(len(w.readframes(n))==n*channels*2,"WAV incompleto",400)
    except (wave.Error,EOFError,ZeroDivisionError) as exc:raise StoreError(415,"WAV inválido") from exc

class Studio:
    def __init__(self,root,worker_python,mode="split"):
        require(mode in ("combined","split"),"Modo experimental inválido")
        self.mode=mode
        root=Path(root).resolve()
        require(not root.is_relative_to(REPO),"Use uma pasta privada fora do repositório")
        root.mkdir(parents=True,exist_ok=True)
        marker=root/".drumscribe-experimental"
        if not marker.exists():
            require(not any(root.iterdir()),"Escolha uma pasta experimental vazia, nunca a biblioteca oficial")
            marker.write_text("DrumScribe experimental research v1")
        require(marker.is_file() and not marker.is_symlink() and marker.read_text()=="DrumScribe experimental research v1","Pasta experimental inválida")
        self.root=root;self.library=root/"library";self.library.mkdir(exist_ok=True)
        self.jobs=root/"jobs";self.jobs.mkdir(exist_ok=True)
        require(not self.library.is_symlink() and not self.jobs.is_symlink(),"Pastas experimentais inválidas")
        self.store=SectionStore(self.library,root/"metadata"/"sections.sqlite")
        # Preserve the venv executable path: resolving symlinks can silently select
        # the base Python and bypass the isolated environment's pyvenv.cfg.
        self.worker_python=os.path.abspath(os.path.expanduser(worker_python))
        require(Path(self.worker_python).is_file() and os.access(self.worker_python,os.X_OK),
                "Python do ambiente de estrutura indisponível")
        self.lock=threading.Lock();self.state={"status":"idle"}
    def start(self,data,title,bpm_override=None):
        bpm_override=validate_bpm_override(bpm_override)
        check_wav(data)
        with self.lock:
            require(self.state["status"]!="running","Já existe um processamento",429)
            require(len(list(self.library.iterdir()))<MAX_ITEMS,"Biblioteca experimental limitada a 20 músicas",507)
            used=sum(p.stat().st_size for p in self.library.rglob("*") if p.is_file())
            require(used+MAX_OUTPUT<=MAX_LIBRARY,"Espaço experimental insuficiente",507)
            require(shutil.disk_usage(self.root).free>MIN_FREE,"Espaço livre insuficiente",507)
            item=uuid.uuid4().hex
            folder=self.jobs/item;folder.mkdir()
            try:
                (folder/"upload.wav").write_bytes(data)
                (folder/"options.json").write_text(json.dumps({"bpm_override":bpm_override},allow_nan=False),encoding="utf-8")
            except Exception:
                shutil.rmtree(folder,ignore_errors=True);raise
            self.state={"status":"running","id":item,"phase":"Preparando áudio","bpm_override":bpm_override}
            return item
    def status(self):
        with self.lock:
            state=dict(self.state)
            if state["status"]=="running":
                p=self.jobs/state["id"]/"phase.txt"
                try:state["phase"]=p.read_text()[:120]
                except OSError:pass
            return state
    def run(self,item,title):
        job=self.jobs/item
        state={"status":"failed","id":item,"detail":"Não foi possível gerar a partitura."}
        published=False
        try:
            bpm_override=validate_bpm_override(json.loads((job/"options.json").read_text(encoding="utf-8"))["bpm_override"])
            state["bpm_override"]=bpm_override
            env={k:v for k,v in os.environ.items() if k in {"PATH","HOME","USERPROFILE","SYSTEMROOT","TMPDIR","TEMP","TMP","VIRTUAL_ENV","LD_LIBRARY_PATH","XDG_CACHE_HOME","HF_HOME","TORCH_HOME","LANG","LC_ALL"}}
            env.update(PYTHONPATH=str(REPO),CUDA_VISIBLE_DEVICES="",OMP_NUM_THREADS="2",MKL_NUM_THREADS="2",
                       DRUMSCRIBE_STRUCTURE_PYTHON=self.worker_python,HF_HUB_DISABLE_TELEMETRY="1")
            if os.environ.get("DRUMSCRIBE_RESEARCH_ONLY")=="1":
                env["DRUMSCRIBE_RESEARCH_ONLY"]="1"
            if env.get("DRUMSCRIBE_RESEARCH_ONLY")=="1" and os.environ.get("DRUMSCRIBE_TOM_SWEEP")=="1":
                env["DRUMSCRIBE_TOM_SWEEP"]="1"
            # Forward only the explicit experimental optimization switches, never arbitrary environment variables.
            if os.environ.get("DRUMSCRIBE_LAZY_MODELS")=="1":
                env["DRUMSCRIBE_LAZY_MODELS"]="1"
            if os.environ.get("DRUMSCRIBE_BOUNDED_AUDIO")=="1":
                env["DRUMSCRIBE_BOUNDED_AUDIO"]="1"
            if env.get("DRUMSCRIBE_RESEARCH_ONLY")=="1" and os.environ.get("DRUMSCRIBE_SCORE_GRID") in ("12","auto","adaptive","dynamic"):
                env["DRUMSCRIBE_SCORE_GRID"]=os.environ["DRUMSCRIBE_SCORE_GRID"]
            module="experiments.structure.studio_coordinator" if self.mode=="split" else "experiments.structure.studio_worker"
            with MemorySample(os.getpid()) as memory, subprocess.Popen([sys.executable,"-m",module,str(job)],
                    cwd=REPO,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True) as proc:
                try:code=proc.wait(timeout=WORKER_TIMEOUT)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid,signal.SIGKILL);proc.wait();raise RuntimeError("Worker timeout")
                if code:raise RuntimeError("Worker failed")
            data=json.loads((job/"result.json").read_text());r=data["result"]
            # Do not publish a result that silently ignored an explicit tempo.
            require(bpm_override is None or r["bpm"]==bpm_override,"Manual BPM mismatch")
            data.setdefault("performance",{}).update(memory.report(),architecture=self.mode)
            require(r["musicxml"]=="partitura_bateria.musicxml" and r["midi"]=="partitura_bateria.mid","Unexpected output")
            require(r["zip"]=="audio_kit_bateria.zip" and set(r["audio_mp3"].values())==AUDIO_NAMES,"Unexpected audio outputs")
            names=[r["musicxml"],r["midi"],r["zip"],*sorted(AUDIO_NAMES)]
            require(all((job/n).is_file() and not (job/n).is_symlink() for n in names),"Missing output")
            output_bytes=sum((job/n).stat().st_size for n in names)
            require(output_bytes<=MAX_OUTPUT,"Output limit")
            require((job/r["musicxml"]).stat().st_size<=MAX_XML,"Score too large")
            with zipfile.ZipFile(job/r["zip"]) as z:require(z.testzip() is None,"ZIP invalid")
            require((job/r["midi"]).read_bytes()[:4]==b"MThd","Invalid MIDI")
            if env.get("DRUMSCRIBE_RESEARCH_ONLY")=="1":
                raw_events=job/"research_raw_drum_events.json"
                require(raw_events.is_file() and raw_events.stat().st_size<=1024*1024,"Missing or oversized research events")
                diagnostic=self.root/"research_raw_drum_events.json"
                temp=self.root/"research_raw_drum_events.tmp"
                shutil.copyfile(raw_events,temp)
                temp.replace(diagnostic)
                if env.get("DRUMSCRIBE_TOM_SWEEP")=="1":
                    source=job/"research_tom_thresholds.json"
                    require(source.is_file() and not source.is_symlink() and source.stat().st_size<=1024*1024,
                            "Missing or oversized tom threshold diagnostic")
                    temp=self.root/"research_tom_thresholds.tmp"
                    shutil.copyfile(source,temp)
                    temp.replace(self.root/"research_tom_thresholds.json")
            staged=job/"publish";staged.mkdir()
            for name in names:shutil.copyfile(job/name,staged/name)
            meta={"id":item,"title":title,"musicxml":r["musicxml"],"midi":r["midi"],"zip":r["zip"],
                  "audio_mp3":r["audio_mp3"],"bpm":r["bpm"],"measures":r["measures"],
                  "audio_offset_seconds":r["audio_offset_seconds"],"bpm_override":bpm_override}
            (staged/"meta.json").write_text(json.dumps(meta,ensure_ascii=False))
            record=None
            section_diagnostic=data.get("section_error_type") or "analysis_unavailable"
            if data["section_status"]=="passed":
                try:
                    raw=job/"drumscribe-sections.json"
                    require(raw.stat().st_size<=MAX_RECORD,"Invalid record")
                    score_bytes=(staged/r["musicxml"]).read_bytes()
                    timing=timing_from_score(score_bytes,{"bpm":meta["bpm"],"offset":meta["audio_offset_seconds"],"measures":meta["measures"]})
                    record=self.store.validate(json.loads(raw.read_text()),hashlib.sha256(score_bytes).hexdigest(),timing)
                except Exception as exc:
                    section_diagnostic="record_validation:"+type(exc).__name__
                    record=None
            staged.rename(self.library/item);published=True
            saved=False
            if record is not None:
                try:self.store.save(item,record,0);saved=True
                except Exception as exc:section_diagnostic="record_save:"+type(exc).__name__
            if not saved:print("Section fallback:",section_diagnostic,flush=True)
            state={"status":"completed","id":item,"sections":"suggested" if saved else "manual",
                   "measures":meta["measures"],"bpm":meta["bpm"],"bpm_override":bpm_override,"output_bytes":output_bytes,"performance":data.get("performance",{})}
            if not saved:state["section_diagnostic"]=section_diagnostic
        except Exception as exc:
            print("Experimental worker failure:",type(exc).__name__,str(exc)[:160],flush=True)
            if published:state={"status":"completed","id":item,"sections":"manual"}
        finally:
            shutil.rmtree(job,ignore_errors=True)
            with self.lock:self.state=state
    def register(self,app,authorize):
        @app.get("/api/studio",dependencies=[Depends(authorize)])
        def config():return {"experimental":True,"max_bytes":MAX_UPLOAD,"max_seconds":MAX_SECONDS,
                             "bpm_override":{"min":30,"max":300,"default":None}}
        @app.get("/api/studio/status",dependencies=[Depends(authorize)])
        def status():return self.status()
        @app.post("/api/studio/generate",dependencies=[Depends(authorize)],status_code=202)
        async def generate(request:Request,background:BackgroundTasks,title:str="Música experimental",bpm_override:str|None=None):
            # Reject invalid/ambiguous tempo before receiving an audio body.
            require(len(request.query_params.getlist("bpm_override"))<=1,"Informe apenas um BPM manual.")
            bpm_override=validate_bpm_override(bpm_override)
            require(request.headers.get("content-type","").split(";")[0] in ("audio/wav","audio/x-wav","application/octet-stream"),"Envie WAV",415)
            length=request.headers.get("content-length","")
            require(length.isascii() and length.isdigit() and len(length)<=9,"Content-Length obrigatório",411)
            require(int(length)<=MAX_UPLOAD,"Limite de 64 MiB",413)
            body=bytearray()
            async for chunk in request.stream():
                require(len(body)+len(chunk)<=MAX_UPLOAD,"Limite de 64 MiB",413);body.extend(chunk)
            require(len(body)==int(length),"Tamanho inválido")
            title=title.strip()[:100] or "Música experimental"
            item=self.start(bytes(body),title,bpm_override)
            background.add_task(self.run,item,title)
            return {"id":item,"status":"running","bpm_override":bpm_override}
        @app.get("/api/studio/media/{item}/{name}",dependencies=[Depends(authorize)])
        def media(item:str,name:str):
            self.store.score(item)
            require(name in AUDIO_NAMES|{"partitura_bateria.mid","audio_kit_bateria.zip"},"Arquivo indisponível",404)
            p=self.library/item/name
            require(p.is_file() and not p.is_symlink(),"Arquivo indisponível",404)
            return FileResponse(p,filename=name if not name.endswith(".mp3") else None,media_type="audio/mpeg" if name.endswith(".mp3") else "application/octet-stream")
