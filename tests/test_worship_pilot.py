import sys
import unittest
from pathlib import Path
import tempfile
import json
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"experiments/structure"))
from worship_pilot import checked_reference,private_manifest

class WorshipTests(unittest.TestCase):
    def test_full_reference(self):
        data=[{"start":0,"end":4,"label":"intro"},{"start":4,"end":12,"label":"verse"}]
        self.assertEqual(checked_reference(data,12),[(0.,4.,"intro"),(4.,12.,"verse")])
    def test_reject_gaps_and_partial_reference(self):
        for data in ([{"start":0,"end":5,"label":"verse"}],
                     [{"start":0,"end":4,"label":"intro"},{"start":5,"end":12,"label":"verse"}],
                     [{"start":0,"end":12,"label":"invalid"}]):
            with self.assertRaises(ValueError):checked_reference(data,12)
    def test_explicit_permission(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"manifest.json";(p.parent/"track.wav").write_bytes(b"test")
            row={"id":"track","audio":"track.wav","authorized_for_research":False}
            p.write_text(json.dumps([row]))
            with self.assertRaises(ValueError):list(private_manifest(p))
            row["authorized_for_research"]=True;p.write_text(json.dumps([row]))
            self.assertEqual(list(private_manifest(p))[0][0],"track")
