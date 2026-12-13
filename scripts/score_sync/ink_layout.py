"""Collision-aware full-score layout. Each layout is solved before chunking."""
import hashlib
import numpy as np
from math import sqrt
from bisect import bisect_right,bisect_left

def profiles(geometry, inventory, unit=128):
    rows=geometry['staves']
    if inventory['staves'] != [r['id'] for r in rows]:
        raise ValueError('Stale staff identity in ink inventory')
    boxes=np.asarray(inventory['items'],dtype=int)
    if not len(boxes):raise ValueError('Missing native ink')
    y=np.asarray([r['y'] for r in rows])
    height=np.asarray([r['height'] for r in rows])[:,None]
    k=int((boxes[:,3].max()+unit*2)//unit)+1
    top=np.tile(-height/2,(1,k))
    bottom=-top.copy()
    for i,x0,y0,x1,y1 in boxes:
        lo=max(0,(x0-25)//unit);hi=min(k,(x1+25)//unit+1)
        if hi<=lo:continue
        if y0-y[i]<-height[i,0]/2:
            np.minimum(top[i,lo:hi],y0-y[i],out=top[i,lo:hi])
        if y1-y[i]>height[i,0]/2:
            np.maximum(bottom[i,lo:hi],y1-y[i],out=bottom[i,lo:hi])
    return top,bottom

def compile_layout(plan, geometry, inventory, families, curve, duration, svg, max_staff_height_px=None):
    if inventory['svg_sha256']!=hashlib.sha256(svg.encode()).hexdigest():
        raise ValueError('Remeasure ink for the current engraving')
    rows=geometry['staves']
    cap=.22
    if max_staff_height_px is not None:
        if not np.isfinite(max_staff_height_px) or max_staff_height_px<=0:
            raise ValueError('Invalid 2160p staff height limit')
        cap=min(cap,max_staff_height_px/max(s['height'] for s in rows))
    unit=128
    top,bottom=profiles(geometry,inventory,unit)
    family={st:k for k,group in enumerate(families) for st in group}
    fixed=set()
    for d in [*geometry.get('staff_dependencies',[]),*geometry.get('controls',[])]:
        ii=[plan['ids'].index(x) for x in d.get('staves',[])]
        if len(ii)>1:fixed.update(range(min(ii),max(ii)))
    lefts=[0.,*plan['edges']];rights=[*plan['edges'],duration]
    starts=[max(0,a-plan['lead']/2) for a in lefts]
    ends=[min(duration,b+plan['lead']/2) for b in rights]
    span=[(float(curve(a)),float(curve(b))) for a,b in zip(starts,ends)]
    size=len(rows);x=np.arange(size)
    def solve(i,screen_scale):
        live=plan['layouts'][i][0];j=np.array([plan['ids'].index(v) for v in live])
        left,right=span[i]
        # Both approach directions, including the horizontal movement handoff.
        l=max(0,int((left-1050/screen_scale)/unit)-2)
        r=min(top.shape[1],int((right+2480/screen_scale)/unit)+3)
        if r<=l:raise ValueError('Invalid horizontal viewport')
        a=top[j,l:r];b=bottom[j,l:r]
        extra=np.array([110 if family.get(v)!=family.get(w) else 0 for v,w in zip(live,live[1:])])
        # Gap at matching horizontal positions. A high note at one end and a
        # low note at the other end must not consume the space of both.
        gap=np.max(b[:-1]-a[1:],axis=1)+142
        sep=np.maximum(1296,gap)
        if len(sep):
            # Keep family breaks visible even when the breathing room within
            # a group is set by more elaborate writing elsewhere on the page.
            floor=min(1800,np.quantile(sep,.5)*.90)
            sep=np.maximum(sep,floor)+extra
        for h,(n,m) in enumerate(zip(j,j[1:])):
            if n in fixed:sep[h]=rows[m]['y']-rows[n]['y']
        upper=max(530.,-np.min(a[0])+85)
        lower=max(530.,np.max(b[-1])+85)
        reserve=upper+sum(sep)+lower
        # Optical limits apply before solving the visible range, never after
        # packing. Give any unused room back to the original row proportions.
        if reserve*cap<1640 and 'margins' in plan:
            margins=[plan['margins'][st] for st in live]
            preferred=[margins[0][0],*[a[1]+240+b[0] for a,b in zip(margins,margins[1:])],margins[-1][1]+240]
            current=np.r_[upper,sep,lower]
            padding=np.maximum(0,preferred-current)
            for h,n in enumerate(j[:-1]):
                if n in fixed:padding[h+1]=0
            current+=padding*min(1.,(1640/cap-reserve)/max(1.,padding.sum()))
            upper,sep,lower=current[0],current[1:-1],current[-1]
            reserve=current.sum()
        z=min(cap,1640./reserve)
        centers=(1640-reserve*z)/2+100+z*(upper+np.r_[0.,np.cumsum(sep)])
        coords=np.interp(x,j,centers)
        return dict(live=j.tolist(),y=coords.tolist(),scale=float(z),lo=l,hi=r,
            min_vertical_gap=float(min(sep-gap+142,default=1e6)))
    projected=[solve(i,cap) for i in range(len(starts))]
    for _ in range(24):
        ready=True
        for i in range(len(starts)):
            lower=min(r['scale'] for j,r in enumerate(projected) if ends[j]>=starts[i] and starts[j]<=ends[i])
            current=solve(i,lower)
            if current['lo']<projected[i]['lo'] or current['hi']>projected[i]['hi']:
                projected[i]=current;ready=False
        if ready:break
    if not ready:raise ValueError('Staff packing failed to converge')
    # The entrance uses an independent, stationary first viewport. Start with
    # the closest readable positions, then open the rows to the musical layout.
    # Measure both endpoints once. No moving clamps or frame-local repacking.
    first=projected[0];j=np.array(first['live']);z=first['scale']
    left=float(curve(0.))
    lo=max(0,int((left-1050/z)/unit)-2)
    hi=min(top.shape[1],int((left+2480/z)/unit)+3)
    low=top[j,lo:hi];high=bottom[j,lo:hi]
    end=np.asarray(first['y'])[j]
    pairs=np.max(high[:-1]-low[1:],axis=1)
    pref=pairs+76
    for h,n in enumerate(j[:-1]):
        if n in fixed:pref[h]=rows[j[h+1]]['y']-rows[n]['y']
    if len(pairs):
        space=(end[-1]-end[0])/pref.sum()
        start_z=min(cap,z+.4*max(0.,space-z))
        start_y=start_z*np.r_[0.,np.cumsum(pref)]
        start_y+=(end[0]+end[-1]-start_y[-1])/2
    else:
        start_z=min(cap,z*1.20);start_y=end.copy()
    lower=100-start_z*low[0].min()-start_y[0]
    upper=1740-start_z*high[-1].max()-start_y[-1]
    if lower>upper:start_z=z;start_y=end
    else:start_y+=np.clip(0.,lower,upper)
    entrance={'scale':float(start_z),'y':np.interp(x,j,start_y).tolist()}
    # A collapsed row has no space for ink. A part may appear only after
    # every layout contributing to that frame has reserved its full extent.
    # Conversely fade its ink before allowing the space to close.
    for item in projected:item['spans']={}
    for j,row_id in enumerate(plan['ids']):
        k=0
        while k<len(projected):
            if j not in projected[k]['live']:
                k+=1;continue
            first=k
            while k<len(projected) and j in projected[k]['live']:k+=1
            lo=lefts[first]+plan['lead']/2 if first else -plan['lead']
            hi=rights[k-1]-plan['lead']/2 if k<len(projected) else duration+plan['lead']
            for item in projected[first:k]:item['spans'][row_id]=(lo,hi)
    return dict(lead=plan['lead'],edges=plan['edges'],ids=plan['ids'],layouts=projected,
                settle=plan.get('settle',0.),cap=cap,entrance=entrance)

def projected_opacity(plan,t):
    spans=plan['layouts'][bisect_right(plan['edges'],t)]['spans']
    duration=plan['settle']
    w=dict.fromkeys(plan['ids'],0.)
    for row,(start,end) in spans.items():
        d=min(t-start,end-t)
        if d<=0:continue
        if d>=duration:w[row]=1.
        else:
            u=d/duration
            w[row]=u*u*u*(10+u*(-15+6*u))
    return w

def project(plan,t):
    ids=plan['ids'];h=plan['lead']/2;e=plan['edges']
    a,b=bisect_right(e,t-h),bisect_left(e,t+h)
    if a==b:
        z=plan['layouts'][a]
        return projected_opacity(plan,t),z['scale'],z['y']
    positions=[0.]*len(ids)
    num=den=previous=0.
    for k in range(a,b+1):
        if k==b:z=1.
        else:
            u=max(0.,min(1.,(e[k]-t+h)/(2*h)))
            z=u*u*u*(10+u*(-15+6*u))
        item=plan['layouts'][k];scale=item['scale']
        unit=max(0.,z-previous)/sqrt(scale)
        num+=unit*scale;den+=unit
        for j,y in enumerate(item['y']):positions[j]+=unit*y
        previous=z
    return projected_opacity(plan,t),min(plan['cap'],num/den),[y/den for y in positions]


def ensure_inventory(movement_dir):
    """Reuse only a matching measurement. Never guess spacing from noteheads."""
    from pathlib import Path
    from .workflow import read,digest
    d=Path(movement_dir)
    path=d/'staff-ink.json'
    if path.is_file():
        try:
            previous=read(path)
        except ValueError:
            previous=None
        if (isinstance(previous,dict) and previous.get('svg_sha256')==digest(d/'score.svg')
            and previous.get('staves')==[r['id'] for r in read(d/'geometry.json')['staves']]
            and isinstance(previous.get('items'),list) and previous['items']):
            return dict(movement=d.name,items=len(previous['items']),staves=len(previous['staves']),reused=True)
    return dict(collect(d),reused=False)


def collect(movement_dir):
    """Measure a local scene in the same renderer, once, outside preflight."""
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from .visual import read,font_css,run_browser
    from .workflow import write
    d=Path(movement_dir).resolve()
    geo=read(d/'geometry.json')
    labels=read(d/'labels.json') if (d/'labels.json').exists() else {}
    for st in geo['staves']:st['label']=labels.get(st['id'],st.get('label',st['id']))
    svg=(d/'score.svg').read_text()
    with TemporaryDirectory(dir=d,prefix='measure-') as tmp:
        report=Path(tmp)/'ink.json'
        spec=dict(svg=svg,geometry=geo,frames=[],width=3840,height=2160,
                  fonts=font_css(svg+str(labels)),ink_inventory_output=str(report))
        run_browser(spec,report,mode='frame')
        inv=read(report)
    if not inv.get('items') or inv.get('staves')!=[row['id'] for row in geo['staves']]:
        raise ValueError('Invalid renderer staff inventory')
    inv['svg_sha256']=hashlib.sha256(svg.encode()).hexdigest()
    write(d/'staff-ink.json',inv)
    return dict(movement=d.name,items=len(inv['items']),staves=len(inv['staves']))
