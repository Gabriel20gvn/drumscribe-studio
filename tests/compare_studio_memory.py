"""Same-fixture, same-run comparison; report actual note quality as a regression diagnostic."""
import json
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET
from benchmark_pipeline import fixture,events_from_score,compare

def main():
    out=Path("studio-results")
    a=json.loads((out/"baseline/report.json").read_text())
    b=json.loads((out/"report.json").read_text())
    with tempfile.TemporaryDirectory() as tmp:
        expected=fixture(Path(tmp)/"reference.wav")
    metrics={}
    for key,report,score in (("combined",a,out/"baseline/score.musicxml"),("split",b,out/"score.musicxml")):
        root=ET.parse(score).getroot()
        offset=float(next(n.text for n in root.findall(".//miscellaneous-field") if n.get("name")=="drumscribe-audio-offset-seconds"))
        metrics[key]=compare(expected,events_from_score(root,report["bpm"],offset))
    peak_a=a["performance"]["sampled_server_tree_rss_mib"];peak_b=b["performance"]["sampled_server_tree_rss_mib"]
    result={"status":"measured","combined":a["performance"],"split":b["performance"],
        "rss_reduction_percent":round(100*(peak_a-peak_b)/peak_a,2),
        "time_change_percent":round(100*(b["performance"]["worker_total_seconds"]/a["performance"]["worker_total_seconds"]-1),2),
        "note_metrics":metrics,"same_bpm_and_measures":a["bpm"]==b["bpm"] and a["measures"]==b["measures"],
        "limitations":"Single sequential A/B on identical synthetic audio; baseline runs first, caches may favor split. RSS is sampled and can double count shared pages; not exact physical RAM. No real-song precision claim."}
    (out/"comparison.json").write_text(json.dumps(result,indent=2));print("Memory comparison",json.dumps(result),flush=True)
    # Do not accept reduced accuracy as the cost of optimization.
    assert result["same_bpm_and_measures"]
    for piece in metrics["combined"]:
        assert metrics["split"][piece]["f1"]>=metrics["combined"][piece]["f1"]-.01,(piece,metrics)
if __name__=="__main__":main()
