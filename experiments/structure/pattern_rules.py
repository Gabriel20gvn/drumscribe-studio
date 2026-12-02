"""Reference-free grouping and separate partition evaluation."""
from collections import Counter
import math

def group_patterns(segments,harmonic,rhythmic,voice):
    """Complete-link agglomeration; IDs assigned in chronological order."""
    n=len(segments)
    if len(voice)!=n or any(len(m)!=n or any(len(row)!=n for row in m) for m in (harmonic,rhythmic)):
        raise ValueError("Invalid feature dimensions")
    def score(i,j):
        di=segments[i][1]-segments[i][0];dj=segments[j][1]-segments[j][0]
        h=float(harmonic[i][j]);r=float(rhythmic[i][j])
        if min(di,dj)<4 or min(di,dj)/max(di,dj)<.75 or abs(voice[i]-voice[j])>.35 or h<.85 or r<.70:
            return -1.
        return .7*h+.3*r
    scores={(i,j):score(i,j) for i in range(n) for j in range(i+1,n)}
    groups=[[i] for i in range(n)]
    while True:
        best=(-1.,-1,-1)
        for a in range(len(groups)):
            for b in range(a+1,len(groups)):
                s=min(scores[min(i,j),max(i,j)] for i in groups[a] for j in groups[b])
                if s>best[0]:best=(s,a,b)
        if best[0]<0:break
        _,a,b=best
        groups[a]=sorted(groups[a]+groups[b]);del groups[b]
    groups.sort(key=lambda g:g[0])
    ids=[None]*n
    for idx,g in enumerate(groups):
        for i in g:ids[i]=idx+1
    return ids

def consensus(segments,ids):
    counts={}
    for (_,_,label),g in zip(segments,ids):
        counts.setdefault(g,Counter())[label]+=1
    out=[];changes=0
    for i,((a,b,label),g) in enumerate(zip(segments,ids)):
        votes=counts[g];target,count=votes.most_common(1)[0]
        # Do not rename edge sections or use uncertain/positional labels as anchors.
        if i not in (0,len(segments)-1) and label not in ("intro","outro") and target not in ("intro","outro","unknown") and count>=2 and count/sum(votes.values())>=2/3:
            changes+=int(target!=label);label=target
        out.append((a,b,label))
    return out,changes

def partition_metrics(reference,prediction,step=.5):
    """Pairwise co-membership on a fixed temporal grid; absent predictions are singleton."""
    joint=Counter();r_counts=Counter();p_counts=Counter();r=p=0;k=0
    if not reference:raise ValueError("Empty reference")
    t=step/2
    while t<reference[-1][1]:
        while r<len(reference) and reference[r][1]<=t:r+=1
        while p<len(prediction) and prediction[p][1]<=t:p+=1
        if r<len(reference) and reference[r][0]<=t:
            a=reference[r][2]
            b=prediction[p][2] if p<len(prediction) and prediction[p][0]<=t else ("missing",k)
            joint[a,b]+=1;r_counts[a]+=1;p_counts[b]+=1;k+=1
        t+=step
    pairs=lambda c:sum(v*(v-1)//2 for v in c.values())
    tp,rt,pt=pairs(joint),pairs(r_counts),pairs(p_counts)
    return {"precision":round(tp/pt,4) if pt else 0.,
            "recall":round(tp/rt,4) if rt else 0.,
            "f1":round(2*tp/(pt+rt),4) if pt+rt else 0.,"sampled_frames":k}
