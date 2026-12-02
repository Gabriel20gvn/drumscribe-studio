"""Conservative fixed contextual rules; do not access reference annotations."""
import math
import unicodedata
from collections import Counter

def ngrams(text):
    s="".join(c for c in unicodedata.normalize("NFKC",text).casefold() if c.isalnum())
    return Counter(s[i:i+3] for i in range(max(0,len(s)-2)))

def lyric_similarity(a,b):
    x,y=ngrams(a),ngrams(b)
    if sum(x.values())<12 or sum(y.values())<12:
        return 0.
    return sum((x&y).values())/max(sum(x.values()),sum(y.values()))

def revise(segments,features,similarity,*,use_lyrics=False):
    """Preserve all timing and original chorus labels; only revise strong evidence."""
    out=[];changes=[]
    if len(segments)!=len(features) or len(similarity)!=len(segments):
        raise ValueError("Mismatched feature count")
    for i,(a,b,label) in enumerate(segments):
        f=features[i];new=label;reason=None
        # Vocal energy is a proxy, not a voice classifier. Avoid short fragments.
        quiet=f["voice_activity"]<=.12 and f["voice_ratio"]<=.08
        if b-a>=4 and quiet and label in ("chorus","verse","bridge","pre-chorus","unknown"):
            if i==0:
                new="intro";reason="quiet opening"
            elif i==len(segments)-1 or all(x["voice_activity"]<=.12 and x["voice_ratio"]<=.08 for x in features[i:]):
                new="outro";reason="quiet ending"
            elif label in ("verse","bridge","pre-chorus"):
                new="instrumental";reason="low vocal evidence"
        if use_lyrics and label in ("verse","bridge","pre-chorus","unknown") and new==label and f["voice_activity"]>=.35 and b-a>=5:
            for j,(c,d,anchor) in enumerate(segments):
                if i==j or anchor!="chorus" or abs(i-j)<2 or min(b-a,d-c)/max(b-a,d-c)<.65:
                    continue
                if features[j]["voice_activity"]<.35:continue
                if similarity[i][j]>=.82 and lyric_similarity(f.get("lyrics",""),features[j].get("lyrics",""))>=.65:
                    new="chorus";reason="repeated lyrics and harmony matching original chorus"
                    break
        out.append((a,b,new))
        if new!=label:changes.append({"index":i,"from":label,"to":new,"reason":reason})
    return out,changes
