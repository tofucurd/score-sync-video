# Ported from recording-transplant/scripts/score_prior.py
"""Read notated tempo at its exact voice cursor and reconstruct the performed-route prior."""
from collections import defaultdict
from fractions import Fraction
import numpy as np

UNIT={"whole":4.,"half":2.,"quarter":1.,"eighth":.5,"16th":.25,"32nd":.125,"64th":.0625}


def marks(root,model):
    votes=defaultdict(dict)
    for part in root.findall("part"):
        div=1
        for bar,measure in enumerate(part.findall("measure"),1):
            cursor=Fraction()
            for child in measure:
                if child.tag=="attributes":div=int(child.findtext("divisions",str(div)))
                dur=Fraction(child.findtext("duration","0"))/div
                if child.tag=="backup":cursor-=dur
                if child.tag=="forward" or child.tag=="note" and child.find("grace") is None and child.find("chord") is None:cursor+=dur
                if child.tag not in ("direction","sound"):continue
                sound=child if child.tag=="sound" else child.find("sound")
                bpm=None
                if sound is not None and "tempo" in sound.attrib:
                    try:bpm=float(sound.get("tempo"))
                    except ValueError:pass
                if bpm is None:
                    met=child.find("./direction-type/metronome")
                    if met is not None:
                        try:
                            beats=UNIT[met.findtext("beat-unit")]
                            dots=len(met.findall("beat-unit-dot"))
                            bpm=float(met.findtext("per-minute"))*beats*(2-2**-dots)
                        except (TypeError,ValueError,KeyError):pass
                if bpm is not None and np.isfinite(bpm) and bpm>0:
                    pos=cursor+Fraction(child.findtext("offset","0"))/div
                    votes[(bar,pos)][part.get("id")]=bpm
    bybar=defaultdict(list);prior=[];disagreements=[]
    for (bar,q),raw in sorted(votes.items()):
        choices=set(raw.values())
        if len(choices)>1:
            disagreements.append(dict(source_measure=bar,offset_q=float(q),values=raw))
            continue
        bpm=next(iter(choices));bybar[bar].append((q,bpm));prior.append(((bar,q),bpm))
    route=[];prev=None
    for m in model["measures"]:
        bar=m["source_index"];begin=Fraction(*m["q"]);end=Fraction(*m["end"])
        if prev is None or bar!=prev+1:
            previous=[b for (n,x),b in prior if n<bar or n==bar and x<=0]
            if previous:route.append([float(begin),previous[-1]])
        for q,bpm in bybar.get(bar,[]):
            if begin<=begin+q<end:route.append([float(begin+q),bpm])
        prev=bar
    return dict(quarter_bpm=route,conflicting_marks=disagreements)


def axis(model,n):
    total=float(Fraction(*model["total_q"]))
    tempos=dict(model.get("tempo_prior",{}).get("quarter_bpm",[]))
    if not tempos:return np.linspace(0,total,n)
    tempos.setdefault(0.,next(iter(tempos.values())))
    knots=sorted(k for k in tempos if 0<=k<total)+[total]
    seconds=np.r_[0,np.cumsum([60*(b-a)/tempos[a] for a,b in zip(knots,knots[1:])])]
    return np.interp(np.linspace(0,seconds[-1],n),seconds,knots)
