"""Use only temporary synthetic library items, with two independent authenticated clients."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from experiments.structure.library_store import SectionStore, StoreError, LABELS
from experiments.structure.library_api import create_app
from experiments.structure.pipeline_sections import make_record

ORIGIN="http://127.0.0.1:8765"
AUTH=("test-user","test-password-not-a-real-secret-1234")

class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.library=self.root/"library"
        self.library.mkdir()
        self.db=self.root/"private"/"sections.sqlite"
        self.timing={"bpm":120,"offset":.24,"measures":4}
        for i in ("song-a","song-b"):
            folder=self.library/i
            folder.mkdir()
            (folder/"partitura_bateria.musicxml").write_bytes(("<score-partwise>"+i+"</score-partwise>").encode())
            (folder/"meta.json").write_text(json.dumps({"id":i,"musicxml":"partitura_bateria.musicxml","bpm":120,"audio_offset_seconds":.24,"measures":4}))
            (folder/"drums.mp3").write_bytes(b"synthetic fixture")
        (self.library/"index.json").write_text('[{"id":"song-a"},{"id":"song-b"}]')
        self.store=SectionStore(self.library,self.db)
        self.before=self.snapshot()
        self.record={"version":2,"fingerprint":self.store.item("song-a")[0],"timing":self.timing,"enabled":True,
          "palette":{k:"#123abc" for k in LABELS},
          "bars":[{"measure":i,"label":"verse","source":"manual","segmentId":None} for i in range(1,5)]}
        self.client=TestClient(create_app(self.store,*AUTH,ORIGIN))
    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()
    def snapshot(self):
        return {str(p.relative_to(self.library)):hashlib.sha256(p.read_bytes()).hexdigest() for p in self.library.rglob("*") if p.is_file()}
    def put(self,revision,record=None,client=None):
        return (client or self.client).put("/api/sections/song-a",auth=AUTH,headers={"Origin":ORIGIN},json={"record":record or self.record,"expected_revision":revision})
    def test_persistence_two_devices_and_restart(self):
        self.assertEqual(self.put(0).status_code,200)
        with TestClient(create_app(SectionStore(self.library,self.db),*AUTH,ORIGIN)) as other:
            result=other.get("/api/sections/song-a",auth=AUTH)
            self.assertEqual(result.json()["record"],self.record)
            self.assertEqual(result.json()["revision"],1)
            self.assertEqual(result.headers["cache-control"],"no-store")
            self.assertEqual(other.get("/api/sections/song-b",auth=AUTH).json()["record"],None)
            self.assertEqual(other.put("/api/sections/song-b",auth=AUTH,headers={"Origin":ORIGIN},json={"record":self.record,"expected_revision":0}).status_code,409)
            self.assertEqual(self.put(1,client=other).json()["revision"],2)
        self.assertEqual(self.snapshot(),self.before)
    def test_stale_revision_and_concurrent_saves(self):
        def save():
            with TestClient(create_app(SectionStore(self.library,self.db),*AUTH,ORIGIN)) as other:
                return self.put(0,client=other).status_code
        with ThreadPoolExecutor(2) as pool:
            codes=list(pool.map(lambda _:save(),range(2)))
        self.assertEqual(sorted(codes),[200,409])
        self.assertEqual(self.put(0).status_code,409)
        self.assertEqual(self.store.get("song-a")["revision"],1)
        self.assertEqual(self.snapshot(),self.before)
    def test_auth_origin_and_bad_records(self):
        self.assertEqual(self.client.get("/api/sections/song-a").status_code,401)
        self.assertEqual(self.client.put("/api/sections/song-a",auth=AUTH,headers={"Origin":"https://wrong.example"},json={}).status_code,403)
        self.assertEqual(self.client.put("/api/sections/song-a",auth=AUTH,json={}).status_code,403)
        bad={**self.record,"palette":{**self.record["palette"],"intro":"url(evil)"}}
        self.assertEqual(self.put(0,bad).status_code,400)
        self.assertEqual(self.put(0,{**self.record,"fingerprint":"0"*64}).status_code,409)
        self.assertEqual(self.client.put("/api/sections/song-a",auth=AUTH,headers={"Origin":ORIGIN,"Content-Type":"application/json"},content=b"x"*(1024*1024+1)).status_code,413)
        self.assertEqual(self.store.get("song-a")["revision"],0)
        self.assertEqual(self.snapshot(),self.before)
    def test_updated_score_preserves_old_metadata_and_rejects_stale(self):
        self.assertEqual(self.put(0).status_code,200)
        xml=self.library/"song-a"/"partitura_bateria.musicxml"
        xml.write_bytes(b"<score-partwise>new revision</score-partwise>")
        self.assertEqual(self.client.get("/api/sections/song-a",auth=AUTH).status_code,409)
        self.assertEqual(self.put(1).status_code,409)
        with self.store.connect() as db:
            self.assertEqual(db.execute("SELECT revision FROM sections").fetchone()[0],1)
        self.assertEqual(xml.read_bytes(),b"<score-partwise>new revision</score-partwise>")
    def test_variable_tempo_catalog_and_persisted_record(self):
        xml=self.library/"song-a"/"partitura_bateria.musicxml"
        xml.write_text('<score-partwise><part><measure><direction><sound tempo="120"/></direction></measure>'
                       '<measure><direction><sound tempo="100"/></direction></measure><measure/>'
                       '<measure><direction><sound tempo="150"/></direction></measure></part></score-partwise>')
        before=self.snapshot()
        fingerprint,timing=self.store.item("song-a")
        self.assertEqual(timing,{**self.timing,"measureBpms":[120,100,100,150]})
        self.assertEqual(self.store.catalog()["items"][0]["timing"],timing)
        record={**self.record,"fingerprint":fingerprint,"timing":timing}
        self.assertEqual(self.put(0,record).status_code,200)
        self.assertEqual(SectionStore(self.library,self.db).get("song-a")["record"],record)
        self.assertEqual(self.put(1,{**record,"timing":self.timing}).status_code,409)
        self.assertEqual(self.snapshot(),before)
        xml.write_text('<score-partwise><part><measure><note/><direction><sound tempo="120"/></direction></measure>'
                       '<measure/><measure/><measure/></part></score-partwise>')
        with self.assertRaises(StoreError):
            self.store.item("song-a")

    def test_automatic_sections_follow_variable_tempo_and_persist(self):
        xml=self.library/"song-a"/"partitura_bateria.musicxml"
        xml.write_text('<score-partwise><part><measure><direction><sound tempo="120"/></direction></measure>'
                       '<measure><direction><sound tempo="60"/></direction></measure><measure/>'
                       '<measure><direction><sound tempo="120"/></direction></measure></part></score-partwise>')
        before=self.snapshot()
        raw={"audio_seconds":12.24,"segments":[
            {"start":.24,"end":2.24,"label":"intro"},
            {"start":2.24,"end":6.24,"label":"verse"},
            {"start":6.24,"end":10.24,"label":"chorus"},
            {"start":10.24,"end":12.24,"label":"outro"}]}
        record=make_record(raw,xml,self.timing)
        self.assertEqual(record["timing"]["measureBpms"],[120,60,60,120])
        self.assertEqual([bar["label"] for bar in record["bars"]],["intro","verse","chorus","outro"])
        self.assertEqual(self.put(0,record).status_code,200)
        self.assertEqual(SectionStore(self.library,self.db).get("song-a")["record"],record)
        self.assertEqual(self.snapshot(),before)

    def test_preview_font_allowlist(self):
        root=Path(__file__).resolve().parents[1]
        with TestClient(create_app(self.store,*AUTH,ORIGIN,preview_root=root)) as preview:
            font="/vendor/alphatab/font/Bravura.woff2"
            self.assertEqual(preview.get(font).status_code,401)
            self.assertEqual(preview.get(font,auth=AUTH).status_code,200)
            self.assertEqual(preview.get("/vendor/alphatab/font/unknown.woff2",auth=AUTH).status_code,404)
            self.assertEqual(preview.get("/.git/config",auth=AUTH).status_code,404)
    def test_path_and_symlink_protection(self):
        with self.assertRaises(StoreError):
            self.store.item("../song-a")
        (self.library/"linked").symlink_to(self.library/"song-a",target_is_directory=True)
        self.assertEqual(self.client.get("/api/sections/linked",auth=AUTH).status_code,404)
        self.assertEqual(self.client.get("/api/sections/missing",auth=AUTH).status_code,404)

if __name__=="__main__":
    unittest.main(verbosity=2)
