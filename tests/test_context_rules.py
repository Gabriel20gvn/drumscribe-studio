import unittest
from experiments.structure.context_rules import revise,lyric_similarity
class ContextTests(unittest.TestCase):
    def test_quiet_opening_and_ending(self):
        s=[(0.,8.,"chorus"),(8.,16.,"verse"),(16.,24.,"bridge")]
        f=[{"voice_activity":.04,"voice_ratio":.03},{"voice_activity":.9,"voice_ratio":.5},{"voice_activity":.04,"voice_ratio":.03}]
        out,changes=revise(s,f,[[0]*3 for _ in s])
        self.assertEqual([x[2] for x in out],["intro","verse","outro"])
        self.assertEqual([x[:2] for x in out],[x[:2] for x in s])
    def test_lyrics_unicode_and_anchor(self):
        text="あなたの愛を歌う心からあなたの愛を歌う"
        self.assertEqual(lyric_similarity(text,text),1)
        s=[(0.,8.,"chorus"),(8.,16.,"verse"),(16.,24.,"bridge")]
        f=[{"voice_activity":.8,"voice_ratio":.4,"lyrics":text} for _ in s]
        sim=[[1.]*3 for _ in s]
        self.assertEqual(revise(s,f,sim)[0],s)
        self.assertEqual(revise(s,f,sim,use_lyrics=True)[0][-1][2],"chorus")
        sim[2][0]=.2
        self.assertEqual(revise(s,f,sim,use_lyrics=True)[0],s)
    def test_short_text_not_evidence(self):
        self.assertEqual(lyric_similarity("oh","oh"),0.)
