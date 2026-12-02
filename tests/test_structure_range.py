"""Deterministic remote-reader checks; no live network calls."""
import io
import unittest
from unittest.mock import patch
from experiments.structure.evaluate_real import RangeReader

class Response:
    def __init__(self,status,headers,data):
        self.status_code=status;self.headers=headers;self.raw=io.BytesIO(data)
    def __enter__(self):return self
    def __exit__(self,*args):self.raw.close()

class Session:
    def __init__(self,data):
        self.data=data;self.calls=[];self.status=None
    def get(self,url,headers,**kwargs):
        self.calls.append(headers["Range"])
        a,b=map(int,headers["Range"].removeprefix("bytes=").split("-"))
        if self.status:
            status,self.status=self.status,None
            return Response(status,{"Retry-After":"1"},b"")
        return Response(206,{"Content-Range":f"bytes {a}-{b}/{len(self.data)}"},self.data[a:b+1])

class RangeTests(unittest.TestCase):
    def test_cached_reads(self):
        s=Session(bytes(range(128)))
        with patch.object(RangeReader,"BLOCK",16):
            r=RangeReader("unused",s)
            r.seek(17)
            self.assertEqual(r.read(3),bytes(range(17,20)))
            self.assertEqual(r.read(3),bytes(range(20,23)))
            self.assertEqual(len(s.calls),2)
            self.assertEqual(r.read(14),bytes(range(23,37)))
            self.assertEqual(len(s.calls),3)
            r.seek(-4,2)
            self.assertEqual(r.read(),bytes(range(124,128)))
    def test_backoff(self):
        s=Session(bytes(range(64)))
        with patch.object(RangeReader,"BLOCK",16),patch("experiments.structure.evaluate_real.time.sleep") as sleep:
            r=RangeReader("unused",s)
            s.status=429
            self.assertEqual(r.read(3),b"\x00\x01\x02")
            sleep.assert_called_once_with(1)
    def test_no_full_download(self):
        s=Session(bytes(range(64)))
        r=RangeReader("unused",s)
        s.status=200
        with self.assertRaisesRegex(RuntimeError,"HTTP 200"):
            r.read(2)

if __name__=="__main__":unittest.main()
