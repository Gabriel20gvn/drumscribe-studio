import unittest
from experiments.structure.pattern_rules import group_patterns,consensus,partition_metrics

class PatternTests(unittest.TestCase):
    def test_complete_link_no_transitive_chain(self):
        s=[(0.,8.,"verse"),(8.,16.,"chorus"),(16.,24.,"verse")]
        h=[[1,.96,.6],[.96,1,.9],[.6,.9,1]]
        r=[[1.]*3 for _ in s]
        self.assertEqual(group_patterns(s,h,r,[.6]*3),[1,1,2])
    def test_duration_guard(self):
        s=[(0.,8.,"verse"),(8.,10.,"chorus")]
        self.assertEqual(group_patterns(s,[[1,1],[1,1]],[[1,1],[1,1]],[.5,.5]),[1,2])
    def test_majority_and_edge_protection(self):
        s=[(0.,8.,"intro"),(8.,16.,"chorus"),(16.,24.,"verse"),(24.,32.,"chorus"),(32.,40.,"outro")]
        out,n=consensus(s,[1,2,2,2,3])
        self.assertEqual(n,1)
        self.assertEqual(out[2][2],"chorus")
        self.assertEqual(out[0][2],"intro")
        self.assertEqual([v[:2] for v in out],[v[:2] for v in s])
    def test_partition_names_irrelevant(self):
        a=[(0.,4.,"a"),(4.,8.,"b"),(8.,12.,"a")]
        b=[(0.,4.,7),(4.,8.,8),(8.,12.,7)]
        self.assertEqual(partition_metrics(a,b)["f1"],1)
        self.assertLess(partition_metrics(a,[(0.,12.,7)])["f1"],1)
