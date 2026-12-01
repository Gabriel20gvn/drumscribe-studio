"""Synthetic-only compatibility probe: no uploads, URLs, tokens or library writes."""
import json
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf
import torch
import whisper
from demucs.pretrained import get_model
from demucs.apply import apply_model
from adtof_pytorch import (calculate_n_bins, create_frame_rnn_model,
                           get_default_weights_path, load_pytorch_weights)
from adtof_pytorch.audio import create_adtof_processor


def load_models(device):
    demucs = get_model("htdemucs").eval().to(device)
    drums = create_frame_rnn_model(calculate_n_bins())
    drums = load_pytorch_weights(drums, get_default_weights_path(), strict=True).eval().to(device)
    lyrics = whisper.load_model("small", device="cpu").eval().to(device)
    return demucs, drums, lyrics


def run_probe(models, device):
    demucs, drums, lyrics = models
    times = {}
    rate = 44100
    duration = 12
    rng = np.random.default_rng(42)
    t = np.arange(rate * duration, dtype=np.float32) / rate
    phase = t % .5
    kick = .5 * np.sin(2*np.pi*(60*phase + 1 - np.exp(-25*phase))) * np.exp(-28*phase)
    snare = .22 * rng.uniform(-1,1,len(t)) * np.exp(-32*phase) * ((t*2).astype(int)%2)
    signal = np.stack([kick + snare + .05*np.sin(2*np.pi*110*t)]*2).astype(np.float32)
    x = torch.from_numpy(signal).to(device)
    ref = x.mean(0)
    std = ref.std()
    start = time.perf_counter()
    with torch.inference_mode():
        separated = apply_model(demucs, ((x-ref.mean())/std)[None],
                                device=device, shifts=1, split=True,
                                overlap=.25, progress=False)[0]
        separated = separated * std + ref.mean()
        assert separated.shape == (4,2,rate*duration)
        assert torch.isfinite(separated).all()
        stems = separated.cpu().numpy()
    times["demucs"] = round(time.perf_counter()-start,3)
    drum_index = list(demucs.sources).index("drums")
    vocal_index = list(demucs.sources).index("vocals")
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as temp:
        path = str(Path(temp)/"drums.wav")
        sf.write(path, stems[drum_index].mean(axis=0), rate, subtype="PCM_16")
        features = create_adtof_processor().process_audio(path)
        with torch.inference_mode():
            predictions = drums(torch.from_numpy(features).unsqueeze(0).to(device))
            assert predictions.numel() > 0 and torch.isfinite(predictions).all()
            shape = list(predictions.shape)
        times["adtof"] = round(time.perf_counter()-start,3)
        vocal = str(Path(temp)/"vocals.wav")
        sf.write(vocal, stems[vocal_index].T, rate, subtype="PCM_16")
        start = time.perf_counter()
        result = lyrics.transcribe(vocal, language="pt", fp16=False, word_timestamps=True)
        assert isinstance(result.get("segments"), list)
        times["whisper"] = round(time.perf_counter()-start,3)
    return {"status":"passed", "device":device, "torch":torch.__version__,
            "gpu":torch.cuda.get_device_name() if device=="cuda" else None,
            "audio_seconds":duration, "demucs_sources":list(demucs.sources),
            "adtof_shape":shape, "whisper_segments":len(result["segments"]),
            "stage_seconds":times, "total_seconds":round(sum(times.values()),3),
            "limitations":"Synthetic-only component probe, not full score generation or accuracy validation."}


if __name__ == "__main__":
    print(json.dumps(run_probe(load_models("cpu"), "cpu"), indent=2))
