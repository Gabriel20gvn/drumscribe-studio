"""End-to-end HTTP smoke test against an isolated local DrumScribe container."""
import argparse
import os
import base64
import hashlib
import json
import math
import random
import struct
import time
import urllib.request
import urllib.error
import uuid
import wave
import zipfile
import io
import xml.etree.ElementTree as ET
from pathlib import Path


def fixture():
    rng = random.Random(42)
    rate = 44100
    duration = 24
    out = io.BytesIO()
    samples = bytearray()
    for i in range(rate * duration):
        t = i / rate
        beat = int(t * 2)
        phase = t % .5
        kick = (.5 * math.sin(2 * math.pi * (60 * phase + 1 - math.exp(-25 * phase))) *
                math.exp(-28 * phase)) if beat % 2 == 0 else 0
        noise = rng.uniform(-1, 1)
        snare = .22 * noise * math.exp(-32 * phase) if beat % 2 else 0
        hat = .07 * rng.uniform(-1, 1) * math.exp(-95 * (t % .25))
        bass = .05 * math.sin(2 * math.pi * 110 * t)
        value = int(max(-1, min(1, kick + snare + hat + bass)) * 32767)
        samples.extend(struct.pack("<hh", value, value))
    with wave.open(out, "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(samples)
    return out.getvalue()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--base", default="http://127.0.0.1:7860")
    p.add_argument("--out", type=Path, default=Path("api-test-results"))
    args = p.parse_args()
    base = args.base.rstrip("/")
    assert base.startswith("http://127.0.0.1:"), "This test must only run against an isolated loopback server"
    password = os.environ.get("DRUMSCRIBE_TEST_PASSWORD")
    auth = {"Authorization":"Basic "+base64.b64encode(("test:"+password).encode()).decode()} if password else {}
    def request(path, data=None, headers=None, method=None, authenticated=True):
        req = urllib.request.Request(base + path, data=data, headers={**(auth if authenticated else {}), **(headers or {})}, method=method)
        with urllib.request.urlopen(req, timeout=60) as response:
            return response.read()
    def get_json(path):
        return json.loads(request(path))
    assert get_json("/api/library")["items"] == [], "Test library must start empty"
    def expect_error(code, path, **kwargs):
        try:
            request(path, **kwargs)
        except urllib.error.HTTPError as e:
            assert e.code == code, (path, e.code, code)
        else:
            raise AssertionError((path, code))
    if password:
        expect_error(401, "/", authenticated=False)
        expect_error(401, "/api/library", headers={"Authorization":"Basic invalid"})
        expect_error(403, "/api/library", headers={"Origin":"https://other.example"})
        expect_error(405, "/api/library/anything", method="DELETE")
        expect_error(413, "/api/process", data=b"x", headers={"Content-Length":str(33*1024*1024)}, method="POST")
        expect_error(400, "/api/process", data=b"url=https%3A%2F%2Fexample.org",
                     headers={"Content-Type":"application/x-www-form-urlencoded"}, method="POST")
    try:
        request("/api/process", data=b"", method="POST")
        raise AssertionError("Empty submission should not succeed")
    except urllib.error.HTTPError as e:
        assert e.code == 400, e.code
    audio = fixture()
    boundary = uuid.uuid4().hex
    fields = {"demucs_model":"htdemucs","whisper_model":"small","language":"pt"}
    chunks = []
    for key, value in fields.items():
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{key}\"\r\n\r\n{value}\r\n".encode())
    chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"media_file\"; filename=\"synthetic-api.wav\"\r\nContent-Type: audio/wav\r\n\r\n".encode() + audio + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    started = time.monotonic()
    response = json.loads(request("/api/process", data=b"".join(chunks), headers={"Content-Type":f"multipart/form-data; boundary={boundary}"}, method="POST"))
    job = response["job_id"]
    if password:
        expect_error(429, "/api/process", data=b"", method="POST")
        expect_error(404, f"/api/files/{job}/uploaded_input.wav")
    history = []
    last = None
    while time.monotonic() - started < 720:
        state = get_json(f"/api/status/{job}")
        snapshot = (state["status"],state.get("progress"),state.get("step"))
        if snapshot != last:
            print(snapshot, flush=True)
            history.append({"elapsed_seconds":round(time.monotonic()-started,2),"status":snapshot[0],"progress":snapshot[1],"step":snapshot[2]})
            last = snapshot
        if state["status"] == "error":
            raise RuntimeError(state.get("error"))
        if state["status"] == "completed":
            break
        time.sleep(2)
    else:
        raise TimeoutError("Job did not finish within 12 minutes")
    result = state["result"]
    assert state["progress"] == 100
    assert result["cloud_synced"] is False
    args.out.mkdir(parents=True, exist_ok=True)
    downloaded = {}
    from urllib.parse import quote
    names = [result["musicxml"],result["midi"],result["zip"],*result["audio_mp3"].values()]
    for name in names:
        assert Path(name).name == name
        blob = request(f"/api/files/{job}/{quote(name)}")
        assert blob
        downloaded[name] = {"bytes":len(blob),"sha256":hashlib.sha256(blob).hexdigest()}
        if name == result["musicxml"]:
            score = ET.fromstring(blob)
            assert score.tag == "score-partwise"
            assert len(score.findall("./part/measure")) == result["measures"]
            assert any(n.find("instrument") is not None for n in score.findall(".//note"))
            (args.out/"synthetic-api.musicxml").write_bytes(blob)
        elif name == result["midi"]:
            assert blob.startswith(b"MThd")
        elif name == result["zip"]:
            with zipfile.ZipFile(io.BytesIO(blob)) as z:
                assert z.testzip() is None
                assert result["musicxml"] in z.namelist()
                assert result["midi"] in z.namelist()
    lib = get_json("/api/library")
    assert len(lib["items"]) == 1
    item = lib["items"][0]
    assert item["id"] == result["library_id"]
    for name, info in downloaded.items():
        blob = request(f"/api/library/{item['id']}/{quote(name)}")
        assert hashlib.sha256(blob).hexdigest() == info["sha256"], name
    report = {"status":"passed","audio_seconds":24,"elapsed_seconds":round(time.monotonic()-started,2),
              "bpm":result["bpm"],"measures":result["measures"],"downloads":downloaded,
              "history":history,"library_verified":True,"cloud_synced":False,"private_gate_tested":bool(password),
              "limitations":"Synthetic audio without singing; no YouTube, browser rendering, public hosting, or accuracy validation."}
    (args.out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2),flush=True)

if __name__ == "__main__":
    main()
