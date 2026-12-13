"""Performance-to-score clock. No audio resynthesis, no work-specific timing data.

Two independent, multiresolution routes through the performed score. The
fine decoder scores concert-pitch changes and partial onsets with an ordered
path; a second bank then localises physical attacks on the native time axis.
Robust IRLS operates on nonuniform score intervals and leaves reviewed pins,
fermatas and sharp, supported timing changes alone.
"""
from collections import Counter, defaultdict
from pathlib import Path
import hashlib, json
import numpy as np
from scipy import sparse
from scipy.ndimage import gaussian_filter1d, median_filter
from scipy.signal import find_peaks
from scipy.sparse.linalg import spsolve
from .alignment import qvalue, descriptor
from .performance_dtw import track
from .score_prior import axis
from .native_envelope import curves, locate


def unit(x):
    return np.ascontiguousarray(x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-7),np.float32)


def _prior(score,duration,dt,pins):
    n=max(9,int(np.ceil(duration/dt))+1)
    q=axis(score,n)
    t=np.linspace(0,duration,n)
    # Change density (not performance timing) at reviewed pauses, and allow
    # unnotated pickup silence before the first sounding attack.
    total=q[-1]
    knot={0.:0.,total:duration}
    knot.update({a:r['seconds'] for a,r in pins.items()})
    k=np.array(sorted(knot));s=np.array([knot[v] for v in k])
    if np.any(np.diff(s)<=0):raise ValueError('No time for notated initial rest or terminal release')
    return np.interp(np.interp(np.linspace(s[0],s[-1],n),s,np.interp(k,q,t)),t,q),np.linspace(s[0],s[-1],n)


def _features(score,f,lo,hi,q,t):
    h=hi-lo+1
    occupied=np.zeros((len(q)+1,h),np.float32)
    struck=np.zeros((len(q),h),np.float32)
    groups=defaultdict(Counter);holds=set()
    for e in score['events']:
        if e.get('fermata'):holds.add(qvalue(e['q']))
        if not e.get('is_player',True) or e['pitch'] is None or e.get('grace'):continue
        start=qvalue(e['q']);end=start+qvalue(e['duration'])
        i=min(len(q)-1,int(np.searchsorted(q,start)))
        j=min(len(q),max(i+1,int(np.searchsorted(q,end))))
        p=int(e['pitch'])-lo
        for off,w in ((0,1.),(12,.27),(19,.13)):
            if p+off<h:
                occupied[i,p+off]+=w;occupied[j,p+off]-=w
        if not e.get('tie_stop'):
            struck[i,p]+=1;groups[start][p+lo]+=1
    harm=np.sqrt(np.maximum(0,occupied.cumsum(0,dtype='float64')[:-1]-.0001)).astype('float32')
    flux=gaussian_filter1d(np.sqrt(struck),max(.6,.026/(t[1]-t[0])),axis=0)
    def on_grid(k,ts='ts'):
        return np.array([np.interp(t,f[ts],c) for c in f[k].T],dtype='float32').T.copy()
    real=on_grid('cqt','ct')
    # Remove simultaneous broadband energy and low-frequency bias, preserving
    # the upper part of harmonic peaks during historical noise or tutti.
    real=np.maximum(0,real-np.quantile(real,.62,axis=1,keepdims=True)).astype('float32')
    rise=on_grid('rise')+.65*on_grid('change')
    rise=np.maximum(0,rise-.5*np.median(rise,axis=1,keepdims=True))
    return [unit(harm),descriptor(harm,lo),unit(flux)],[unit(real),descriptor(real,lo),unit(rise)],groups,holds


def multiscale(x,y,w,dt):
    n=len(x[0]);previous=None;previous_step=None
    coarse=max(1,round(n/1800))
    steps=sorted(set([max(1,coarse),max(1,coarse//4),max(1,coarse//12),1]),reverse=True)
    for k in steps:
        indices=np.unique(np.r_[np.arange(0,n,k),n-1])
        def bank(feat):
            # Pool only for the corridor, recover raw event resolution below.
            return unit(np.column_stack([unit(np.add.reduceat(f,indices,axis=0))*np.sqrt(a) for f,a in zip(feat,w)]))
        xx,yy=bank(x),bank(y)
        center=np.arange(len(indices)) if previous is None else np.interp(previous[indices],indices,np.arange(len(indices)))
        width=len(indices) if previous is None else int(2*np.ceil(max(1.25/dt,previous_step*9)/k)+1)
        try:
            p=track(xx,yy,center,width)
        except ValueError:
            p=track(xx,yy,center,min(len(indices),width*3))
        previous=np.interp(np.arange(n),indices,np.interp(p,np.arange(len(indices)),indices))
        previous_step=k
    return previous


def _ordered(qs,groups,seed,other,ts,features,lo,reviewed,holds):
    d=np.diff(qs);steps=np.maximum(1e-5,np.diff(seed))
    local_rate=median_filter(steps/d,9,mode='nearest')
    spans=np.minimum(1.5,np.maximum(.13,np.r_[local_rate[0],local_rate]*np.r_[d[0],d]))
    dt0=np.clip(steps,local_rate*d*.78,local_rate*d*1.3)
    for i,(a,b) in enumerate(zip(qs,qs[1:])):
        if a in holds or (a in reviewed and b in reviewed) or steps[i]>3.5:
            dt0[i]=steps[i]
    evidence=.57*np.log1p(features['rise'])+.43*np.log1p(features['change'])
    # Relative pitch-state step distinguishes attacks from broadband clicks.
    harm=features['cqt']; ct=features['ct']
    nodes=[];ptr=[];cost=None
    for i,q in enumerate(qs):
        p=np.array(list(groups[q]))-lo
        weights=np.sqrt(list(groups[q].values()));weights/=weights.sum()
        gap=abs(other[i]-seed[i])
        scale=np.clip(.38*spans[i]+min(gap*.08,.05),.050,.14)
        window=np.clip(scale*3.8+gap,.22,2.5)
        left,right=np.searchsorted(ts,[seed[i]-window,seed[i]+window])
        ix=np.arange(left,right)
        z=evidence[ix][:,p]@weights
        ci=np.minimum(np.searchsorted(ct,ts[ix]),len(ct)-1)
        level=(harm[np.minimum(len(ct)-1,ci+5)][:,p]-harm[np.maximum(0,ci-4)][:,p])@weights
        z=z+.45*np.tanh(level/3.)
        peaks=find_peaks(z,distance=2,prominence=.018)[0]
        t=np.unique(np.r_[ts[ix[peaks]],seed[i],other[i],ts[ix[::4]]])
        if q in reviewed:
            r=reviewed[q];center=r['seconds']
            t=np.array([center]) if r.get('exact') else np.unique(np.r_[center,t[abs(t-center)<=r['tolerance_seconds']]])
        likelihood=np.interp(t,ts[ix],z) if len(ix) else np.zeros(len(t))
        err=np.minimum((t-seed[i])**2,(t-other[i])**2+.82*(t-seed[i])**2)
        point=-2.45*likelihood+.64*np.log1p(err/scale**2)
        if i:
            diff=t[:,None]-nodes[-1][0][None,:]
            ratio=np.log(np.maximum(.0001,diff)/max(.0001,dt0[i-1]))
            penalty=(1.0 if qs[i-1] in holds else 2.65)*(np.hypot(1,ratio*2)-1)
            penalty[diff<min(.008,steps[i-1]*.45)]=np.inf
            v=cost[None,:]+penalty
            k=v.argmin(1);cost=point+v[np.arange(len(t)),k]
        else:k=np.full(len(t),-1);cost=point
        if not np.isfinite(cost).any():raise ValueError(f'No ordered candidate at q={q}')
        nodes.append((t,likelihood));ptr.append(k)
    k=cost.argmin();path=np.empty((len(qs),2))
    for i in range(len(qs)-1,-1,-1):
        path[i]=[col[k] for col in nodes[i]];k=ptr[i][k]
    return path.T


def phrase_clock(q,t,w,locked,holds,strength=.64):
    """Robust, global, unequal-IOI second derivative with a redescending prior.

    Length compensation avoids applying a stronger regularizer to fast runs.
    Exact constraints are eliminated from the solve, never rounded or averaged.
    """
    if len(q)<3:return t.copy()
    h=np.diff(q)
    if min(h)<=0 or min(np.diff(t))<=0:raise ValueError('Attacks must be strictly ordered')
    factor=2/(h[:-1]+h[1:])
    D=sparse.diags((factor*h[1:],-np.full(len(q)-2,2.),factor*h[:-1]),(0,1,2),shape=(len(q)-2,len(q)),format='csr')
    preserve=np.array([a in holds or b in holds for a,b in zip(q,q[1:-1])])
    span=np.minimum(np.diff(t)[:-1],np.diff(t)[1:])
    width=np.clip(span*.20,.022,.082)
    x=t.copy();free=~locked
    if not np.any(free):return x
    for _ in range(16):
        diff=D@x
        bend=np.where(preserve,0.,strength/np.hypot(1,diff/width))
        fit=w/np.hypot(1,(x-t)/.030)
        A=sparse.diags(fit)+D.T @ sparse.diags(bend) @ D
        y=x.copy()
        y[free]=spsolve(A[free,:][:,free].tocsc(),(fit*t)[free]-A[free,:][:,locked] @ t[locked])
        # The feasible cell survives arbitrarily short grace-adjacent values.
        delta=np.minimum(.39*np.diff(t),.055)
        y=np.clip(y,t-np.r_[.080,delta],t+np.r_[delta,.080])
        if np.max(abs(y-x))<.00005:return y
        x=y
    return x


def audit_scales(q,t,guide):
    """Keep signed neighboring residuals for every admissible dyadic scale."""
    rows=[]
    for size in (1,2,4,8,16,32):
        if len(q)<=2*size:continue
        d=np.diff(t) if size==1 else t[size:]-t[:-size]
        base=guide[size:]-guide[:-size]
        r=np.log(np.maximum(.001,base)/np.maximum(.001,d))
        a,b=r[:-size],r[size:]
        for sign,label in ((1,'fast_slow'),(-1,'slow_fast')):
            v=np.minimum(sign*a,-sign*b)
            indices=np.flatnonzero(v>0)
            k=indices[np.argmax(v[indices])] if len(indices) else None
            rows.append(dict(events=size,direction=label,changes=int(len(indices)),worst_q=None if k is None else float(q[k+size]),max_signed_log_ratio=None if k is None else float(v[k])))
    return rows


def estimate(out,score,f,lo,hi,reviewed,config,master):
    from .alignment_pipeline import correct_guide
    import soundfile as sf
    info=sf.info(str(master));duration=info.frames/info.samplerate
    total=qvalue(score['total_q'])
    hop=float(config.get('route_hop_seconds',.020))
    if not .008<=hop<=.08:raise ValueError('Invalid route hop')
    duration=reviewed.get(total,{}).get('seconds',duration)
    q,t=_prior(score,duration,hop,reviewed)
    x,y,groups,holds=_features(score,f,lo,hi,q,t)
    if len(groups)<2:raise ValueError('Use explicit timing for single attacks')
    raw=[np.interp(multiscale(x,y,weight,hop),np.arange(len(t)),t) for weight in ((.46,.48,.06),(.28,.35,.37))]
    # A correction between far-away anchors must not push an already aligned
    # interior phrase off by a beat. Localize each pin, with time-monotone maps.
    def bind(v):
        nodes={**reviewed}
        fixed=np.array([r['seconds'] for r in reviewed.values()])
        for a in np.arange(0,len(v),max(1,round(1.6/hop))):
            if not len(fixed) or min(abs(fixed-t[a]))>max(.9,abs(v[a]-t[a])*1.5):
                if all((q[a]-pos)*(v[a]-r['seconds'])>0 for pos,r in reviewed.items()):
                    nodes[float(q[a])]={'seconds':v[a]}
        return correct_guide(q,v,nodes) if reviewed else v
    routes=[bind(v) for v in raw]
    qs=np.array(sorted(groups))
    sample=np.array([np.interp(qs,q,v) for v in routes])
    from .velocity import path
    full=path(x,y,q,t,routes,reviewed,holds,stiffness=float(config.get('velocity_weight',.33)))
    phase=bind(full)
    seed=np.interp(qs,q,phase)
    # Velocity is the primary path. Alternative acoustic evidence still
    # contributes candidates when the primary path misses an attack.
    alternative=np.where(abs(sample[1]-seed)<abs(sample[0]-seed),sample[1],sample[0])

    ticks,support=_ordered(qs,groups,seed,alternative,f['ts'],f,lo,reviewed,holds)
    cache=out/'native-partials.npy';keyfile=out/'native-partials.sha256'
    with Path(master).open('rb') as stream:
        key=hashlib.file_digest(stream,'sha256').hexdigest() if hasattr(hashlib,'file_digest') else hashlib.sha256(stream.read()).hexdigest()
    if not(cache.is_file() and keyfile.is_file() and keyfile.read_text()==key):
        bank=curves(master,info.channels)
        np.save(cache,bank);keyfile.write_text(key)
    else:bank=np.load(cache,mmap_mode='r',allow_pickle=False)
    exact=np.array([bool(reviewed.get(a,{}).get('exact')) for a in qs])
    measured=[]
    for i,(position,u) in enumerate(zip(qs,ticks)):
        measured.append(locate(bank,u,list(groups[position]),ticks[i-1] if i else 0.,ticks[i+1] if i+1<len(qs) else duration,(4,9,16)))
    native,quality,spread=np.array(measured).T
    confidence=np.clip(quality*1.7,0.,1.)/(1+(spread/.038)**2)
    observed=ticks+confidence*(native-ticks)
    observed[exact]=ticks[exact]
    fitted=phrase_clock(qs,observed,.3+confidence+np.clip(support,.0,1.),exact,holds,float(config.get('phrase_strength',.64)))
    fitted=np.clip(fitted,max(0.,t[0]),min(t[-1],duration-1/info.samplerate))
    for a,pin in reviewed.items():
        if a in groups:continue
        k=np.searchsorted(qs,a)
        if k>0 and k<len(qs) and not fitted[k-1]<pin['seconds']<fitted[k]:
            raise ValueError(f'Non-attack clock boundary requires attack review at q={a}')
    if np.any(np.diff(fitted)<=0):raise ValueError('Nonmonotone fitted clock')
    diagnostics=dict(route_disagreement_ms=np.quantile(abs(sample[0]-sample[1])*1000,[.90,.99,1]).tolist(),
        native_residual_ms=np.quantile(abs(fitted-native)*1000,[.90,.99,1]).tolist(),
        signed_scale_scan=audit_scales(qs,fitted,seed),scope='within-model consistency only; not measured accuracy')
    rows=[dict(q=float(a),seconds=float(fitted[i]),seed=float(seed[i]),pitch_attack_evidence=float(support[i]),
        pitches=sorted(groups[a]),reviewed_constraint=bool(a in reviewed),state_route=float(sample[0,i]),
        onset_route=float(sample[1,i]),ordered=float(ticks[i]),native=float(native[i]),native_agreement=float(quality[i]),
        native_spread_ms=float(spread[i]*1000),observed=float(observed[i]),is_fermata=a in holds)
        for i,a in enumerate(qs)]
    guide=routes[0].copy()
    if qs[0]>0:guide[q<=qs[0]]=np.interp(q[q<=qs[0]],[0.,qs[0]],[0.,fitted[0]])
    return qs,fitted,rows,q,guide,dict(diagnostics=diagnostics,route_hop_seconds=hop,native_hop_seconds=.001),dict(method='dual multiscale pitch-state and spectral-attack corridors with joint time and velocity Viterbi',tempo_prior=score.get('tempo_prior',{}))
