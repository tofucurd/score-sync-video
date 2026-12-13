"""Blend normalized orchestral layouts, with complete rows at every sounding instant."""
from bisect import bisect_left, bisect_right
from math import sqrt
from fractions import Fraction


def layout_sections(sections,measures,time_at,phrase_seconds=7.5,min_seconds=4.5):
    """Subdivide long analysis sections at performed barlines, independent of navigation.

    Aligning the layout to entire sonata sections would reserve most of the
    orchestra during sparse textures. Keep the existing musical boundaries
    and only add boundaries at genuine barlines with time on both sides.
    """
    def as_float(q):
        return float(Fraction(*q)) if isinstance(q,(tuple,list)) else float(q)
    if not (phrase_seconds>=min_seconds>0):
        raise ValueError('Invalid staff phrase timing')
    bars=sorted({as_float(r['q']) for r in measures})
    seconds={q:time_at(q) for q in bars}
    cells=[]
    for zone in sections:
        a,b=(as_float(zone[k]) for k in ('start_q','end_q'))
        at,end=time_at(a),time_at(b)
        count=max(1,round((end-at)/phrase_seconds))
        candidates=bars[bisect_right(bars,a):bisect_left(bars,b)]
        left=a;start=at
        for k in range(1,count):
            target=at+(end-at)*k/count
            valid=[q for q in candidates if left<q and seconds[q]-start>=min_seconds and end-seconds[q]>=min_seconds]
            if not valid:break
            right=min(valid,key=lambda q:abs(seconds[q]-target))
            cells.append(dict(start_q=left,end_q=right))
            left=right;start=seconds[right]
        cells.append(dict(start_q=left,end_q=b))
    return cells


def retain_short_solos(sections,lead=4.,settle=.9):
    """Use one layout through a brief solo bracketed by returning forces.

 Each change requires the time to fade the ink and move the rows. If
 less than one further move would remain for reading the stable solo,
 reserve the surrounding parts instead. Long solos keep their own size.
 """
    i=1
    spans=[]
    while i<len(sections)-1:
        solo=set(sections[i]['staves'])
        if len(solo)!=1:
            i+=1
            continue
        j=i+1
        while j<len(sections) and set(sections[j]['staves'])==solo:
            j+=1
        if j==len(sections):break
        left,right=set(sections[i-1]['staves']),set(sections[j]['staves'])
        stable=sections[j-1]['end']-sections[i]['start']-2*(lead+settle)
        if min(len(left),len(right))>1 and (left & right)-solo and stable<lead:
            start=i-1
            if spans and start<spans[-1][1]:
                start=spans.pop()[0]
            spans.append((start,j+1))
        i=j
    result=[]
    cursor=0
    for start,stop in spans:
        result.extend(sections[cursor:start])
        result.append(dict(start=sections[start]['start'],end=sections[stop-1]['end'],
                           staves=sorted({st for s in sections[start:stop] for st in s['staves']})))
        cursor=stop
    result.extend(sections[cursor:])
    return result


def prepare(geometry, sections, lead=4., settle=0.):
    """Reserve half the lead on either side and integrate over a centered kernel.

    A playing part is present in every contributing layout. Normalizing in
    display space keeps a move from solo to tutti from snapping near the solo.
    """
    if lead <= 0 or settle < 0:
        raise ValueError('Invalid duration for staff motion')
    rows = geometry['staves']
    ids = [s['id'] for s in rows]
    boxes = {s['id']: [s['y']-s['height']/2-450, s['y']+s['height']/2+450] for s in rows}
    for note in geometry['notes']:
        if note.get('staff') not in boxes or note.get('y') is None:
            continue
        ext = boxes[note['staff']]
        ext[0] = min(ext[0], note['y']-750)
        ext[1] = max(ext[1], note['y']+750)
    deps = geometry.get('staff_dependencies', [{'staves': s.get('dependencies', [s['id']])} for s in rows])
    cuts = set(range(1, len(ids)))
    for dep in [*deps, *geometry.get('controls', [])]:
        span = [ids.index(st) for st in dep.get('staves', []) if st in boxes]
        if len(span) > 1:
            cuts.difference_update(range(min(span)+1, max(span)+1))
    edges = [0, *sorted(cuts), len(ids)]
    sizes = {}
    for a, b in zip(edges, edges[1:]):
        group = tuple(ids[a:b])
        sizes[group] = max(boxes[j][1] for j in group)-min(boxes[j][0] for j in group)+240
    intervals = {st: [] for st in ids}
    for s in sections:
        for st in s['staves']:
            spans = intervals[st]
            if spans and s['start']-spans[-1][1] < 2*(lead+settle)-1e-8:
                spans[-1][1] = s['end']
            else:
                spans.append([s['start'], s['end']])
    guard = lead/2+settle
    times = sorted({v for spans in intervals.values() for a,b in spans for v in (a-guard,b+guard)})
    starts, layouts = [], []
    for a,b in zip(times, times[1:]):
        t = (a+b)/2
        present = {st for st, spans in intervals.items() if any(l-guard<=t<=r+guard for l,r in spans)}
        if not present:
            continue
        members = [group for group in sizes if present.intersection(group)]
        live = tuple(st for group in members for st in group)
        if layouts and layouts[-1][0] == live:
            continue
        starts.append(a)
        layouts.append((live, min(.22, 1640/sum(sizes[g] for g in members))))
    if not layouts:
        raise ValueError('Staff layout needs sounding parts')
    return dict(ids=ids, edges=starts[1:], layouts=layouts, lead=lead, settle=settle,
                margins={r['id']:(r['y']-boxes[r['id']][0], boxes[r['id']][1]-r['y']) for r in rows})


def project(plan, t):
    """Exact integral of a quintic crossfade, independent of frames and chunks."""
    h = plan['lead']/2
    e = plan['edges']
    a, b = bisect_right(e,t-h), bisect_left(e,t+h)
    mass = {st: 0. for st in plan['ids']}
    num = den = previous = 0.
    for k in range(a,b+1):
        if k==b:
            z = 1.
        else:
            u = min(1.,max(0.,(e[k]-t+h)/(2*h)))
            z = u*u*u*(10+u*(-15+6*u))
        live, scale = plan['layouts'][k]
        # Split the perspective factor between occupied space and magnification.
        value = max(0.,z-previous)*sqrt(scale)
        num += value
        den += value/scale
        for st in live:
            mass[st] += value
        previous = z
    return {k:(v/num)**2 for k,v in mass.items()}, min(.22,num/den)
