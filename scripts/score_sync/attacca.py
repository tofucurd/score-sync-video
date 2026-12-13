"""Sample-accurate chapters in one uninterrupted score, staff layout and camera."""
from bisect import bisect_right
import numpy as np
from .navigation import navigation_states,ease

def chapter_manifest(movement,alignment,start,end,rate):
    spec=movement['chapters'];pts=np.asarray(alignment['points'],float)
    qs=[float(r['start_q']) for r in spec]
    if (not spec or qs[0]!=0 or qs[-1]>=pts[-1,1] or any(b<=a for a,b in zip(qs,qs[1:]))
            or not all(r.get('label') and r.get('id') for r in spec)
            or len({r['id'] for r in spec})!=len(spec)):
        raise ValueError('Provide ordered, named, distinct chapters from zero')
    boundaries=[start]+[start+round(np.interp(q,pts[:,1],pts[:,0])*rate/alignment['sample_rate']) for q in qs[1:]]+[end]
    if any(b<=a for a,b in zip(boundaries,boundaries[1:])):raise ValueError('No time for chapter')
    return [dict(id=r['id'],title=r.get('title',r['label']),start_sample=a,end_sample=b)
            for r,a,b in zip(spec,boundaries,boundaries[1:])]

def split(movement,alignment,nav):
    rate=alignment['sample_rate']
    bounds=chapter_manifest(movement,alignment,0,alignment['samples'],rate)
    sections=[]
    for row,spec in zip(bounds,movement['chapters']):
        a,b=row['start_sample'],row['end_sample']
        parts=[p for p in nav['parents'] if a<=p['range'][0]<b]
        if not parts or parts[0]['range'][0]!=a or parts[-1]['range'][1]!=b:
            raise ValueError('Each continuous chapter must begin on a reviewed upper-level boundary')
        sections.append(dict(label=spec['label'],start_q=spec['start_q'],range=[a,b],parents=parts))
    return sections

def current(b,sample,need_rows):
    rate=b['alignment']['sample_rate']
    navs=b.get('continuous_chapters')
    if not navs:
        return ({},navigation_states(b['navigation_data'],sample,window=round(.6*rate)) if need_rows else None)
    window=round(.94*rate)
    starts=[n['range'][0] for n in navs]
    i=max(0,bisect_right(starts,sample)-1)
    k=next((j for j in range(1,len(starts)) if -.5*window<=sample-starts[j]<.5*window),None)
    extra={};alpha=1.
    if k is not None:
        elapsed=sample-starts[k]+window//2
        extra=dict(previous_nav=navs[k-1],movement_elapsed_samples=elapsed,movement_window=window,
                   previous_sample=sample)
        alpha=ease(abs(2*elapsed/window-1))
    state={'movement_label':navs[i]['label'],'movement_alpha':alpha}
    if k is not None:
        state['signature_change_q']=navs[k].get('start_q')
        state['signature_alpha']=ease(min(1.,abs(sample-starts[k])/(rate*.18)))
    return state,navigation_states(navs[k if k is not None else i],sample,window=round(.6*rate),**extra) if need_rows else None
