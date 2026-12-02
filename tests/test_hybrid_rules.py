import unittest
from experiments.structure.hybrid_rules import fuse
from experiments.structure.evaluate_real import metrics

class FusionTests(unittest.TestCase):
    def test_uses_songformer_boundaries_and_allinone_labels(self):
        a=[(0.,5.,"intro"),(5.,9.,"chorus"),(9.,12.,"verse")]
        b=[(0.,4.,"verse"),(4.,10.,"bridge"),(10.,12.,"intro")]
        expected=[(0.,4.,"intro"),(4.,10.,"chorus"),(10.,12.,"verse")]
        self.assertEqual(fuse(b,a),expected)
        self.assertEqual(metrics(expected,fuse(b,a))["label_accuracy"],1)
    def test_unknown_and_missing(self):
        self.assertEqual(fuse([(0.,10.,"chorus")],[(0.,2.,"intro")]),[(0.,10.,"unknown")])
        self.assertEqual(fuse([(0.,10.,"chorus")],[]),[(0.,10.,"unknown")])
    def test_tie_deterministic(self):
        self.assertEqual(fuse([(0.,4.,"chorus")],[(0.,2.,"intro"),(2.,4.,"verse")]),[(0.,4.,"intro")])
    def test_boundary_metrics_unchanged(self):
        ref=[(0.,3.,"intro"),(3.,8.,"chorus")]
        sf=[(0.,3.2,"verse"),(3.2,8.,"bridge")]
        a=[(0.,3.,"intro"),(3.,8.,"chorus")]
        self.assertEqual(metrics(ref,fuse(sf,a))["boundaries_raw_0_5s"],metrics(ref,sf)["boundaries_raw_0_5s"])
