import os
import re
import glob
import json
import math
import time
import uuid
import base64
import shutil
import zipfile
import subprocess
import struct
import xml.etree.ElementTree as ET
from xml.dom import minidom
from typing import Callable, Optional, Dict, Any, List

import requests
import numpy as np
import soundfile as sf
import librosa
from scipy.signal import butter, sosfilt
import yt_dlp
import whisper
from music21 import stream, note, chord, meter, tempo, metadata
import torch
from adtof_pytorch import (
    calculate_n_bins, create_frame_rnn_model, get_default_weights_path,
    load_pytorch_weights, PeakPicker, FRAME_RNN_THRESHOLDS, LABELS_5,
)
from adtof_pytorch.audio import create_adtof_processor
from drum_timing import first_drum_beat_origin, BarTempoMap, prefer_dynamic_clock


def sanitize_filename(name: str) -> str:
    clean = re.sub(r'[\\/*?:"<>|]', "", name).strip()
    return clean[:80] if clean else "musica_drumscribe"


def get_library_root(base_dir: str) -> str:
    drive_root = "/content/drive/MyDrive"
    if os.path.isdir(drive_root):
        lib_dir = os.path.join(drive_root, "DrumScribe_Biblioteca")
    else:
        lib_dir = os.path.join(base_dir, "library")
    os.makedirs(lib_dir, exist_ok=True)
    return lib_dir


def run_ffmpeg_convert(input_path: str, output_path: str, bitrate: str = "160k"):
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", input_path,
        "-b:a", bitrate,
        output_path
    ]
    subprocess.run(cmd, check=True)


def convert_uploaded_to_wav(input_path: str, job_dir: str, original_name: str) -> tuple[str, str]:
    wav_path = os.path.join(job_dir, "raw_audio.wav")
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-i", input_path,
        "-ar", "44100",
        "-ac", "2",
        "-acodec", "pcm_s16le",
        wav_path
    ]
    subprocess.run(cmd, check=True)
    base_title = os.path.splitext(original_name)[0]
    return wav_path, sanitize_filename(base_title)


def _download_with_pytubefix(url: str, job_dir: str) -> tuple[str, str]:
    from pytubefix import YouTube

    wav_path = os.path.join(job_dir, "raw_audio.wav")
    last_err = None

    for client_name in ["ANDROID_VR", "IOS", "TV", "MWEB", "WEB"]:
        try:
            yt = YouTube(url, client=client_name)
            title = sanitize_filename(yt.title or "musica_youtube")
            audio_stream = (
                yt.streams.filter(only_audio=True).order_by("abr").desc().first()
                or yt.streams.order_by("resolution").asc().first()
            )
            if not audio_stream:
                continue

            temp_media = audio_stream.download(output_path=job_dir, filename="raw_ptf_media")
            cmd = [
                "ffmpeg", "-y", "-loglevel", "error",
                "-i", temp_media,
                "-ar", "44100",
                "-ac", "2",
                "-acodec", "pcm_s16le",
                wav_path
            ]
            subprocess.run(cmd, check=True)
            if os.path.exists(temp_media):
                os.remove(temp_media)
            if os.path.exists(wav_path):
                return wav_path, title
        except Exception as exc:
            last_err = exc
            continue

    raise RuntimeError(f"Fallback pytubefix falhou: {last_err}")


def _is_region_restricted_error(error: Exception) -> bool:
    message = str(error).lower()
    return any(phrase in message for phrase in (
        "not available in your country",
        "not made this video available in your country",
        "not available in your region",
        "geo-restricted",
        "geo restricted",
    ))


def download_youtube_wav(url: str, job_dir: str, cookies_path: Optional[str] = None) -> tuple[str, str]:
    raw_template = os.path.join(job_dir, "raw_audio.%(ext)s")

    drive_cookies = "/content/drive/MyDrive/cookies.txt"
    effective_cookies = cookies_path if (cookies_path and os.path.exists(cookies_path)) else (
        drive_cookies if os.path.exists(drive_cookies) else None
    )

    attempts = [
        {"clients": None, "format": "bestaudio/best"},
        {"clients": ["android_vr", "tv"], "format": "bestaudio/best"},
        {"clients": ["ios", "mweb"], "format": "bestaudio/best"},
        {"clients": ["web_safari", "web"], "format": "best/bestaudio"},
    ]

    region_restricted = False
    title = "musica_youtube"

    for attempt in attempts:
        for old_file in glob.glob(os.path.join(job_dir, "raw_audio.*")):
            try:
                os.remove(old_file)
            except OSError:
                pass

        ydl_opts: Dict[str, Any] = {
            "outtmpl": raw_template,
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "nocheckcertificate": True,
            "geo_bypass": True,
            "remote_components": ["ejs:github"],
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "wav",
            }],
            "postprocessor_args": [
                "-ar", "44100",
                "-ac", "2",
                "-acodec", "pcm_s16le"
            ],
        }

        if attempt["format"]:
            ydl_opts["format"] = attempt["format"]

        if attempt["clients"]:
            ydl_opts["extractor_args"] = {
                "youtube": {
                    "player_client": attempt["clients"]
                }
            }

        if effective_cookies:
            ydl_opts["cookiefile"] = effective_cookies

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                title = sanitize_filename(info.get("title", "musica_youtube"))
            wav_path = os.path.join(job_dir, "raw_audio.wav")
            if os.path.exists(wav_path):
                return wav_path, title
        except Exception as exc:
            region_restricted = region_restricted or _is_region_restricted_error(exc)
            continue

    if region_restricted:
        raise RuntimeError(
            "Este vídeo não está disponível na região do servidor do Colab. "
            "Para gerar a partitura, envie um arquivo de áudio/vídeo pelo campo 'Ou envie um arquivo' "
            "ou escolha outro link disponível nessa região. Cookies não removem essa restrição."
        )

    try:
        return _download_with_pytubefix(url, job_dir)
    except Exception:
        raise RuntimeError(
            "Não foi possível obter o áudio deste link no servidor. "
            "Tente outro link ou envie um arquivo de áudio/vídeo pelo campo 'Ou envie um arquivo'."
        )


def separate_with_demucs(wav_path: str, job_dir: str, model: str = "htdemucs", preloaded=None) -> Dict[str, str]:
    stems_root = os.path.join(job_dir, "stems_out")
    os.makedirs(stems_root, exist_ok=True)

    cmd = [
        "demucs",
        "-n", model,
        "-o", stems_root,
        wav_path
    ]
    track_dir = os.path.join(stems_root, model, "raw_audio")
    if preloaded is None:
        subprocess.run(cmd, check=True)
    else:
        # Experimental in-process path; keep default CLI behavior unchanged.
        from demucs.apply import apply_model
        from demucs.audio import AudioFile, save_audio
        device = next(preloaded.parameters()).device
        if preloaded.samplerate != 44100:
            raise ValueError("Unexpected model sample rate")
        wav = AudioFile(wav_path).read(streams=0, samplerate=preloaded.samplerate, channels=preloaded.audio_channels)
        ref = wav.mean(0)
        std = ref.std()
        if not torch.isfinite(std) or std.item() <= 0:
            raise ValueError("Invalid or silent audio")
        if os.environ.get("DRUMSCRIBE_BOUNDED_AUDIO") == "1":
            # Preserve subtraction/division order while avoiding two full waveform copies.
            mean = ref.mean()
            wav.sub_(mean).div_(std)
            del ref
        else:
            mean = ref.mean()
            wav = (wav - mean) / std
        with torch.inference_mode():
            sources = apply_model(preloaded, wav[None], device=device, shifts=1,
                                  split=True, overlap=.25, progress=False)[0]
        if os.environ.get("DRUMSCRIBE_BOUNDED_AUDIO") == "1":
            # apply_model returns inference tensors; mutate only in inference mode.
            with torch.inference_mode():
                sources = sources.cpu()
                sources.mul_(std).add_(mean)
            del wav
        else:
            sources = sources.cpu() * std + ref.mean()
        os.makedirs(track_dir, exist_ok=True)
        for source, name in zip(sources, preloaded.sources):
            save_audio(source, os.path.join(track_dir, f"{name}.wav"),
                       samplerate=preloaded.samplerate, clip="rescale",
                       as_float=False, bits_per_sample=16)
    stems = {}
    for part in ["drums", "vocals", "bass", "other"]:
        p = os.path.join(track_dir, f"{part}.wav")
        if os.path.exists(p):
            dest = os.path.join(job_dir, f"{part}.wav")
            shutil.copy2(p, dest)
            stems[part] = dest

    if os.environ.get("DRUMSCRIBE_BOUNDED_AUDIO") == "1":
        # Two passes preserve the original global peak normalization and float64 sum.
        from contextlib import ExitStack
        paths = [stems[p] for p in ("vocals", "bass", "other") if p in stems]
        if paths:
            with ExitStack() as stack:
                readers = [stack.enter_context(sf.SoundFile(p)) for p in paths]
                sr = readers[-1].samplerate
                if any(r.samplerate != sr or r.channels != readers[0].channels for r in readers):
                    raise ValueError("Incompatible playback stems")
                remaining = min(len(r) for r in readers)
                def blocks():
                    for r in readers:
                        r.seek(0)
                    for offset in range(0, remaining, 65536):
                        count = min(65536, remaining - offset)
                        yield sum(r.read(count, dtype="float64", always_2d=True) for r in readers)
                peak = max((float(np.max(np.abs(b))) for b in blocks()), default=0.0)
                no_drums_wav = os.path.join(job_dir, "playback_sem_bateria.wav")
                with sf.SoundFile(no_drums_wav, mode="w", samplerate=sr,
                                  channels=readers[0].channels, subtype="PCM_16") as out:
                    for block in blocks():
                        out.write(block / peak * 0.95 if peak > 0.99 else block)
                stems["no_drums"] = no_drums_wav
    else:
        playback_arrays = []
        sr = 44100
        for part in ["vocals", "bass", "other"]:
            if part in stems:
                data, sr = sf.read(stems[part], always_2d=True)
                playback_arrays.append(data)

        if playback_arrays:
            min_len = min(arr.shape[0] for arr in playback_arrays)
            mix = sum(arr[:min_len] for arr in playback_arrays)
            peak = np.max(np.abs(mix))
            if peak > 0.99:
                mix = mix / peak * 0.95
            no_drums_wav = os.path.join(job_dir, "playback_sem_bateria.wav")
            sf.write(no_drums_wav, mix, sr, subtype="PCM_16")
            stems["no_drums"] = no_drums_wav

    mp3_stems = {}
    for key, wpath in stems.items():
        mp3_path = os.path.join(job_dir, f"{key}.mp3")
        run_ffmpeg_convert(wpath, mp3_path, bitrate="160k")
        mp3_stems[key] = os.path.basename(mp3_path)

    return {"wav": stems, "mp3": mp3_stems}


def _research_tom_threshold_candidates(activations, valid_start, valid_end, chunk_offset):
    """Evaluate only the tom channel on identical model activations, no extra inference."""
    tom_index = LABELS_5.index(47)
    tom = activations[..., tom_index:tom_index+1]
    thresholds = (.20, .26, .32, .38, .44)
    return {
        f"{threshold:.2f}": [float(chunk_offset+t)
                              for t in PeakPicker(thresholds=[threshold], fps=100).pick(tom, labels=[47])[0][47]
                              if valid_start <= chunk_offset+t < valid_end]
        for threshold in thresholds
    }


def _transcribe_drum_events_adtof(drums_wav: str, job_dir: str, preloaded=None) -> Dict[str, List[float]]:
    """Run the trained five-class model in bounded chunks of the Demucs drum stem."""
    weights_path = get_default_weights_path()
    if not weights_path or not os.path.isfile(weights_path):
        raise RuntimeError("Pesos do ADTOF ausentes. Instale adtof-pytorch no ambiente do Colab.")

    if preloaded is None:
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model = create_frame_rnn_model(calculate_n_bins())
        model = load_pytorch_weights(model, weights_path, strict=True)
        model.eval().to(device)
    else:
        model = preloaded
        device = next(model.parameters()).device
    picker = PeakPicker(thresholds=FRAME_RNN_THRESHOLDS, fps=100)
    processor = create_adtof_processor()
    pitch_to_piece = {35: "kick", 38: "snare", 47: "tom", 42: "hihat", 49: "crash"}
    events: Dict[str, List[float]] = {piece: [] for piece in pitch_to_piece.values()}
    chunk_file = os.path.join(job_dir, "adtof_chunk.wav")
    tom_sweep = (os.environ.get("DRUMSCRIBE_RESEARCH_ONLY") == "1" and
                 os.environ.get("DRUMSCRIBE_TOM_SWEEP") == "1")
    tom_candidates = {key: [] for key in ("0.20", "0.26", "0.32", "0.38", "0.44")} if tom_sweep else None

    try:
        with sf.SoundFile(drums_wav) as audio:
            sr = audio.samplerate
            chunk_frames = 20 * sr
            margin_frames = sr
            for start in range(0, len(audio), chunk_frames):
                read_start = max(0, start - margin_frames)
                read_end = min(len(audio), start + chunk_frames + margin_frames)
                audio.seek(read_start)
                data = audio.read(read_end - read_start, dtype="float32", always_2d=True)
                sf.write(chunk_file, data.mean(axis=1), sr, subtype="PCM_16")
                features = processor.process_audio(chunk_file)
                with torch.inference_mode():
                    activations = model(torch.from_numpy(features).unsqueeze(0).to(device)).cpu().numpy()
                picked = picker.pick(activations, labels=LABELS_5)[0]
                valid_start = start / sr
                valid_end = min(len(audio), start + chunk_frames) / sr
                chunk_offset = read_start / sr
                if tom_candidates is not None:
                    for key, times in _research_tom_threshold_candidates(
                            activations, valid_start, valid_end, chunk_offset).items():
                        tom_candidates[key].extend(times)
                for pitch, times in picked.items():
                    for relative_time in times:
                        absolute_time = chunk_offset + relative_time
                        if valid_start <= absolute_time < valid_end:
                            events[pitch_to_piece[pitch]].append(absolute_time)
    finally:
        if os.path.exists(chunk_file):
            os.remove(chunk_file)
    if tom_candidates is not None:
        if sorted(tom_candidates["0.32"]) != sorted(events["tom"]):
            raise RuntimeError("Tom threshold baseline differs from standard ADTOF")
        with open(os.path.join(job_dir, "research_tom_thresholds.json"), "w", encoding="utf-8") as diagnostic:
            json.dump(tom_candidates, diagnostic, separators=(",", ":"))
    return events


def _refine_bpm_from_beats(tempo_estimate: float, beat_times: np.ndarray) -> float:
    """Average tracked beat intervals to remove librosa's discrete tempo-bin error."""
    if not np.isfinite(tempo_estimate) or tempo_estimate <= 0 or len(beat_times) < 12:
        return tempo_estimate
    expected_interval = 60.0 / tempo_estimate
    intervals = np.diff(beat_times)
    regular = intervals[
        (intervals >= expected_interval * 0.8)
        & (intervals <= expected_interval * 1.2)
    ]
    if len(regular) < 10 or len(regular) < len(intervals) * 0.5:
        return tempo_estimate
    refined = 60.0 / float(np.mean(regular))
    if abs(refined - tempo_estimate) > tempo_estimate * 0.08:
        return tempo_estimate
    nearest_integer = round(refined)
    return float(nearest_integer if abs(refined - nearest_integer) < 0.05 else round(refined, 2))


def _detect_ghost_snare_times(
    y: np.ndarray, sr: int, snare_times: List[float], crash_times: List[float]
) -> set[float]:
    """Flag exceptionally quiet detected snares, relative to nearby snare hits."""
    if len(snare_times) < 8:
        return set()
    snare_band = sosfilt(
        butter(4, [180, 3000], btype="bandpass", fs=sr, output="sos"), y
    )
    times = np.asarray(snare_times, dtype=float)
    energy = np.zeros(len(times), dtype=float)
    for index, hit_time in enumerate(times):
        start = max(0, int((hit_time - 0.015) * sr))
        end = min(len(snare_band), int((hit_time + 0.065) * sr))
        if end > start:
            segment = snare_band[start:end]
            energy[index] = float(np.sqrt(np.mean(segment * segment)))

    ghosts: set[float] = set()
    global_reference = float(np.percentile(energy, 85))
    for index, hit_time in enumerate(times):
        nearby = energy[np.abs(times - hit_time) <= 12.0]
        reference = float(np.percentile(nearby, 85)) if len(nearby) >= 6 else global_reference
        if reference <= 0 or energy[index] >= reference * 0.35:
            continue
        if any(abs(hit_time - crash_time) <= 0.04 for crash_time in crash_times):
            continue
        ghosts.add(float(hit_time))
    return ghosts


def _build_drum_musicxml(
    title: str,
    bpm: float,
    measures_events: List[List[tuple[int, set]]],
    lyrics_by_measure: Dict[int, List[str]],
    audio_offset_seconds: float = 0.0,
    subdivisions: int = 4,
    measure_grids=None,
    measure_bpms=None,
    dynamic_clock_report=None,
) -> str:
    """
    MusicXML 3.1 com numeração MIDI 1-based (GM MIDI + 1):
    37 = Bumbo (Bass Drum 1), 39 = Caixa (Acoustic Snare),
    43 = Chimbal (Closed Hi-Hat), 48 = Tom (Low-Mid Tom), 50 = Crash (Crash Cymbal 1).
    """
    if subdivisions not in (4, 12):
        raise ValueError("Unsupported experimental score grid")
    if measure_bpms is not None and (len(measure_bpms) != len(measures_events) or any(
        not math.isfinite(v) or v <= 0 for v in measure_bpms
    )):
        raise ValueError("Invalid per-measure tempo")
    if measure_grids is None:
        measure_grids = [subdivisions] * len(measures_events)
    if len(measure_grids) != len(measures_events) or any(
        g not in (4, 12) or subdivisions % g for g in measure_grids
    ):
        raise ValueError("Invalid per-measure score grid")
    for events, local_grid in zip(measures_events, measure_grids):
        if any(d <= 0 for d, _ in events) or sum(d for d, _ in events) != 4 * local_grid:
            raise ValueError("Invalid measure duration for score grid")
    score = ET.Element("score-partwise", version="3.1")
    work = ET.SubElement(score, "work")
    ET.SubElement(work, "work-title").text = title

    identification = ET.SubElement(score, "identification")
    creator = ET.SubElement(identification, "creator", type="composer")
    creator.text = "DrumScribe AI (Demucs + ADTOF + Whisper)"
    miscellaneous = ET.SubElement(identification, "miscellaneous")
    ET.SubElement(miscellaneous, "miscellaneous-field", name="drumscribe-audio-offset-seconds").text = f"{audio_offset_seconds:.3f}"
    if dynamic_clock_report is not None:
        ET.SubElement(miscellaneous, "miscellaneous-field", name="drumscribe-dynamic-clock").text = json.dumps(dynamic_clock_report, separators=(",", ":"))

    part_list = ET.SubElement(score, "part-list")
    score_part = ET.SubElement(part_list, "score-part", id="P1")
    ET.SubElement(score_part, "part-name").text = "Bateria"

    instruments = [
        ("P1-I37", "Bass Drum 1", 37),
        ("P1-I39", "Acoustic Snare", 39),
        ("P1-I43", "Closed Hi-Hat", 43),
        ("P1-I48", "Low-Mid Tom", 48),
        ("P1-I50", "Crash Cymbal 1", 50),
    ]
    for inst_id, inst_name, midi_num in instruments:
        si = ET.SubElement(score_part, "score-instrument", id=inst_id)
        ET.SubElement(si, "instrument-name").text = inst_name
        mi = ET.SubElement(score_part, "midi-instrument", id=inst_id)
        ET.SubElement(mi, "midi-channel").text = "10"
        ET.SubElement(mi, "midi-program").text = "1"
        ET.SubElement(mi, "midi-unpitched").text = str(midi_num)

    part = ET.SubElement(score, "part", id="P1")

    piece_spec = {
        "kick":  ("F", "4", "normal", "P1-I37"),
        "snare": ("C", "5", "normal", "P1-I39"),
        "snare_ghost": ("C", "5", "normal", "P1-I39"),
        "tom":   ("E", "5", "normal", "P1-I48"),
        "hihat": ("G", "5", "x",      "P1-I43"),
        "crash": ("A", "5", "x",      "P1-I50"),
    }

    dur_type_map = {
        16: ("whole", None),
        12: ("half", "dot"),
        8:  ("half", None),
        6:  ("quarter", "dot"),
        4:  ("quarter", None),
        3:  ("eighth", "dot"),
        2:  ("eighth", None),
        1:  ("16th", None),
    }

    def add_triplet_time(n_el):
        tm = ET.SubElement(n_el, "time-modification")
        ET.SubElement(tm, "actual-notes").text = "3"
        ET.SubElement(tm, "normal-notes").text = "2"
        ET.SubElement(tm, "normal-type").text = "32nd"

    def add_triplet_group(n_el, position):
        if position % 3 in (0, 2):
            notation = ET.SubElement(n_el, "notations")
            ET.SubElement(notation, "tuplet", type="start" if position % 3 == 0 else "stop", number="1")

    def append_voice(measure, hits_by_step: Dict[int, set], voice_number: int, stem: str, local_grid: int):
        measure_steps = 4 * local_grid
        scale = subdivisions // local_grid
        positions = sorted(hits_by_step)
        position = 0
        while position < measure_steps:
            following = next((step for step in positions if step > position), measure_steps)
            span = following - position
            if local_grid == 12:
                # Explicit 32nd-note triplets: three slots occupy one sixteenth.
                dur_steps, note_type, dot_flag = 1, "32nd", None
            else:
                dur_steps = next(steps for steps in dur_type_map if steps <= span)
                note_type, dot_flag = dur_type_map[dur_steps]
            hits = hits_by_step.get(position, set())
            if not hits:
                n_el = ET.SubElement(measure, "note")
                ET.SubElement(n_el, "rest")
                ET.SubElement(n_el, "duration").text = str(dur_steps * scale)
                ET.SubElement(n_el, "voice").text = str(voice_number)
                ET.SubElement(n_el, "type").text = note_type
                if dot_flag:
                    ET.SubElement(n_el, "dot")
                if local_grid == 12:
                    add_triplet_time(n_el)
                    add_triplet_group(n_el, position)
            else:
                ordered = [p for p in ["kick", "snare", "snare_ghost", "tom", "hihat", "crash"] if p in hits]
                for idx_h, piece in enumerate(ordered):
                    step, octave, nhead, inst_id = piece_spec[piece]
                    n_el = ET.SubElement(measure, "note")
                    if idx_h:
                        ET.SubElement(n_el, "chord")
                    unp = ET.SubElement(n_el, "unpitched")
                    ET.SubElement(unp, "display-step").text = step
                    ET.SubElement(unp, "display-octave").text = octave
                    ET.SubElement(n_el, "duration").text = str(dur_steps * scale)
                    ET.SubElement(n_el, "instrument", id=inst_id)
                    ET.SubElement(n_el, "voice").text = str(voice_number)
                    ET.SubElement(n_el, "type").text = note_type
                    if dot_flag:
                        ET.SubElement(n_el, "dot")
                    if local_grid == 12:
                        add_triplet_time(n_el)
                    ET.SubElement(n_el, "stem").text = stem
                    head = ET.SubElement(n_el, "notehead")
                    head.text = nhead
                    if piece == "snare_ghost":
                        head.set("parentheses", "yes")
                    if local_grid == 12 and idx_h == 0:
                        add_triplet_group(n_el, position)
            position += dur_steps

    for m_idx, events in enumerate(measures_events):
        local_grid = measure_grids[m_idx]
        measure = ET.SubElement(part, "measure", number=str(m_idx + 1))
        if m_idx == 0:
            attrs = ET.SubElement(measure, "attributes")
            ET.SubElement(attrs, "divisions").text = str(subdivisions)
            time_el = ET.SubElement(attrs, "time")
            ET.SubElement(time_el, "beats").text = "4"
            ET.SubElement(time_el, "beat-type").text = "4"
            clef_el = ET.SubElement(attrs, "clef")
            ET.SubElement(clef_el, "sign").text = "percussion"
            ET.SubElement(clef_el, "line").text = "2"

        if m_idx == 0 or (measure_bpms is not None and measure_bpms[m_idx] != measure_bpms[m_idx-1]):
            bar_bpm = bpm if measure_bpms is None else measure_bpms[m_idx]
            direction = ET.SubElement(measure, "direction", placement="above")
            dir_type = ET.SubElement(direction, "direction-type")
            metronome = ET.SubElement(dir_type, "metronome")
            ET.SubElement(metronome, "beat-unit").text = "quarter"
            ET.SubElement(metronome, "per-minute").text = str(bar_bpm)
            ET.SubElement(direction, "sound", tempo=str(bar_bpm))

        if m_idx in lyrics_by_measure and lyrics_by_measure[m_idx]:
            frase = " ".join(lyrics_by_measure[m_idx])
            direction = ET.SubElement(measure, "direction", placement="above")
            dir_type = ET.SubElement(direction, "direction-type")
            words = ET.SubElement(dir_type, "words", **{"font-style": "italic", "font-size": "9"})
            words.text = frase

        cymbals: Dict[int, set] = {}
        kit: Dict[int, set] = {}
        position = 0
        for dur_steps, hits in events:
            upper = hits.intersection({"hihat", "crash"})
            lower = hits.intersection({"kick", "snare", "snare_ghost", "tom"})
            if upper:
                cymbals[position] = upper
            if lower:
                kit[position] = lower
            position += dur_steps

        if cymbals:
            append_voice(measure, cymbals, 1, "up", local_grid)
            if kit:
                backup = ET.SubElement(measure, "backup")
                ET.SubElement(backup, "duration").text = str(4 * subdivisions)
                append_voice(measure, kit, 2, "down", local_grid)
        else:
            append_voice(measure, kit, 1, "down", local_grid)

    rough = ET.tostring(score, encoding="utf-8")
    parsed = minidom.parseString(rough)
    return parsed.toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")


def _write_triplet_drum_midi(path, bpm, measures_events, measure_bpms=None):
    """Research-only MIDI: exact 1/12-quarter ticks, GM percussion channel 10."""
    ppq = 480
    ticks_per_slot = ppq // 12
    pitch = {"kick": 36, "snare": 38, "snare_ghost": 38, "tom": 47,
             "hihat": 42, "crash": 49}

    def vlq(value):
        result = [value & 127]
        while value >> 7:
            value >>= 7
            result.append((value & 127) | 128)
        return bytes(reversed(result))

    if measure_bpms is not None and (len(measure_bpms) != len(measures_events) or any(
        not math.isfinite(v) or v <= 0 or not 1 <= round(60_000_000 / v) <= 0xffffff
        for v in measure_bpms
    )):
        raise ValueError("Invalid per-measure MIDI tempo")
    initial_bpm = bpm if measure_bpms is None else measure_bpms[0]
    track = bytearray(b"\x00\xff\x51\x03" + round(60_000_000 / initial_bpm).to_bytes(3, "big"))
    track.extend(b"\x00\xff\x58\x04\x04\x02\x18\x08")
    timeline = []
    position = 0
    for i, events in enumerate(measures_events):
        if i and measure_bpms is not None and measure_bpms[i] != measure_bpms[i-1]:
            timeline.append((position, -1, round(60_000_000 / measure_bpms[i])))
        for duration, hits in events:
            for key in sorted({pitch[piece] for piece in hits}):
                timeline.append((position, 1, key))
                timeline.append((position + duration * ticks_per_slot, 0, key))
            position += duration * ticks_per_slot
    previous = 0
    for tick, on, key in sorted(timeline):
        track.extend(vlq(tick - previous))
        if on == -1:
            track.extend(b"\xff\x51\x03" + key.to_bytes(3, "big"))
        else:
            track.extend(bytes((0x99 if on else 0x89, key, 80 if on else 0)))
        previous = tick
    track.extend(vlq(position - previous) + b"\xff\x2f\x00")
    with open(path, "wb") as f:
        f.write(b"MThd" + struct.pack(">IHHH", 6, 0, 1, ppq))
        f.write(b"MTrk" + struct.pack(">I", len(track)) + track)


def _choose_research_score_grid(drum_events, origin, bpm, min_onsets=32):
    """Conservative track-wide opt-in heuristic, not a genre classifier.

    Prefer the straight grid unless a substantial fraction of distinct
    detected onsets benefits from finer timing. No reference annotations.
    """
    beat = 60.0 / bpm
    onsets = sorted({round(float(t), 3) for times in drum_events.values() for t in times
                     if math.isfinite(float(t)) and float(t) >= origin})
    if len(onsets) < min_onsets:
        return 4
    improved = 0
    recovered = 0
    # Use the same 25 ms temporal-resolution target for every tempo.
    # These residuals are relative to detector onsets, NOT ground truth.
    for t in onsets:
        q = (t - origin) / beat
        error4 = abs(q - round(q * 4) / 4)
        error12 = abs(q - round(q * 12) / 12)
        if error4 - error12 >= 1 / 24 - 1e-9:
            improved += 1
        if error4 * beat > .025 and error12 * beat <= .025 and (error4 - error12) * beat >= .010:
            recovered += 1
    # Retain the original rhythm signal; also allow a finer grid when it
    # recovers a meaningful share of onsets outside the timing budget.
    # The complexity penalty is fixed, independent of genre and annotation.
    return 12 if improved / len(onsets) >= .25 or recovered / len(onsets) >= .15 else 4


def _refine_research_grid_origin(drum_events, origin, bpm):
    """Fit a small, constant phase correction from detector onsets only.

    Train on the early half and require independent improvement on the
    late half. Keep BPM, bar numbering and the export clock unchanged.
    This is a timing-residual heuristic, not a ground-truth accuracy score.
    """
    if not math.isfinite(origin) or origin < 0 or not math.isfinite(bpm) or bpm <= 0:
        return origin
    beat = 60.0 / bpm
    fine_step = beat / 12
    onsets = sorted({round(float(t), 3) for times in drum_events.values() for t in times
                     if math.isfinite(float(t)) and t >= origin - .05
                     and round((t - origin) / fine_step) >= 0})
    if len(onsets) < 32 or onsets[-1] - onsets[0] < 8 * beat:
        return origin
    midpoint = (onsets[0] + onsets[-1]) / 2
    early = [t for t in onsets if t < midpoint]
    late = [t for t in onsets if t >= midpoint]
    if min(len(early), len(late)) < 16:
        return origin
    step = beat / _choose_research_score_grid(drum_events, origin, bpm)

    def mean_error(times, phase):
        return sum(abs((t - phase) - round((t - phase) / step) * step)
                   for t in times) / len(times)

    # Limit the correction to 25 ms and to less than half a fine slot.
    # Do not discard a previously representable initial onset.
    limit_ms = min(25, int(fine_step * 500))
    candidates = [origin]
    for ms in range(-limit_ms, limit_ms + 1):
        phase = round(origin + ms / 1000, 3)
        if phase >= 0 and abs(phase - origin) <= .025 and round((onsets[0] - phase) / fine_step) >= 0:
            candidates.append(phase)
    best = min(candidates, key=lambda phase: (mean_error(early, phase), abs(phase - origin)))
    if (mean_error(early, origin) - mean_error(early, best) >= .003
            and mean_error(late, origin) - mean_error(late, best) >= .003):
        return best
    return origin


def _choose_research_measure_grids(drum_events, origin, bpm, total_measures):
    """Select local grids without annotations; keep a fixed track tempo and phase."""
    bar_seconds = 240.0 / bpm
    by_measure = [{} for _ in range(total_measures)]
    for piece, times in drum_events.items():
        for t in times:
            t = float(t)
            if math.isfinite(t) and t >= origin - 0.05:
                fine_step = round((t - origin) / (bar_seconds / 48))
                if 0 <= fine_step < total_measures * 48:
                    by_measure[fine_step // 48].setdefault(piece, []).append(t)
    # Use the validated track-wide selector as a resolution floor. A fine
    # track may use simpler notation only where its quantized onsets do not
    # move at all. A sparse measure is not evidence for changing the rhythm.
    baseline = _choose_research_score_grid(drum_events, origin, bpm)
    if baseline == 12:
        step_seconds = 60.0 / bpm / 12
        grids = [4] * total_measures
        for events in by_measure:
            for times in events.values():
                for t in times:
                    step = round((t - origin) / step_seconds)
                    if 0 <= step < total_measures * 48 and step % 3:
                        grids[step // 48] = 12
        return grids
    return [_choose_research_score_grid(events, origin, bpm, min_onsets=8)
            for events in by_measure]


def _release_pre_whisper_cache(job_dir):
    """Best-effort Linux cache advice for finished, job-local non-vocal inputs."""
    if not (hasattr(os, "posix_fadvise") and hasattr(os, "POSIX_FADV_DONTNEED")):
        return
    # Do not touch the active vocal input, model files or persistent library.
    names = ("upload.wav", "raw_audio.wav", "drums.wav", "bass.wav", "other.wav",
             "playback_sem_bateria.wav", "drums.mp3", "bass.mp3", "other.mp3",
             "no_drums.mp3")
    # The default Demucs research model writes a second set of stems here.
    names += tuple(os.path.join("stems_out", "htdemucs", "raw_audio", name)
                   for name in ("drums.wav", "bass.wav", "other.wav", "vocals.wav"))
    for name in names:
        try:
            with open(os.path.join(job_dir, name), "rb") as source:
                os.posix_fadvise(source.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        except OSError:
            pass  # Missing files or unsupported advice do not affect inference.


def _validate_bpm_override(value: Optional[float]) -> Optional[float]:
    """Validate an explicit constant quarter-note tempo; None retains auto."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("BPM manual deve estar entre 30 e 300.")
    try:
        bpm = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("BPM manual deve estar entre 30 e 300.") from exc
    if not math.isfinite(bpm) or not 30.0 <= bpm <= 300.0:
        raise ValueError("BPM manual deve estar entre 30 e 300.")
    return bpm


def transcribe_drums_and_lyrics(
    drums_wav: str,
    vocals_wav: Optional[str],
    title: str,
    job_dir: str,
    whisper_model_name: str = "small",
    language: str = "pt",
    progress_cb: Optional[Callable[[int, str], None]] = None,
    preloaded_models=None,
    bpm_override: Optional[float] = None
) -> Dict[str, Any]:
    bpm_override = _validate_bpm_override(bpm_override)
    if progress_cb:
        progress_cb(60, "Analisando andamento (BPM) e golpes de bateria com ADTOF...")

    y, sr = librosa.load(drums_wav, sr=22050, mono=True)
    duration_sec = librosa.get_duration(y=y, sr=sr)

    if bpm_override is None:
        tempo_est, beat_frames = librosa.beat.beat_track(y=y, sr=sr, start_bpm=128.0)
        bpm = float(np.atleast_1d(tempo_est)[0])
        beat_times = librosa.frames_to_time(beat_frames, sr=sr)
        bpm = _refine_bpm_from_beats(bpm, beat_times)
        if bpm < 60 or bpm > 210 or math.isnan(bpm):
            bpm = 120.0
    else:
        # Re-track beat phase at the chosen tempo; do not scale the audio.
        tempo_est, beat_frames = librosa.beat.beat_track(y=y, sr=sr, bpm=bpm_override)
        beat_times = librosa.frames_to_time(beat_frames, sr=sr)
        bpm = bpm_override

    sec_per_beat = 60.0 / bpm
    sec_per_measure = sec_per_beat * 4.0

    drum_events = _transcribe_drum_events_adtof(drums_wav, job_dir, preloaded_models[1] if preloaded_models is not None else None)
    if os.environ.get("DRUMSCRIBE_RESEARCH_ONLY") == "1":
        with open(os.path.join(job_dir, "research_raw_drum_events.json"), "w", encoding="utf-8") as diagnostic:
            json.dump({piece: [float(t) for t in times] for piece, times in drum_events.items()}, diagnostic)
    ghost_snare_times = _detect_ghost_snare_times(
        y, sr, drum_events["snare"], drum_events["crash"]
    )
    grid_origin = first_drum_beat_origin(y, sr, bpm, beat_times, drum_events)
    requested = os.environ.get("DRUMSCRIBE_SCORE_GRID", "4") if os.environ.get("DRUMSCRIBE_RESEARCH_ONLY") == "1" else "4"
    adaptive = requested in ("adaptive", "dynamic")
    if adaptive:
        grid_origin = _refine_research_grid_origin(drum_events, grid_origin, bpm)
    subdivisions = _choose_research_score_grid(drum_events, grid_origin, bpm) if requested == "auto" else (12 if requested in ("12", "adaptive", "dynamic") else 4)
    sec_per_step = sec_per_beat / subdivisions

    effective_duration = max(sec_per_measure, duration_sec - grid_origin)
    total_measures = max(1, int(math.ceil(effective_duration / sec_per_measure)))
    clock = None
    measure_bpms = None
    grid_events = drum_events
    dynamic_clock_report = None
    # An explicit BPM is a constant clock, even in dynamic research mode.
    if requested == "dynamic" and bpm_override is None:
        candidate = BarTempoMap.from_tracked_beats(grid_origin, bpm, beat_times)
        strict_reason = ("invalid_or_incomplete_track" if candidate is None else
                         "constant_tempo" if len(set(candidate.quarter_microseconds)) < 2 else
                         "insufficient_coverage" if candidate.starts[-1] < duration_sec - 2 * sec_per_measure else
                         "accepted")
        if strict_reason == "accepted":
            dynamic_clock_report = {"method": "strict", "reason": "accepted",
                                    "supported_bars": len(candidate.quarter_microseconds), "nominal_bars": 0}
        else:
            candidate, dynamic_clock_report = BarTempoMap.from_partial_beats(
                grid_origin, bpm, beat_times, duration_sec)
        dynamic_clock_report["strict_reason"] = strict_reason
        dynamic_clock_report["nominal_bpm"] = bpm
        if candidate is not None:
            clock = candidate
            # Reuse the established grid selector in nominal-time coordinates.
            # The actual onsets remain untouched for detector diagnostics.
            grid_events = {piece: [grid_origin + clock.quarter_at(float(t)) * sec_per_beat
                                   for t in times if math.isfinite(float(t))]
                           for piece, times in drum_events.items()}
            total_measures = max(1, math.ceil(clock.quarter_at(duration_sec) / 4 - 1e-9))
            bpms = clock.bpms
            measure_bpms = tuple(bpms[min(i, len(bpms)-1)] for i in range(total_measures))
    measure_grids = (_choose_research_measure_grids(grid_events, grid_origin, bpm, total_measures)
                     if adaptive else [subdivisions] * total_measures)
    if clock is not None:
        fixed_measures = max(1, int(math.ceil(effective_duration / sec_per_measure)))
        fixed_grids = _choose_research_measure_grids(drum_events, grid_origin, bpm, fixed_measures)
        accepted, selection = prefer_dynamic_clock(
            drum_events, grid_origin, bpm, fixed_grids, clock, measure_grids)
        dynamic_clock_report["selection"] = selection
        dynamic_clock_report["selected"] = "dynamic" if accepted else "adaptive"
        if not accepted:
            clock = None
            measure_bpms = None
            total_measures = fixed_measures
            measure_grids = fixed_grids
    elif dynamic_clock_report is not None:
        dynamic_clock_report["selected"] = "adaptive"
    total_steps = total_measures * 4 * subdivisions

    grid: Dict[int, set] = {}

    for piece, times in drum_events.items():
        for t in times:
            if t < grid_origin - 0.05:
                continue
            if adaptive:
                if not math.isfinite(float(t)):
                    continue
                # Decide the destination measure on the common fine clock.
                # This avoids treating a hit near a boundary as part of a
                # different grid from the one that will export it.
                position = clock.quarter_at(t) if clock is not None else (t-grid_origin)/sec_per_beat
                fine_step = int(round(position * 12))
                if not 0 <= fine_step < total_steps:
                    continue
                idx = fine_step // 48
                local_grid = measure_grids[idx]
                if local_grid == 12:
                    step = fine_step
                else:
                    step = int(round(position * 4)) * 3
            else:
                step = int(round((t - grid_origin) / sec_per_step))
            if 0 <= step < total_steps:
                score_piece = "snare_ghost" if piece == "snare" and t in ghost_snare_times else piece
                grid.setdefault(step, set()).add(score_piece)

    for hits in grid.values():
        if "snare" in hits:
            hits.discard("snare_ghost")

    lyrics_by_measure: Dict[int, list[str]] = {}
    bounded_research = (os.environ.get("DRUMSCRIBE_RESEARCH_ONLY") == "1" and
                        os.environ.get("DRUMSCRIBE_BOUNDED_AUDIO") == "1")
    if vocals_wav and os.path.exists(vocals_wav):
        if bounded_research:
            # Drum features are no longer needed; keep the exact Whisper model,
            # audio input and decoding options unchanged.
            del y, beat_frames, beat_times, tempo_est
            _release_pre_whisper_cache(job_dir)
        if progress_cb:
            progress_cb(75, f"Transcrevendo letra com Whisper ({whisper_model_name}) e alinhando compassos...")
        w_model = preloaded_models[2] if preloaded_models is not None else whisper.load_model(whisper_model_name)
        lang_arg = None if language == "auto" else language
        result = w_model.transcribe(
            vocals_wav,
            language=lang_arg,
            word_timestamps=True
        )
        if bounded_research:
            del w_model
        for seg in result.get("segments", []):
            words = seg.get("words", [])
            if words:
                for w in words:
                    w_start = float(w.get("start", 0.0))
                    w_text = w.get("word", "").strip()
                    if w_text:
                        m_idx = max(0, math.floor(clock.quarter_at(w_start) / 4)) if clock is not None else max(0, int((w_start - grid_origin) // sec_per_measure))
                        lyrics_by_measure.setdefault(m_idx, []).append(w_text)
            else:
                s_start = float(seg.get("start", 0.0))
                s_text = seg.get("text", "").strip()
                if s_text:
                    m_idx = max(0, math.floor(clock.quarter_at(s_start) / 4)) if clock is not None else max(0, int((s_start - grid_origin) // sec_per_measure))
                    lyrics_by_measure.setdefault(m_idx, []).append(s_text)

    if progress_cb:
        progress_cb(86, "Montando partitura MusicXML 3.1 de bateria com letras...")

    measures_events: List[List[tuple[int, set]]] = []
    midi_score = stream.Score()
    midi_score.insert(0, metadata.Metadata())
    midi_score.metadata.title = title
    midi_part = stream.Part()
    midi_pitch_map = {"kick": "B1", "snare": "D2", "snare_ghost": "D2", "tom": "B2", "hihat": "F#2", "crash": "C#3"}

    for m_idx in range(total_measures):
        m_midi = stream.Measure(number=m_idx + 1)
        if m_idx == 0:
            m_midi.insert(0.0, meter.TimeSignature("4/4"))
            m_midi.insert(0.0, tempo.MetronomeMark(number=bpm))

        local_grid = measure_grids[m_idx]
        measure_steps = 4 * local_grid
        scale = subdivisions // local_grid
        base_step = m_idx * 4 * subdivisions
        step_offset = 0
        m_events: List[tuple[int, set]] = []

        while step_offset < measure_steps:
            abs_step = base_step + step_offset * scale
            hits = grid.get(abs_step, set())

            span = 1
            while (step_offset + span) < measure_steps and not grid.get(base_step + (step_offset + span) * scale):
                span += 1

            if local_grid == 12:
                dur_steps = 1
            elif span >= 8 and (step_offset % 8 == 0):
                dur_steps = 8
            elif span >= 4 and (step_offset % 4 == 0):
                dur_steps = 4
            elif span >= 2 and (step_offset % 2 == 0):
                dur_steps = 2
            else:
                dur_steps = 1

            m_events.append((dur_steps, hits))

            if subdivisions == 12:
                step_offset += dur_steps
                continue
            quarter_len = dur_steps * 0.25
            if not hits:
                m_midi.append(note.Rest(quarterLength=quarter_len))
            elif len(hits) == 1:
                piece = next(iter(hits))
                m_midi.append(note.Note(midi_pitch_map[piece], quarterLength=quarter_len))
            else:
                m_midi.append(chord.Chord([midi_pitch_map[p] for p in hits], quarterLength=quarter_len))

            step_offset += dur_steps

        measures_events.append(m_events)
        if subdivisions == 4:
            midi_part.append(m_midi)

    if subdivisions == 4:
        midi_score.append(midi_part)

    if measure_bpms is not None:
        bpm = measure_bpms[0]  # First exported tempo is also the library's initial BPM.
    xml_content = _build_drum_musicxml(title, bpm, measures_events, lyrics_by_measure, grid_origin, subdivisions=subdivisions, measure_grids=measure_grids, measure_bpms=measure_bpms, dynamic_clock_report=dynamic_clock_report)
    xml_path = os.path.join(job_dir, "partitura_bateria.musicxml")
    with open(xml_path, "w", encoding="utf-8") as f:
        f.write(xml_content)

    mid_path = os.path.join(job_dir, "partitura_bateria.mid")
    if subdivisions == 12:
        # Common 12-slot clock even when a measure uses straight notation.
        midi_events = [[(duration * (12 // local_grid), hits) for duration, hits in events]
                       for events, local_grid in zip(measures_events, measure_grids)]
        _write_triplet_drum_midi(mid_path, bpm, midi_events, measure_bpms=measure_bpms)
    else:
        midi_score.write("midi", fp=mid_path)

    return {
        "bpm": bpm,
        "measures": total_measures,
        "audio_offset_seconds": grid_origin,
        "musicxml": "partitura_bateria.musicxml",
        "midi": "partitura_bateria.mid",
    }


def _github_put_file(repo: str, path: str, content_bytes: bytes, token: str, message: str):
    api_url = f"https://api.github.com/repos/{repo}/contents/{path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    sha = None
    get_resp = requests.get(api_url, headers=headers, timeout=20)
    if get_resp.status_code == 200:
        sha = get_resp.json().get("sha")

    payload: Dict[str, Any] = {
        "message": message,
        "content": base64.b64encode(content_bytes).decode("ascii"),
    }
    if sha:
        payload["sha"] = sha

    put_resp = requests.put(api_url, headers=headers, json=payload, timeout=60)
    if put_resp.status_code not in (200, 201):
        raise RuntimeError(f"GitHub API ({path}): {put_resp.status_code} - {put_resp.text[:200]}")


def push_item_to_github_library(
    job_dir: str,
    meta: Dict[str, Any],
    github_token: str,
    github_repo: str = "Gabriel20gvn/drumscribe-studio",
) -> bool:
    item_id = meta["id"]
    files_to_upload = [
        ("partitura_bateria.musicxml", meta.get("musicxml")),
        ("drums.mp3", meta.get("audio_mp3", {}).get("drums")),
        ("no_drums.mp3", meta.get("audio_mp3", {}).get("no_drums")),
        ("vocals.mp3", meta.get("audio_mp3", {}).get("vocals")),
    ]

    for target_name, local_name in files_to_upload:
        if not local_name:
            continue
        local_path = os.path.join(job_dir, local_name)
        if os.path.exists(local_path):
            with open(local_path, "rb") as f:
                _github_put_file(
                    repo=github_repo,
                    path=f"library/{item_id}/{target_name}",
                    content_bytes=f.read(),
                    token=github_token,
                    message=f"Add {target_name} for {meta['title']}"
                )

    entry = {
        "id": item_id,
        "title": meta["title"],
        "bpm": meta["bpm"],
        "measures": meta["measures"],
        "audio_offset_seconds": meta.get("audio_offset_seconds", 0),
        "created_at": meta["created_at"],
        "musicxml": f"library/{item_id}/partitura_bateria.musicxml",
        "audio_mp3": {
            "drums": f"library/{item_id}/drums.mp3" if meta["audio_mp3"].get("drums") else None,
            "no_drums": f"library/{item_id}/no_drums.mp3" if meta["audio_mp3"].get("no_drums") else None,
            "vocals": f"library/{item_id}/vocals.mp3" if meta["audio_mp3"].get("vocals") else None,
        }
    }

    index_url = f"https://api.github.com/repos/{github_repo}/contents/library/index.json"
    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
    }
    for _ in range(3):
        current = requests.get(index_url, headers=headers, params={"ref": "main"}, timeout=20)
        payload = {"message": f"Update library catalog: {meta['title']}", "branch": "main"}
        if current.status_code == 404:
            catalog = []
        else:
            current.raise_for_status()
            data = current.json()
            catalog = json.loads(base64.b64decode(data["content"]).decode("utf-8"))
            # Use the SHA of the catalogue we read, so another write cannot be undone.
            payload["sha"] = data["sha"]
        updated = [entry, *(row for row in catalog if row.get("id") != item_id)]
        body = json.dumps(updated, ensure_ascii=False, indent=2).encode("utf-8")
        payload["content"] = base64.b64encode(body).decode("ascii")
        result = requests.put(index_url, headers=headers, json=payload, timeout=20)
        if result.status_code in (200, 201):
            return True
        if result.status_code not in (409, 422):
            result.raise_for_status()
    raise RuntimeError("O catálogo da biblioteca mudou durante a publicação. Tente novamente.")


def delete_item_from_github_library(
    item_id: str,
    github_token: str,
    github_repo: str = "Gabriel20gvn/drumscribe-studio",
):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", github_repo, re.ASCII):
        raise ValueError("Repositório do GitHub inválido.")
    owner, repo = github_repo.split("/")
    folder = f"library/{item_id}"
    headers = {"Authorization": f"Bearer {github_token}"}
    query = """query LibraryRemoval($owner: String!, $repo: String!, $score: String!,
                              $drums: String!, $backing: String!, $vocals: String!) {
      repository(owner: $owner, name: $repo) {
        ref(qualifiedName: "refs/heads/main") { target { ... on Commit {
          oid
          catalog: file(path: "library/index.json") { object { ... on Blob { text isTruncated } } }
          score: file(path: $score) { type }
          drums: file(path: $drums) { type }
          backing: file(path: $backing) { type }
          vocals: file(path: $vocals) { type }
        } } }
      }
    }"""
    mutation = """mutation RemoveLibraryItem($input: CreateCommitOnBranchInput!) {
      createCommitOnBranch(input: $input) { commit { oid } }
    }"""
    files = {"score": f"{folder}/partitura_bateria.musicxml", "drums": f"{folder}/drums.mp3",
             "backing": f"{folder}/no_drums.mp3", "vocals": f"{folder}/vocals.mp3"}

    def graphql(document, variables):
        try:
            response = requests.post("https://api.github.com/graphql", headers=headers,
                                     json={"query": document, "variables": variables}, timeout=15)
        except requests.RequestException as error:
            raise RuntimeError("Não foi possível conectar ao GitHub para remover a partitura.") from error
        if response.status_code in (401, 403):
            raise RuntimeError("Confira a permissão de escrita do token do GitHub.")
        try:
            response.raise_for_status()
            return response.json()
        except (requests.RequestException, ValueError) as error:
            raise RuntimeError("O GitHub não confirmou a remoção da partitura.") from error

    for _ in range(3):
        result = graphql(query, {"owner": owner, "repo": repo, **files})
        repository = (result.get("data") or {}).get("repository") or {}
        commit = (repository.get("ref") or {}).get("target") or {}
        if result.get("errors") or not commit.get("oid"):
            raise RuntimeError("Não foi possível acessar a biblioteca. Confira o repositório e o token do GitHub.")
        catalog = []
        if commit.get("catalog") is not None:
            blob = commit["catalog"].get("object") or {}
            try:
                catalog = json.loads(blob["text"]) if not blob.get("isTruncated") else None
            except (KeyError, TypeError, ValueError):
                catalog = None
            if not isinstance(catalog, list) or any(not isinstance(row, dict) for row in catalog):
                raise RuntimeError("O catálogo da biblioteca está ilegível no GitHub.")

        deletions = [{"path": path} for key, path in files.items()
                     if (commit.get(key) or {}).get("type") == "blob"]
        updated = [row for row in catalog if row.get("id") != item_id]
        changes = {"deletions": deletions}
        if len(updated) != len(catalog):
            body = json.dumps(updated, ensure_ascii=False, indent=2).encode("utf-8")
            changes["additions"] = [{"path": "library/index.json", "contents": base64.b64encode(body).decode("ascii")}]
        if not deletions and not changes.get("additions"):
            return

        result = graphql(mutation, {"input": {
            "branch": {"repositoryNameWithOwner": github_repo, "branchName": "main"},
            "expectedHeadOid": commit["oid"],
            "fileChanges": changes,
            "message": {"headline": f"Remove score {item_id} from the library"},
        }})
        changed = ((result.get("data") or {}).get("createCommitOnBranch") or {}).get("commit") or {}
        if changed.get("oid"):
            return
        if not any(error.get("type") == "STALE_DATA" or re.search(r"expected (?:branch|head)|head oid", error.get("message", ""), re.I)
                   for error in result.get("errors", [])):
            raise RuntimeError("O GitHub recusou a remoção. Confira a permissão de escrita do token.")
    raise RuntimeError("A biblioteca mudou durante a remoção. Tente novamente.")


def save_to_library(job_dir: str, result_data: Dict[str, Any], base_dir: str) -> Dict[str, Any]:
    lib_root = get_library_root(base_dir)
    item_id = f"{int(time.time())}_{uuid.uuid4().hex[:6]}"
    item_dir = os.path.join(lib_root, item_id)
    os.makedirs(item_dir, exist_ok=True)

    files_to_copy = [
        result_data.get("musicxml"),
        result_data.get("midi"),
        result_data.get("zip"),
    ]
    for mp3_name in result_data.get("audio_mp3", {}).values():
        files_to_copy.append(mp3_name)

    for fname in files_to_copy:
        if fname:
            src = os.path.join(job_dir, fname)
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(item_dir, fname))

    meta = {
        "id": item_id,
        "title": result_data["title"],
        "bpm": result_data["bpm"],
        "measures": result_data["measures"],
        "audio_offset_seconds": result_data.get("audio_offset_seconds", 0),
        "created_at": time.time(),
        "musicxml": result_data["musicxml"],
        "midi": result_data["midi"],
        "zip": result_data["zip"],
        "audio_mp3": result_data["audio_mp3"],
    }
    with open(os.path.join(item_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    return meta


def process_full_pipeline(
    url: str,
    job_dir: str,
    demucs_model: str = "htdemucs",
    whisper_model: str = "small",
    language: str = "pt",
    cookies_path: Optional[str] = None,
    uploaded_media_path: Optional[str] = None,
    uploaded_media_name: Optional[str] = None,
    base_dir: Optional[str] = None,
    github_token: Optional[str] = None,
    github_repo: str = "Gabriel20gvn/drumscribe-studio",
    progress_cb: Optional[Callable[[int, str], None]] = None,
    preloaded_models=None,
    bpm_override: Optional[float] = None
) -> Dict[str, Any]:
    bpm_override = _validate_bpm_override(bpm_override)
    if uploaded_media_path and os.path.exists(uploaded_media_path):
        if progress_cb:
            progress_cb(12, "Convertendo arquivo enviado para WAV...")
        wav_path, title = convert_uploaded_to_wav(
            uploaded_media_path, job_dir, uploaded_media_name or "musica_enviada.mp3"
        )
    else:
        if progress_cb:
            progress_cb(10, "Baixando áudio do link em WAV...")
        wav_path, title = download_youtube_wav(url, job_dir, cookies_path=cookies_path)

    if progress_cb:
        progress_cb(30, f"Separando instrumentos com Demucs ({demucs_model})...")
    if preloaded_models is not None and (demucs_model != "htdemucs" or whisper_model != "small"):
        raise ValueError("Preloaded models require htdemucs and small")
    stems = separate_with_demucs(wav_path, job_dir, model=demucs_model, preloaded=preloaded_models[0] if preloaded_models is not None else None)

    drums_wav = stems["wav"].get("drums")
    vocals_wav = stems["wav"].get("vocals")
    if not drums_wav:
        raise RuntimeError("Não foi possível isolar a faixa de bateria.")

    score_info = transcribe_drums_and_lyrics(
        drums_wav=drums_wav,
        vocals_wav=vocals_wav,
        title=title,
        job_dir=job_dir,
        whisper_model_name=whisper_model,
        language=language,
        progress_cb=progress_cb,
        preloaded_models=preloaded_models,
        **({"bpm_override": bpm_override} if bpm_override is not None else {})
    )

    if progress_cb:
        progress_cb(91, "Empacotando arquivos WAV, MIDI e MusicXML...")

    zip_filename = f"{title}_kit_bateria.zip"
    zip_path = os.path.join(job_dir, zip_filename)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname in [
            "partitura_bateria.musicxml",
            "partitura_bateria.mid",
            "drums.wav",
            "playback_sem_bateria.wav",
            "vocals.wav",
            "bass.wav",
            "other.wav",
        ]:
            fpath = os.path.join(job_dir, fname)
            if os.path.exists(fpath):
                zf.write(fpath, arcname=fname)

    result_payload: Dict[str, Any] = {
        "title": title,
        "bpm": score_info["bpm"],
        "measures": score_info["measures"],
        "audio_offset_seconds": score_info["audio_offset_seconds"],
        "musicxml": score_info["musicxml"],
        "midi": score_info["midi"],
        "zip": zip_filename,
        "audio_mp3": stems["mp3"],
        "cloud_synced": False,
    }

    if base_dir:
        meta = save_to_library(job_dir, result_payload, base_dir)
        result_payload["library_id"] = meta["id"]

        effective_token = (github_token or os.environ.get("GITHUB_TOKEN") or "").strip()
        effective_repo = (github_repo or os.environ.get("GITHUB_REPO") or "Gabriel20gvn/drumscribe-studio").strip()
        if effective_token:
            if progress_cb:
                progress_cb(96, "Publicando partitura e stems na Biblioteca Nuvem (acesso no celular)...")
            try:
                push_item_to_github_library(job_dir, meta, effective_token, effective_repo)
                result_payload["cloud_synced"] = True
            except Exception as sync_exc:
                result_payload["cloud_sync_error"] = str(sync_exc)

    return result_payload
