"""Create temporary valid MusicXML; no real songs or credentials."""
import json
import sys
from pathlib import Path
root=Path(sys.argv[1])
for item,title in (("song-a","Bateria experimental A"),("song-b","Bateria experimental B")):
    folder=root/item
    folder.mkdir(parents=True,exist_ok=True)
    notes=''.join('<note><unpitched><display-step>F</display-step><display-octave>4</display-octave></unpitched><duration>4</duration><instrument id="P1-I37"/><voice>1</voice><type>quarter</type></note>' for _ in range(4))
    measures=''.join(f'<measure number="{i}">'+('<attributes><divisions>4</divisions><time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>percussion</sign></clef></attributes><direction><direction-type><metronome><beat-unit>quarter</beat-unit><per-minute>120</per-minute></metronome></direction-type><sound tempo="120"/></direction>' if i==1 else '')+notes+'</measure>' for i in range(1,33))
    xml=f'<?xml version="1.0"?><score-partwise version="3.1"><part-list><score-part id="P1"><part-name>{title}</part-name><score-instrument id="P1-I37"><instrument-name>Kick</instrument-name></score-instrument><midi-instrument id="P1-I37"><midi-channel>10</midi-channel><midi-unpitched>37</midi-unpitched></midi-instrument></score-part></part-list><part id="P1">{measures}</part></score-partwise>'
    (folder/"partitura_bateria.musicxml").write_text(xml,encoding="utf-8")
    (folder/"meta.json").write_text(json.dumps({"id":item,"title":title,"musicxml":"partitura_bateria.musicxml","bpm":120,"audio_offset_seconds":.24,"measures":32}))
