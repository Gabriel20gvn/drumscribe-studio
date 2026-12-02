import math
import sys
import wave
from array import array
sr=44100
samples=array("h")
for i in range(sr*24):
    t=i/sr;p=t%.5
    signal=.4*math.sin(2*math.pi*55*p)*math.exp(-25*p)+.1*math.sin(2*math.pi*220*t)+.05*math.sin(2*math.pi*330*t)
    samples.append(int(signal*32767))
with wave.open(sys.argv[1],"wb") as f:
    f.setnchannels(1);f.setsampwidth(2);f.setframerate(sr);f.writeframes(samples.tobytes())
