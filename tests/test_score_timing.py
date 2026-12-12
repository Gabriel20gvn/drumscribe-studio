"""Timing regression for the experimental 4/4 MusicXML benchmark."""
import unittest
import os
import tempfile
from pathlib import Path
from unittest.mock import patch
import numpy as np
from processor import _validate_bpm_override, transcribe_drums_and_lyrics
import xml.etree.ElementTree as ET
from benchmark_pipeline import events_from_score

class ScoreTimingTests(unittest.TestCase):
    def test_legacy_and_triplet_divisions(self):
        for divisions, gap in ((4, 1), (12, 2)):
            with self.subTest(divisions=divisions):
                root = ET.fromstring(f"""<score-partwise><part>
                  <measure><attributes><divisions>{divisions}</divisions></attributes>
                    <note><rest/><duration>{gap}</duration></note>
                    <note><instrument id="P1-I37"/><duration>{gap}</duration></note>
                    <note><chord/><instrument id="P1-I39"/><duration>{gap}</duration></note>
                    <forward><duration>{4*divisions-2*gap}</duration></forward>
                    <backup><duration>{4*divisions}</duration></backup>
                    <note><instrument id="P1-I43"/><duration>{4*divisions}</duration></note>
                  </measure><measure>
                    <forward><duration>{gap}</duration></forward>
                    <note><instrument id="P1-I50"/><duration>{gap}</duration></note>
                  </measure></part></score-partwise>""")
                actual = events_from_score(root, 120, .25)
                delta = gap / divisions * .5
                expected = [("kick", .25+delta), ("snare", .25+delta),
                            ("hihat", .25), ("crash", 2.25+delta)]
                self.assertEqual([p for p,_ in actual], [p for p,_ in expected])
                for (_, a), (_, e) in zip(actual, expected):
                    self.assertAlmostEqual(a, e)

    def test_invalid_divisions(self):
        for attributes in ("", "<attributes><divisions>0</divisions></attributes>"):
            with self.subTest(attributes=attributes):
                root = ET.fromstring(f"<score-partwise><part><measure>{attributes}<note><rest/><duration>1</duration></note></measure></part></score-partwise>")
                with self.assertRaises(ValueError):
                    events_from_score(root, 120, 0)

    def test_manual_bpm_validation(self):
        self.assertIsNone(_validate_bpm_override(None))
        for value in (30, 70, 140, 300):
            self.assertEqual(_validate_bpm_override(value), float(value))
        for value in (True, 0, 29, 301, float("nan"), float("inf"), "bad"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    _validate_bpm_override(value)

    def test_manual_double_bpm_rebars_without_audio_speed_change(self):
        # Two slow bars become four fast bars. Both exports retain physical onsets.
        beat = 60 / 140
        events = {"kick": [0.0, 4*beat], "snare": [2*beat, 6*beat],
                  "tom": [], "hihat": [], "crash": []}
        expected = sorted((piece, t) for piece, times in events.items() for t in times)
        for override, bpm, measures in ((None, 70, 2), (140, 140, 4)):
            with self.subTest(override=override), tempfile.TemporaryDirectory() as tmp:
                with patch.dict(os.environ, {"DRUMSCRIBE_RESEARCH_ONLY": "1", "DRUMSCRIBE_SCORE_GRID": "4"}), \
                     patch("processor.librosa.load", return_value=(np.zeros(22050), 22050)), \
                     patch("processor.librosa.get_duration", return_value=6.7), \
                     patch("processor.librosa.beat.beat_track", return_value=(70, np.array([0, 1]))) as tracker, \
                     patch("processor.librosa.frames_to_time", return_value=np.array([0.0, 2*beat if override is None else beat])), \
                     patch("processor._refine_bpm_from_beats", return_value=70), \
                     patch("processor._transcribe_drum_events_adtof", return_value=events), \
                     patch("processor._detect_ghost_snare_times", return_value=set()), \
                     patch("processor.first_drum_beat_origin", return_value=0.0):
                    result = transcribe_drums_and_lyrics("unused.wav", None, "test", tmp, bpm_override=override)
                self.assertEqual(result["bpm"], bpm)
                self.assertEqual(result["measures"], measures)
                self.assertEqual(tracker.call_args.kwargs.get("bpm"), override)
                root = ET.parse(Path(tmp) / result["musicxml"]).getroot()
                self.assertEqual(float(root.findtext(".//per-minute")), bpm)
                actual = sorted(events_from_score(root, bpm, 0))
                self.assertEqual(len(actual), len(expected))
                for (ap, at), (ep, et) in zip(actual, expected):
                    self.assertEqual(ap, ep)
                    self.assertAlmostEqual(at, et)
                # Confirm MIDI uses the same tempo and physical note positions.
                from music21 import converter, tempo, note, chord
                score = converter.parse(str(Path(tmp) / result["midi"]))
                flat = score.flatten()
                self.assertAlmostEqual(flat.getElementsByClass(tempo.MetronomeMark)[0].number, bpm, delta=.01)
                onsets = sorted({round(float(n.offset) * 60 / bpm, 6)
                                 for n in flat.notes if isinstance(n, (note.Note, chord.Chord, note.Unpitched))})
                self.assertEqual(onsets, sorted({round(t, 6) for _, t in expected}))
