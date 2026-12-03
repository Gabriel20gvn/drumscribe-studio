"""Opt-in 12-subdivision MusicXML writer regression; no inference or publication."""
import unittest
import xml.etree.ElementTree as ET
from benchmark_pipeline import events_from_score
from processor import _build_drum_musicxml

class TripletExportTests(unittest.TestCase):
    def test_default_is_legacy_four(self):
        events = [[(1, {"kick", "hihat"}), (15, set())]]
        default = _build_drum_musicxml("test", 120, events, {})
        self.assertEqual(default, _build_drum_musicxml("test", 120, events, {}, subdivisions=4))
        root = ET.fromstring(default)
        self.assertEqual(root.findtext(".//divisions"), "4")
        self.assertIsNone(root.find(".//time-modification"))

    def test_triplets_chords_voices_and_bar_boundary(self):
        events = [[(1, {"kick", "hihat"}), (1, {"snare", "tom"}), (46, set())],
                  [(2, set()), (1, {"crash"}), (45, set())]]
        root = ET.fromstring(_build_drum_musicxml("test", 120, events, {}, .25, subdivisions=12))
        self.assertEqual(root.findtext(".//divisions"), "12")
        self.assertEqual(root.findtext(".//backup/duration"), "48")
        for n in root.findall(".//note"):
            self.assertEqual(n.findtext("duration"), "1")
            self.assertEqual(n.findtext("type"), "32nd")
            self.assertEqual(n.findtext("time-modification/actual-notes"), "3")
            self.assertEqual(n.findtext("time-modification/normal-notes"), "2")
        for m in root.findall(".//measure"):
            for voice in {n.findtext("voice") for n in m.findall("note")}:
                notes = [n for n in m.findall("note") if n.findtext("voice") == voice and n.find("chord") is None]
                self.assertEqual(sum(int(n.findtext("duration")) for n in notes), 48)
                self.assertEqual(sum(n.find("notations/tuplet[@type='start']") is not None for n in notes), 16)
                self.assertEqual(sum(n.find("notations/tuplet[@type='stop']") is not None for n in notes), 16)
        actual = dict(events_from_score(root, 120, .25))
        for piece, timestamp in {"kick":.25, "hihat":.25, "snare":.25+1/24, "tom":.25+1/24, "crash":2.25+2/24}.items():
            self.assertAlmostEqual(actual[piece], timestamp)

    def test_invalid_grid_or_measure(self):
        for subdivisions, events in ((6, [(24, set())]), (12, [(47, set())])):
            with self.subTest(subdivisions=subdivisions):
                with self.assertRaises(ValueError):
                    _build_drum_musicxml("test", 120, [events], {}, subdivisions=subdivisions)
