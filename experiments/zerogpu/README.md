---
title: DrumScribeStudio ZeroGPU Probe
emoji: 🥁
colorFrom: blue
colorTo: indigo
sdk: gradio
python_version: "3.10.13"
app_file: app.py
pinned: false
---

# Synthetic-only ZeroGPU experiment

Copy only the five files in this directory to the root of a new Gradio Space after account eligibility is confirmed. Select free ZeroGPU hardware, not paid hardware. No production app, library, media, credentials, or GitHub token is required. The prototype uses the same model versions as the CPU compatibility benchmark; loads models at module scope and performs in-process Demucs separation instead of using a subprocess.

The 60-second reservation is an initial experimental setting, not a measured GPU time. Test a single synthetic 12-second run and record output. Free GPU quotas and eligibility apply. A successful CPU probe does not prove real GPU compatibility or transcription accuracy. This prototype does not generate sheet music, accept uploads, or replace the existing Colab backend.
