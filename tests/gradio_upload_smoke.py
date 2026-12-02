"""Local authenticated Gradio upload regression using generated WAVs only."""
import base64
import json
import math
import os
from pathlib import Path
import random
import struct
import tempfile
import urllib.request
import urllib.error
import wave
import xml.etree.ElementTree as ET
import zipfile

from gradio_client import Client, handle_file

BASE = "http://127.0.0.1:7860"


def fixture(path, seconds=24):
    rng = random.Random(42)
    rate = 44100
    data = bytearray()
    for i in range(rate * seconds):
        t = i / rate
        phase = t % .5
        beat = int(t*2)
        kick = .5*math.sin(2*math.pi*(60*phase+1-math.exp(-25*phase)))*math.exp(-28*phase)*(beat%2==0)
        snare = .22*rng.uniform(-1,1)*math.exp(-32*phase)*(beat%2==1)
        hat = .07*rng.uniform(-1,1)*math.exp(-95*(t%.25))
        v = int(max(-1,min(1,kick+snare+hat+.05*math.sin(2*math.pi*110*t)))*32767)
        data.extend(struct.pack("<hh",v,v))
    with wave.open(str(path),"wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(data)


def main():
    password = os.environ["DRUMSCRIBE_UPLOAD_PASSWORD"]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        good = root / "synthetic.wav"
        fixture(good)
        # Reject unauthenticated client before making a generation request.
        try:
            Client(BASE)
        except Exception as e:
            print("Unauthenticated client rejected:",type(e).__name__,flush=True)
        else:
            raise AssertionError("Anonymous client connected")
        client = Client(BASE, auth=("test",password))
        long = root / "long.wav"
        with wave.open(str(long),"wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(8000)
            f.writeframes(b"\0"*(8000*61*2))
        invalid = root / "invalid.wav"
        invalid.write_bytes(b"not a wav")
        for path in (long,invalid):
            try:
                client.predict(handle_file(str(path)),api_name="/generate_upload")
            except Exception as e:
                assert "Arquivo inválido" in str(e), str(e)
                print("Invalid audio rejected:",path.name,flush=True)
            else:
                raise AssertionError("Invalid upload accepted")
        report,*files = client.predict(handle_file(str(good)),api_name="/generate_upload")
        assert report["status"]=="completed" and report["audio_seconds"]==24
        assert not report["library_written"]
        assert abs(report["bpm"]-120)<2 and 11<=report["measures"]<=13
        assert len(files)==8
        score,midi,archive,*stems=map(Path,files)
        xml=ET.parse(score).getroot()
        assert xml.tag=="score-partwise"
        assert len(xml.findall("./part/measure"))==report["measures"]
        assert any(n.find("instrument") is not None for n in xml.findall(".//note"))
        assert midi.read_bytes().startswith(b"MThd")
        with zipfile.ZipFile(archive) as z:
            assert z.testzip() is None
            assert z.read("partitura_bateria.musicxml")==score.read_bytes()
            assert z.read("partitura_bateria.mid")==midi.read_bytes()
        assert all(p.stat().st_size>1000 for p in stems)
        report["validated_files"]=len(files)
        report["invalid_audio_rejected"]=2
        report["anonymous_client_rejected"]=True
        report["limitations"]="Loopback CPU, synthetic WAV, no live hosting, browser CORS, private remote files, or persistent library validation."
        out=Path("upload-test-results")
        out.mkdir(exist_ok=True)
        (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps(report,indent=2),flush=True)


if __name__=="__main__":
    main()
