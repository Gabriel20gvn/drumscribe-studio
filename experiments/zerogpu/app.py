"""Synthetic-only Gradio full-pipeline demo; explicitly not the production site."""
import os
import tempfile
import time
from pathlib import Path
import shutil
import sys

CPU_TEST = os.environ.get("DRUMSCRIBE_GRADIO_TEST_CPU") == "1"
if not CPU_TEST:
    import spaces  # before torch / CUDA imports

import gradio as gr
import numpy as np
import soundfile as sf
import torch

# In the packaged Space, the shared modules live alongside this file.
HERE = Path(__file__).resolve().parent
if not (HERE / "processor.py").is_file():
    sys.path.insert(0, str(HERE.parents[1]))

from probe_models import load_models
from processor import process_full_pipeline

DEVICE = "cpu" if CPU_TEST else "cuda"
# GPU weights are pre-positioned as required by ZeroGPU. CPU weights are
# independent and loaded only on the first CPU request to avoid unnecessary RAM.
# Keep MODELS for the existing local authenticated upload experiment.
MODELS = load_models(DEVICE)
CPU_MODELS = MODELS if CPU_TEST else None

def get_cpu_models():
    global CPU_MODELS
    if CPU_MODELS is None:
        CPU_MODELS = load_models("cpu")
    return CPU_MODELS
# Only generated, non-private artifacts are stored here.
ROOT = Path(tempfile.mkdtemp(prefix="drumscribe-gradio-"))
OUTPUTS = ROOT / "outputs"
OUTPUTS.mkdir()


def generate_synthetic():
    rate = 44100
    t = np.arange(rate * 24, dtype=np.float64) / rate
    phase = t % .5
    rng = np.random.default_rng(42)
    beat = (t * 2).astype(int)
    kick = .5 * np.sin(2*np.pi*(60*phase + 1-np.exp(-25*phase))) * np.exp(-28*phase) * (beat%2==0)
    snare = .22 * rng.uniform(-1,1,len(t)) * np.exp(-32*phase) * (beat%2==1)
    hat = .07 * rng.uniform(-1,1,len(t)) * np.exp(-95*(t%.25))
    mix = np.clip(kick + snare + hat + .05*np.sin(2*np.pi*110*t),-1,1)
    return np.column_stack([mix,mix]), rate


def generate_score(models, device):
    # Only one handler at a time. Bound retained synthetic outputs by age and count.
    now = time.time()
    old = sorted(OUTPUTS.iterdir(), key=lambda p:p.stat().st_mtime)
    for folder in old:
        if now-folder.stat().st_mtime > 600 or len(old) >= 8:
            shutil.rmtree(folder, ignore_errors=True)
            if len(old) >= 8:
                # Remove oldest until fewer than eight remain.
                old = old[1:]
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="job-", dir=ROOT) as tmp:
        job = Path(tmp)
        source = job / "synthetic.wav"
        audio, rate = generate_synthetic()
        sf.write(source, audio, rate, subtype="PCM_16")
        result = process_full_pipeline(url="", job_dir=str(job),
                  uploaded_media_path=str(source), uploaded_media_name="synthetic.wav",
                  demucs_model="htdemucs", whisper_model="small", language="pt",
                  preloaded_models=models, base_dir=None, github_token=None)
        assert result["cloud_synced"] is False
        names = [result["musicxml"], result["midi"], result["zip"],
                 result["audio_mp3"]["drums"], result["audio_mp3"]["no_drums"]]
        out = Path(tempfile.mkdtemp(prefix="score-", dir=OUTPUTS))
        try:
            for name in names:
                assert Path(name).name == name
                shutil.copy2(job/name,out/name)
        except Exception:
            shutil.rmtree(out, ignore_errors=True)
            raise
        report = {"status":"passed","device":device,"torch":torch.__version__,
                  "audio_seconds":24,"bpm":result["bpm"],"measures":result["measures"],
                  "elapsed_seconds":round(time.monotonic()-started,3),
                  "files":names,"library_written":False,
                  "limitations":"Synthetic audio only; no singing, URL, uploads or persistent library."}
        print(report,flush=True)
        return (report,*(str(out/name) for name in names))


# Initial reservation, not a measured GPU runtime.
def generate_cpu():
    started = time.monotonic()
    models = get_cpu_models()
    result = generate_score(models, "cpu")
    result[0]["mode"] = "cpu"
    result[0]["total_seconds"] = round(time.monotonic()-started,3)
    return result

def generate_gpu():
    if CPU_TEST:
        raise gr.Error("GPU indisponível neste teste local. Use o modo CPU.")
    result = generate_score(MODELS, "cuda")
    result[0]["mode"] = "gpu"
    return result

gpu_handler = generate_gpu if CPU_TEST else spaces.GPU(duration=90)(generate_gpu)

with gr.Blocks(delete_cache=(600,600)) as demo:
    gr.Markdown("# 🥁 DrumScribeStudio — protótipo de geração\nTeste isolado com áudio artificial de 24 segundos. Não envie dados reais.")
    gr.Markdown("Escolha CPU para não solicitar GPU, ou GPU para usar a cota ZeroGPU. Se a GPU estiver indisponível, selecione CPU manualmente. Apenas áudio sintético.")
    cpu_button = gr.Button("Gerar partitura — CPU", variant="primary")
    gpu_button = gr.Button("Gerar partitura — GPU")
    report = gr.JSON(label="Relatório")
    score = gr.File(label="Partitura MusicXML")
    midi = gr.File(label="MIDI")
    archive = gr.File(label="Kit ZIP")
    drums = gr.Audio(label="Bateria", type="filepath")
    backing = gr.Audio(label="Playback sem bateria", type="filepath")
    # Both modes share a single concurrency group to avoid overlapping jobs.
    results = [report,score,midi,archive,drums,backing]
    cpu_button.click(generate_cpu, inputs=[], outputs=results,
                 api_name="generate_synthetic", concurrency_id="pipeline", concurrency_limit=1)
    gpu_button.click(gpu_handler, inputs=[], outputs=results,
                 api_name="generate_gpu", concurrency_id="pipeline", concurrency_limit=1)

if __name__ == "__main__":
    demo.queue(max_size=2).launch(server_name="127.0.0.1" if CPU_TEST else "0.0.0.0",
                                  server_port=7860, share=False,
                                  allowed_paths=[str(OUTPUTS)])
