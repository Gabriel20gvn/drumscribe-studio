"""Timing regression for the experimental 4/4 MusicXML benchmark."""
import unittest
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
