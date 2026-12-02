---
title: DrumScribeStudio ZeroGPU Prototype
emoji: 🥁
colorFrom: blue
colorTo: indigo
sdk: gradio
sdk_version: "6.32.0"
python_version: "3.10.13"
app_file: app.py
pinned: false
---

# Synthetic-only full pipeline experiment

From the repository root, run:

```sh
python experiments/zerogpu/package_space.py ./space-package
```

Upload only the seven allowlisted files from the generated directory to a new Gradio Space after account eligibility is confirmed. Choose free ZeroGPU hardware; do not select paid hardware. Do not upload the full repository, library, user audio, cookies, or credentials. No Space has been created by this code.

Both CPU and GPU buttons generate 24 seconds of synthetic audio and runs the same full preloaded pipeline tested on CPU. It exposes MusicXML, MIDI, ZIP, drums and backing track files and a report. There are no user-upload controls, external URL inputs, or persistent library writes. Output files are temporary and may expire. No cloud publication. This is not the production frontend or a public music-processing service.

For local CPU validation only, set DRUMSCRIBE_GRADIO_TEST_CPU=1 before running app.py. Otherwise the app requires spaces and the real ZeroGPU environment. The 90-second GPU reservation is an experimental starting point, not a measured runtime or promise; test against current quotas before using it. CPU success does not establish CUDA or ZeroGPU success. Never deploy real user audio until access control, duration and size limits, retention, and library isolation are separately tested.

References: https://huggingface.co/docs/hub/spaces-zerogpu and https://www.gradio.app/guides/resource-cleanup .

## Hybrid CPU / ZeroGPU candidate

The CPU endpoint `/generate_synthetic` does not use the GPU decorator. In the ZeroGPU environment, CUDA models are pre-positioned at module scope per the platform guidance, and an independent CPU model set is loaded on the first CPU request. The GPU endpoint `/generate_gpu` requests a GPU with a 90-second maximum runtime; the two endpoints share a concurrency group. In local CPU test mode, GPU requests explicitly fail and the CPU endpoint remains usable. If GPU quota is exhausted on a real Space, choose CPU manually. No automatic quota detection or retry is implemented yet. The additional CPU weights may increase host memory consumption; measure first-use latency and RAM on the actual Space. CPU availability and performance there remain unverified. No changes to model versions or musical thresholds.

Local regression tests do not simulate GPU allocation. The remote test must verify initialization, both endpoints, quota consumption, shared queue, GPU rejection, CPU operation after GPU quota exhaustion, and memory limits. Keep actual music private and do not deploy the local private upload entrypoint to this public synthetic Space.
