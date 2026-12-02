"""Exercise the packaged Gradio app via its official Python client on loopback."""
import json
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from gradio_client import Client


def main():
    client = Client("http://127.0.0.1:7860")
    try:
        client.predict(api_name="/generate_gpu")
    except Exception as exc:
        assert "GPU indisponível neste teste local" in str(exc), str(exc)
        print("GPU request rejected explicitly on CPU runner", flush=True)
    else:
        raise AssertionError("GPU mode falsely reported success without GPU")
    result = client.predict(api_name="/generate_synthetic")
    assert len(result) == 6, result
    report, score, midi, archive, drums, backing = result
    assert report["status"] == "passed"
    assert report["device"] == "cpu"
    assert report["mode"] == "cpu"
    assert report["total_seconds"] >= report["elapsed_seconds"]
    report["gpu_unavailable_rejected"] = True
    assert report["library_written"] is False
    assert abs(report["bpm"]-120) < 2, report
    assert 11 <= report["measures"] <= 13, report
    score,midi,archive,drums,backing = map(Path,(score,midi,archive,drums,backing))
    root = ET.parse(score).getroot()
    assert root.tag == "score-partwise"
    assert len(root.findall("./part/measure")) == report["measures"]
    assert any(n.find("instrument") is not None for n in root.findall(".//note"))
    assert midi.read_bytes().startswith(b"MThd")
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        assert {"partitura_bateria.musicxml","partitura_bateria.mid","drums.wav","playback_sem_bateria.wav"} <= set(z.namelist())
        assert z.read("partitura_bateria.musicxml") == score.read_bytes()
        assert z.read("partitura_bateria.mid") == midi.read_bytes()
    assert drums.stat().st_size > 1000 and backing.stat().st_size > 1000
    out = Path("gradio-test-results")
    out.mkdir(exist_ok=True)
    (out/"report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (out/"synthetic.musicxml").write_bytes(score.read_bytes())
    print(json.dumps(report,indent=2),flush=True)


if __name__ == "__main__":
    main()
