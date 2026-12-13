"""Local scale and co-articulation constraints for measured grace groups."""
from collections import defaultdict
import numpy as np
from scipy.signal import find_peaks

UNIT = {'128th':1/32, '64th':1/16, '32nd':1/8, '16th':1/4, 'eighth':.5, 'quarter':1.}


def resolve(groups, rows, ts, rise, pitch_low, qs, times):
    # Keep explicit time theft, unpitched notes, trill endings and unresolved
    # ownership on their own source-based path. Never borrow a prior bar's peak
    # simply because neighboring timbres share a pitch class.
    stacks = defaultdict(list)
    for g,r in zip(groups,rows):
        if g['ownership']!='before_following' or not r['clusters']:
            continue
        members={m['id']:m for m in g['members']}
        signature=[]
        for node in r['clusters']:
            m=members[node['ids'][0]]
            attr=m.get('grace_attributes',{})
            if ('steal-time-previous' in attr or 'steal-time-following' in attr or
                'make-time' in attr or m.get('written_type') not in UNIT):
                signature=[]
                break
            signature.append((m['written_type'], attr.get('slash')=='yes'))
        if signature:
            stacks[(g['q'],tuple(signature))].append(r)
    for (q,signature),stack in stacks.items():
        end=stack[0]['boundary_seconds']
        if end<.028*len(signature):
            continue
        # The local pulse is estimated on each side separately. Taking the
        # shorter side avoids spanning a fermata at a re-entry.
        lo,hi=max(qs[0],q-1),min(qs[-1],q+1)
        pulse=[(float(np.interp(u,qs,times))-end)/(u-q) for u in (lo,hi) if u!=q]
        if not pulse or min(pulse)<=0:
            continue
        widths=np.array([min(.135, min(pulse)*UNIT[k]*(.25 if slash else 1.)) for k,slash in signature])
        widths=np.maximum(widths,.024)
        widths*=min(1.,.42/widths.sum(),end/widths.sum())
        total=widths.sum()
        begin=max(0.,end-2*total)
        ii=np.flatnonzero((ts>=begin)&(ts<=end-min(.021,widths[-1]*.72)))
        if len(ii)<len(signature)+1:
            continue
        tt=ts[ii]
        tails=np.cumsum(widths[::-1])[::-1]
        costs=None
        backtrace=[]
        for j,duration in enumerate(widths):
            pitches=sorted({p-pitch_low for row in stack for p in row['clusters'][j]['pitches']})
            env=np.log1p(rise[ii][:,pitches]).astype(float)
            # Keep octave and unison doublings together without multiplying
            # evidence for duplicate instruments or assuming separate stems.
            ref=np.maximum(.35,np.percentile(env,88,axis=0))
            acoustic=np.percentile(np.minimum(1.45,env/ref),60,axis=1)
            local=-acoustic+.48*((tt-end+tails[j])/max(duration,.024))**2
            if costs is not None:
                dt=tt[:,None]-tt[None,:]
                w=widths[j-1]
                transition=np.where((dt>=min(.021,w*.72))&(dt<=w*1.95),
                                    .73*((dt-w)/w)**2, np.inf)
                mat=transition+costs[None,:]
                jump=np.argmin(mat,axis=1)
                costs=local+mat[np.arange(len(tt)),jump]
                backtrace.append(jump)
            else:
                costs=local
        costs+=.73*((end-tt-widths[-1])/widths[-1])**2
        if not np.any(np.isfinite(costs)):
            continue
        path=[int(np.argmin(costs))]
        for jump in reversed(backtrace):
            path.append(int(jump[path[-1]]))
        path.reverse()
        for row in stack:
            row['unconstrained_seconds']=[c['seconds'] for c in row['clusters']]
            row['contextual_pulse_seconds']=float(min(pulse))
            row['contextual_widths_seconds']=widths.tolist()
            row['linked_groups']=len(stack)
            row['search_interval']=[begin,end]
            for j,node in enumerate(row['clusters']):
                native=np.asarray(node['pitches'],int)-pitch_low
                e=np.log1p(rise[ii][:,native]).mean(1)
                k=path[j]
                node.update(seconds=float(tt[k]),end_seconds=float(tt[path[j+1]]) if j+1<len(path) else end,
                            is_local_peak=bool(k in find_peaks(e,prominence=.01)[0]),pitch_attack_evidence=float(e[k]))
            row['status']='audio_peak_candidate' if all(
                c['is_local_peak'] and c['pitch_attack_evidence']>.4 for c in row['clusters']) else 'ambiguous_audio_candidate'
    return rows
