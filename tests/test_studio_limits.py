import io
import unittest
import wave
from experiments.structure.studio_api import check_wav,MAX_UPLOAD,MAX_SECONDS
from experiments.structure.library_store import StoreError

def wav(seconds,rate=8000,channels=1):
    buffer=io.BytesIO()
    with wave.open(buffer,"wb") as w:
        w.setframerate(rate);w.setnchannels(channels);w.setsampwidth(2)
        w.writeframes(b"\0"*(seconds*rate*channels*2))
    return buffer.getvalue()

class StudioLimits(unittest.TestCase):
    def test_full_duration_stereo(self):
        data=wav(300,48000,2)
        self.assertLessEqual(len(data),MAX_UPLOAD)
        check_wav(data)
        self.assertEqual(MAX_SECONDS,300)
    def test_duration_bounds(self):
        for s in (7,301):
            with self.assertRaises(StoreError):check_wav(wav(s))
        check_wav(wav(8))
        check_wav(wav(60))
