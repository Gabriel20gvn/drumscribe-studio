"""Fixed, reference-free fusion of two music structure predictions."""
from collections import defaultdict

def fuse(songformer, allinone):
    """Keep SongFormer boundaries and choose the All-in-One label with most overlap.

    Unknown/uncovered time votes unknown. Ties resolve by first temporal encounter,
    never by reference labels. Inputs are validated, canonical segments.
    """
    result=[]
    for start,end,_ in songformer:
        votes=defaultdict(float)
        covered=0.
        for a,b,label in allinone:
            overlap=max(0.,min(end,b)-max(start,a))
            if overlap:
                votes[label]+=overlap
                covered+=overlap
        missing=max(0.,end-start-covered)
        if missing>1e-7:
            votes["unknown"]+=missing
        label=max(votes,key=votes.get) if votes else "unknown"
        result.append((start,end,label))
    return result
