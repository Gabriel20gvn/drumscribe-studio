"""Experimental private metadata sidecar. Existing score files are strictly read-only."""
import hashlib
import json
import math
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

LABELS = frozenset(("intro","verse","prechorus","chorus","bridge","instrumental","solo","outro","break","unknown"))
MAX_RECORD = 1024 * 1024
MAX_XML = 10 * 1024 * 1024


class StoreError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def require(ok, message, status=400):
    if not ok:
        raise StoreError(status, message)


def number(value):
    return type(value) in (int,float) and math.isfinite(value)


def timing_from_score(data, timing):
    """Read bar-start tempo changes without rewriting the score or metadata."""
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise StoreError(409, "MusicXML inválido") from exc
    bars = root.findall("./part/measure")
    # Preserve legacy metadata-only items and fixed-tempo records.
    if not bars:
        return timing
    require(len(bars) == timing["measures"], "Compassos incompatíveis", 409)
    current = timing["bpm"]
    bpms = []
    for bar in bars:
        seen_music = False
        for node in bar:
            if node.tag in ("note", "backup", "forward"):
                seen_music = True
            if node.tag != "direction":
                continue
            for sound in node.findall("sound"):
                if "tempo" not in sound.attrib:
                    continue
                require(not seen_music and float(node.findtext("offset", "0")) == 0,
                        "Mudança de andamento fora do início do compasso", 409)
                current = float(sound.get("tempo"))
                require(number(current) and current > 0, "Andamento inválido", 409)
        bpms.append(current)
    if any(v != bpms[0] for v in bpms):
        end = timing["offset"]
        for v in bpms:
            next_end = end + 240/v
            require(math.isfinite(next_end) and next_end > end, "Mapa de andamento inválido", 409)
            end = next_end
        return {**timing, "measureBpms": bpms}
    return timing


class SectionStore:
    def __init__(self, library, database):
        self.library = Path(library).resolve(strict=True)
        self.database = Path(database).resolve()
        require(self.library.is_dir(), "Biblioteca inválida")
        require(not self.database.is_relative_to(self.library), "Banco deve ficar fora da biblioteca")
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS sections (
              item_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
              revision INTEGER NOT NULL, record TEXT NOT NULL)""")

    def connect(self):
        return sqlite3.connect(self.database, timeout=10)

    def score(self, item_id):
        require(isinstance(item_id,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,100}",item_id), "ID inválido")
        folder = self.library / item_id
        require(folder.is_dir() and not folder.is_symlink(), "Partitura não encontrada",404)
        meta_path = folder / "meta.json"
        require(meta_path.is_file() and not meta_path.is_symlink() and meta_path.stat().st_size<=MAX_RECORD,
                "Metadados indisponíveis",404)
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            require(meta.get("id")==item_id,"ID dos metadados incompatível",409)
            name = meta["musicxml"]
            require(isinstance(name,str) and re.fullmatch(r"[A-Za-z0-9_. -]{1,150}\.musicxml",name) and ".." not in name,
                    "Arquivo de partitura inválido")
            xml = folder / name
            require(xml.is_file() and not xml.is_symlink() and xml.stat().st_size<=MAX_XML,
                    "Partitura indisponível",404)
            timing = {"bpm":meta["bpm"],"offset":meta.get("audio_offset_seconds",0),"measures":meta["measures"]}
            require(number(timing["bpm"]) and timing["bpm"]>0 and number(timing["offset"]) and timing["offset"]>=0
                    and type(timing["measures"]) is int and 1<=timing["measures"]<=10000,"Tempo inválido")
            with xml.open("rb") as f:
                data=f.read(MAX_XML+1)
            require(len(data)<=MAX_XML,"Partitura muito grande")
            return data,timing_from_score(data,timing),str(meta.get("title") or item_id)[:200]
        except (ValueError,KeyError,TypeError,AttributeError,OSError) as exc:
            raise StoreError(409,"Metadados da biblioteca inválidos") from exc

    def item(self, item_id):
        data,timing,_=self.score(item_id)
        return hashlib.sha256(data).hexdigest(),timing

    def catalog(self):
        items=[]
        for folder in sorted(self.library.iterdir(),key=lambda p:p.name):
            if len(items)>=500:
                break
            try:
                data,timing,title=self.score(folder.name)
                items.append({"id":folder.name,"title":title,"timing":timing,
                              "fingerprint":hashlib.sha256(data).hexdigest()})
            except StoreError:
                continue
        return {"items":items}

    def validate(self, record, fingerprint, timing):
        require(isinstance(record,dict) and record.get("version")==2,"Formato inválido")
        require(record.get("fingerprint")==fingerprint,"Partitura mudou ou não corresponde",409)
        t=record.get("timing")
        require(isinstance(t,dict) and number(t.get("bpm")) and number(t.get("offset")) and type(t.get("measures")) is int
                and t==timing,"Tempos incompatíveis",409)
        require(type(record.get("enabled")) is bool,"Preferência inválida")
        palette=record.get("palette")
        require(isinstance(palette,dict) and set(palette)==LABELS,"Paleta inválida")
        require(all(isinstance(c,str) and re.fullmatch(r"#[0-9a-fA-F]{6}",c) for c in palette.values()),"Cor inválida")
        bars=record.get("bars")
        require(isinstance(bars,list) and len(bars)==timing["measures"],"Quantidade de compassos inválida")
        cleaned=[]
        for i,b in enumerate(bars,1):
            require(isinstance(b,dict),"Marcação inválida")
            sid=b.get("segmentId")
            require(type(b.get("measure")) is int and b["measure"]==i and isinstance(b.get("label"),str)
                    and b["label"] in LABELS and b.get("source") in ("suggestion","manual","unclassified")
                    and "segmentId" in b and (sid is None or type(sid) is int and 0<sid<=10000),"Marcação inválida")
            cleaned.append({k:b[k] for k in ("measure","label","source","segmentId")})
        return {"version":2,"fingerprint":fingerprint,"timing":timing,"enabled":record["enabled"],
                "palette":{k:v.lower() for k,v in palette.items()},"bars":cleaned}

    def get(self,item_id):
        fingerprint,timing=self.item(item_id)
        with self.connect() as db:
            row=db.execute("SELECT fingerprint,revision,record FROM sections WHERE item_id=?",(item_id,)).fetchone()
        if row is None:
            return {"revision":0,"record":None,"fingerprint":fingerprint}
        require(row[0]==fingerprint,"Partitura foi atualizada; marcações antigas preservadas",409)
        return {"revision":row[1],"record":self.validate(json.loads(row[2]),fingerprint,timing),"fingerprint":fingerprint}

    def save(self,item_id,record,expected_revision):
        require(type(expected_revision) is int and expected_revision>=0,"Revisão inválida")
        fingerprint,timing=self.item(item_id)
        cleaned=self.validate(record,fingerprint,timing)
        body=json.dumps(cleaned,ensure_ascii=False,separators=(",",":"))
        require(len(body.encode())<=MAX_RECORD,"Marcações muito grandes",413)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT fingerprint,revision FROM sections WHERE item_id=?",(item_id,)).fetchone()
            require(row is None or row[0]==fingerprint,"Partitura atualizada; marcações antigas preservadas",409)
            revision=row[1] if row else 0
            require(revision==expected_revision,"Outro dispositivo salvou alterações. Recarregue antes de editar.",409)
            require(self.item(item_id)==(fingerprint,timing),"Partitura mudou durante a edição",409)
            db.execute("""INSERT INTO sections(item_id,fingerprint,revision,record) VALUES(?,?,?,?)
              ON CONFLICT(item_id) DO UPDATE SET revision=excluded.revision,record=excluded.record""",
              (item_id,fingerprint,revision+1,body))
        return {"revision":revision+1,"record":cleaned,"fingerprint":fingerprint}
