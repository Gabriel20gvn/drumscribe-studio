"""Authenticated local upload prototype. Not a public Space entrypoint."""
import os
import tempfile
from pathlib import Path
import shutil
import time

# Set a dedicated temporary cache before Gradio is imported.
if os.environ.get("DRUMSCRIBE_GRADIO_TEST_CPU") != "1":
    raise RuntimeError("Upload prototype is local CPU only until remote privacy is validated")
USER = os.environ.get("DRUMSCRIBE_UPLOAD_USER", "")
PASSWORD = os.environ.get("DRUMSCRIBE_UPLOAD_PASSWORD", "")
if not USER or len(PASSWORD) < 24:
    raise RuntimeError("Set private test credentials via environment")
ROOT = Path(tempfile.mkdtemp(prefix="drumscribe-private-upload-"))
CACHE = ROOT / "cache"
CACHE.mkdir()
os.environ["GRADIO_TEMP_DIR"] = str(CACHE)
import gradio as gr
import soundfile as sf
from app import MODELS
from processor import process_full_pipeline

MAX_BYTES = 16 * 1024 * 1024
MAX_SECONDS = 60
OUTPUTS = ROOT / "outputs"
OUTPUTS.mkdir()


def validate_wav(path):
    if not path:
        raise ValueError("Envie um arquivo WAV")
    p = Path(path).resolve(strict=True)
    if not p.is_relative_to(CACHE.resolve()) or not p.is_file():
        raise ValueError("Arquivo fora do cache autorizado")
    if p.suffix.lower() != ".wav" or p.stat().st_size > MAX_BYTES:
        raise ValueError("Somente WAV de até 16 MiB")
    info = sf.info(str(p))
    if (info.format != "WAV" or info.subtype != "PCM_16"
            or info.channels not in (1, 2) or not 8000 <= info.samplerate <= 48000
            or not 0 < info.frames <= info.samplerate * MAX_SECONDS):
        raise ValueError("Use WAV PCM 16 bits, mono/estéreo, até 60 segundos e 48 kHz")
    return p, info.frames / info.samplerate


def generate_upload(path):
    try:
        p, duration = validate_wav(path)
    except (ValueError, OSError, RuntimeError):
        raise gr.Error("Arquivo inválido. Use WAV PCM 16 bits, até 16 MiB e 60 segundos.") from None
    # One queued request at a time. Keep at most two result directories.
    old = sorted(OUTPUTS.iterdir(), key=lambda d: d.stat().st_mtime)
    for folder in old:
        if time.time()-folder.stat().st_mtime > 600:
            shutil.rmtree(folder, ignore_errors=True)
    old = sorted(OUTPUTS.iterdir(), key=lambda d: d.stat().st_mtime)
    for folder in old[:-1]:
        shutil.rmtree(folder, ignore_errors=True)
    start = time.monotonic()
    with tempfile.TemporaryDirectory(dir=ROOT, prefix="job-") as tmp:
        job = Path(tmp)
        source = job / "input.wav"
        shutil.copyfile(p,source)
        # No original filename or user credentials reach processor or reports.
        result = process_full_pipeline(url="", job_dir=str(job),
            uploaded_media_path=str(source), uploaded_media_name="audio.wav",
            preloaded_models=MODELS, base_dir=None, github_token=None)
        assert result["cloud_synced"] is False
        names = [result["musicxml"],result["midi"],result["zip"],
                 *[result["audio_mp3"][key] for key in ("drums","no_drums","vocals","bass","other")]]
        output = Path(tempfile.mkdtemp(prefix="result-",dir=OUTPUTS))
        try:
            for name in names:
                assert Path(name).name == name
                shutil.copyfile(job/name,output/name)
        except Exception:
            shutil.rmtree(output,ignore_errors=True)
            raise
    report = {"status":"completed","audio_seconds":duration,"bpm":result["bpm"],
              "measures":result["measures"],"audio_offset_seconds":result["audio_offset_seconds"],
              "elapsed_seconds":round(time.monotonic()-start,3),"library_written":False}
    return (report,*(str(output/name) for name in names))


with gr.Blocks(delete_cache=(60,600)) as demo:
    gr.Markdown("# DrumScribeStudio — upload local privado\nProtótipo: use somente arquivos de teste autorizados.")
    audio = gr.File(label="WAV PCM 16 bits",file_types=[".wav"],type="filepath")
    run = gr.Button("Gerar partitura")
    outputs = [gr.JSON(label="Relatório")] + [gr.File(label=label) for label in
        ("MusicXML","MIDI","ZIP","Bateria","Playback","Voz","Baixo","Outros")]
    run.click(generate_upload,[audio],outputs,api_name="generate_upload",concurrency_limit=1)

if __name__ == "__main__":
    demo.queue(max_size=2).launch(server_name="127.0.0.1",server_port=7860,share=False,
        auth=(USER,PASSWORD),max_file_size=MAX_BYTES,
        allowed_paths=[str(OUTPUTS)])
