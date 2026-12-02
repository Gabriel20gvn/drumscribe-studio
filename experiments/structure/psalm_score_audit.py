"""Full-pipeline research on publisher-authorized recordings and official chord charts.
The lyric alignment is a diagnostic proxy, NOT human-annotated musical accuracy.
No generated score, audio, lyrics, or real library files are published.
"""
from collections import Counter
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile

from worship_pilot import PUBLIC, public_download, normalize
from experiments.structure.pipeline_sections import add_sections
from experiments.structure.library_store import SectionStore

EXPECTED={
 "26B":("3f6e98a4073ec554d2eeb20b1d202df5f0428e2b37c64ceae757616cf9e173b3",6),
 "30B":("abde439c55b376a82f37278fd30b7dbb437b8e675eb33a440f2db3c1d0a88590",4),
 "140B":("002e6f63af188ce656a649282b9c52ef624961b2f2dae7e13f0d170b2bb931f7",5),
}

def normalized(text):
    return "".join(c for c in unicodedata.normalize("NFKD",text.casefold()) if c.isalpha())

def chart_text(text):
    sections=[]
    for line in text.splitlines():
        line=line.strip()
        if not line:continue
        if line.startswith("{"):
            m=re.fullmatch(r"\{c:\s*Estrofe\s+(\d+)\s*\}",line,re.I)
            if m:
                if int(m[1])!=len(sections)+1:raise ValueError("Unexpected stanza numbering")
                sections.append([])
            elif not re.match(r"\{(?:title|subtitle|artist|key|time):",line,re.I):
                raise ValueError("Unexpected chart directive: check published form")
        else:
            if not sections:raise ValueError("Lyrics outside numbered stanza")
            sections[-1].append(re.sub(r"\[[^\]]*\]","",line))
    if not sections or any(not normalized(" ".join(s)) for s in sections):
        raise ValueError("Missing stanza text")
    return [normalized(" ".join(s)) for s in sections]

def text_proxy(stanzas,bar_text,bar_labels):
    # Remove accents, punctuation, spaces and syllabification. Character matching
    # is useful for Portuguese chart syllable splits but not a phonetic alignment.
    if len(bar_text)!=len(bar_labels):raise ValueError("Bar mismatch")
    source="".join(stanzas);observed="";positions=[]
    for i,words in enumerate(bar_text):
        clean=normalized(words);observed+=clean;positions.extend([i]*len(clean))
    # Bound cost and fail closed on implausible transcription.
    if len(source)>20000 or len(observed)>20000:raise ValueError("Alignment too long")
    blocks=difflib.SequenceMatcher(None,source,observed,autojunk=False).get_matching_blocks()
    counts=Counter();matched_bars=set()
    for block in blocks:
        if block.size<12:continue
        for i in positions[block.b:block.b+block.size]:
            counts[bar_labels[i]]+=1;matched_bars.add(i)
    matched=sum(counts.values())
    return {"official_character_count":len(source),"transcribed_character_count":len(observed),
            "matched_characters":matched,"source_coverage":round(matched/max(1,len(source)),4),
            "transcription_coverage":round(matched/max(1,len(observed)),4),
            "matched_bars":len(matched_bars),"matched_characters_by_suggested_label":dict(counts),
            "matched_chorus_share":round(counts["chorus"]/matched,4) if matched else None,
            "interpretation":"Text resemblance to the published stanzas, not section ground truth; do not infer false positives from this diagnostic alone."}

def main():
    import requests
    import torch
    from processor import process_full_pipeline
    torch.set_num_threads(2);assert not torch.cuda.is_available()
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"zerogpu"))
    from probe_models import load_models
    out=Path("psalm-score-results");out.mkdir(exist_ok=True)
    report={"status":"running","attribution":"Comissão Brasileira de Salmodia (CBS), salterio.com.br; publisher material CC0 1.0. All-in-One research only.",
      "method":"Run original drum/lyrics/score pipeline on same three verified CBS recordings. Run structure only on existing stems. Validate files and private record; compare predicted labels with official numbered-stanza text by conservative character matching.",
      "tracks":[]}
    def persist(): (out/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    persist()
    worker=os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"]
    models=load_models("cpu")
    with tempfile.TemporaryDirectory(prefix="psalm-score-audit-") as tmp:
        root=Path(tmp);library=root/"library";library.mkdir()
        store=SectionStore(library,root/"private"/"sections.sqlite")
        for track,url in PUBLIC:
            job=root/("job-"+track);job.mkdir()
            original=public_download(url,root/(track+".mp3"))
            digest=hashlib.sha256(original.read_bytes()).hexdigest()
            if digest!=EXPECTED[track][0]:raise ValueError("Recording changed from previous test")
            chart_url=f"https://salterio.com.br/salmos/{track}/salmo_{track}_cifra.cho"
            response=requests.get(chart_url,timeout=(20,60));response.raise_for_status()
            if not response.url.startswith("https://salterio.com.br/") or len(response.content)>128*1024:raise ValueError("Invalid chart")
            stanzas=chart_text(response.content.decode("utf-8-sig"))
            assert len(stanzas)==EXPECTED[track][1]
            wav=root/(track+".wav");duration=normalize(original,wav)
            started=time.monotonic()
            result=process_full_pipeline(url="",job_dir=str(job),uploaded_media_path=str(wav),
              uploaded_media_name="Salmo-"+track+".wav",preloaded_models=models,base_dir=None,github_token=None,
              progress_cb=lambda pct,msg:print(f"{pct}% pipeline stage",flush=True))
            elapsed=time.monotonic()-started
            assert not result["cloud_synced"] and "library_id" not in result
            names=[result["musicxml"],result["midi"],result["zip"],*result["audio_mp3"].values(),
              "bass.wav","drums.wav","other.wav","vocals.wav"]
            def snapshot():return {name:hashlib.sha256((job/name).read_bytes()).hexdigest() for name in names}
            before=snapshot()
            score=job/result["musicxml"];tree=ET.parse(score)
            measures=tree.findall("./part/measure")
            assert len(measures)==result["measures"]
            assert (job/result["midi"]).read_bytes()[:4]==b"MThd"
            with zipfile.ZipFile(job/result["zip"]) as z:assert z.testzip() is None
            analysis=add_sections(result,job,worker,research_only=True,timeout=480)
            assert analysis["status"]=="passed",analysis
            assert snapshot()==before
            record=json.loads((job/analysis["record_file"]).read_text())
            assert record["fingerprint"]==before[result["musicxml"]]
            assert len(record["bars"])==len(measures)
            folder=library/track;folder.mkdir()
            (folder/result["musicxml"]).write_bytes(score.read_bytes())
            (folder/"meta.json").write_text(json.dumps({"id":track,"musicxml":result["musicxml"],
              "bpm":result["bpm"],"audio_offset_seconds":result["audio_offset_seconds"],"measures":result["measures"]}))
            assert store.save(track,record,0)["revision"]==1 and store.get(track)["record"]==record
            lyrics=[" ".join(n.text or "" for n in m.findall("./direction/direction-type/words")) for m in measures]
            labels=[b["label"] for b in record["bars"]]
            label_seconds=Counter()
            for s in analysis["model_report"]["segments"]:
                label_seconds[s["label"]]+=s["end"]-s["start"]
            instruments=Counter(n.attrib["id"] for n in tree.findall(".//part/measure/note/instrument"))
            row={"id":track,"audio_sha256":digest,"chart_url":chart_url,"chart_sha256":hashlib.sha256(response.content).hexdigest(),
              "official_numbered_stanzas":len(stanzas),"explicit_chorus_in_chart":False,"audio_seconds":round(duration,3),
              "score_bpm":result["bpm"],"score_offset":result["audio_offset_seconds"],"measures":len(measures),
              "pipeline_seconds":round(elapsed,3),"section_seconds":analysis["elapsed_seconds"],
              "predicted_label_seconds":{k:round(v,3) for k,v in label_seconds.items()},
              "bar_labels":dict(Counter(labels)),"detected_instrument_note_counts":dict(instruments),
              "lyrics_bars":sum(bool(normalized(t)) for t in lyrics),"text_proxy":text_proxy(stanzas,lyrics,labels),
              "original_files_unchanged":len(before),"temporary_library_record_valid":True}
            report["tracks"].append(row);persist();print(json.dumps(row),flush=True)
    report["status"]="completed"
    report["limitations"]="Chart form is not a time-annotated reference and a melodic refrain can use changing text. Text proxy relies on Whisper output and score timing, so cannot establish independent musical precision. Instrument note counts are predictions, not detection accuracy. Contemporary Portuguese worship with verified annotations remains untested. No deployment approval."
    persist()
if __name__=="__main__":
    try:main()
    except Exception as exc:
        p=Path("psalm-score-results/report.json")
        if p.is_file():
            r=json.loads(p.read_text());r.update(status="failed",error_type=type(exc).__name__,error=str(exc)[:1000]);p.write_text(json.dumps(r,indent=2))
        raise
