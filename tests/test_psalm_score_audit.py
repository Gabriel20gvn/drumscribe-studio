import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"experiments/structure"))
from psalm_score_audit import chart_text,text_proxy

class AuditTests(unittest.TestCase):
    def test_chart(self):
        self.assertEqual(chart_text("{title: Teste}\n{c: Estrofe 1}\n1 Se[G]nhor, louvo a ti\n{c: Estrofe 2}\n2 Canto a tua glória"),["senhorlouvoati","cantoatuagloria"])
    def test_reject_chorus(self):
        with self.assertRaises(ValueError):chart_text("{c: Estrofe 1}\nTexto\n{c: Refrão}\nTexto")
    def test_text_proxy(self):
        r=text_proxy(["senhorlouvoati","cantoatuagloria"],["Senhor, louvo a ti","Canto a tua glória"],["verse","chorus"])
        self.assertEqual(r["source_coverage"],1)
        self.assertEqual(r["matched_characters_by_suggested_label"]["chorus"],15)
    def test_no_match(self):
        self.assertIsNone(text_proxy(["senhorlouvoati"],["xyz"],["chorus"])["matched_chorus_share"])
