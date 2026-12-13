"""Port of the continuous velocity lattice from recording-transplant.

The state is phase and slope. Use the symmetric L1 distance transform over
velocity, an explicit ambiguity corridor and an acoustically scored path.
"""
import os
import numpy as np
from scipy.ndimage import gaussian_filter1d
from numba import njit

@njit(cache=bool(os.environ.get("NUMBA_CACHE_DIR")))
def decode(surface, centres, step, vlow, vhigh, stiffness):
    n,w = surface.shape
    speeds = vhigh-vlow+1
    path = np.zeros((n,w,speeds),np.uint8)
    prev = np.full((w,speeds),-1e10)
    prev[w//2,:] = 0.
    for i in range(1,n):
        score = prev.copy()
        velocity = np.empty((w,speeds),np.uint8)
        # L1 distance transform over velocity: the optimal prior speed for each
        # phase and current speed, with exact symmetric acceleration cost.
        for k in range(w):
            for u in range(speeds):
                velocity[k,u] = u
            for u in range(1,speeds):
                p = score[k,u-1]-stiffness[i]
                if p>score[k,u]:
                    score[k,u]=p
                    velocity[k,u]=velocity[k,u-1]
            for u in range(speeds-2,-1,-1):
                p = score[k,u+1]-stiffness[i]
                if p>score[k,u]:
                    score[k,u]=p
                    velocity[k,u]=velocity[k,u+1]
        cur = np.full_like(prev,-1e10)
        drift = centres[i]-centres[i-1]
        for k in range(w):
            for u in range(speeds):
                v = u+vlow
                pk = k + drift-v
                if 0<=pk<w:
                    cur[k,u] = score[pk,u]+surface[i,k]-.036*abs(np.log(v/step))
                    path[i,k,u]=velocity[pk,u]
        prev = cur
    k=w//2
    if np.max(prev[k]) < -1e9:
        raise ValueError('Unreachable physical endpoint')
    u=np.argmax(prev[k])
    result=np.empty(n,np.int64)
    for i in range(n-1,0,-1):
        result[i]=centres[i]+k-w//2
        pk=k+centres[i]-centres[i-1]-(u+vlow)
        u,k=path[i,k,u],pk
    result[0]=centres[0]+k-w//2
    return result

def normalized(x):
    return x/np.maximum(.00001,np.linalg.norm(x,axis=1,keepdims=True))

def path(x,y,q,t,routes,pins,holds,step_seconds=.090,stiffness=.33):
    # The score and audio arrays share a broad tempo-prior clock, not the
    # fitted clock. At each level the slope may freely depart from that prior.
    step=max(3,int(round(step_seconds/(t[1]-t[0]))))
    N=(len(t)-1)//step
    if N<2:return np.interp(q,q,routes[0])
    ticks=np.arange(N+1)*step
    c=np.interp(.5*(routes[0][ticks]+routes[1][ticks]),t,np.arange(len(t)))
    centers=np.rint(c).astype(np.int64);centers[0]=0;centers[-1]=len(t)-1
    gap=np.max(np.abs(routes[0]-routes[1]))
    radius=int(np.ceil(min(6.,2.6+.53*gap)/(t[1]-t[0])))
    columns=np.arange(-radius,radius+1)
    surface=np.empty((len(ticks),len(columns)),np.float32)
    def combine(a):
        state=gaussian_filter1d(a[0],1.1,axis=0)
        velocity=gaussian_filter1d(a[0],2.3,axis=0,order=1)
        return np.ascontiguousarray(np.column_stack([normalized(z)*np.sqrt(w) for z,w in
            ((state,.47),(a[1],.31),(gaussian_filter1d(a[2],1.15,axis=0),.135),(velocity,.085))]),np.float32)
    A,B=combine(x),combine(y)
    sigma=max(1.,step/3.)
    A=gaussian_filter1d(A,sigma,axis=0)[ticks]
    B=gaussian_filter1d(B,sigma,axis=0)
    for i,j in enumerate(centers):
        a=max(0,j-radius);b=min(len(B),j+radius+1);k=a-j+radius
        surface[i]=-1e8
        surface[i,k:k+b-a]=B[a:b]@A[i]
    phase_weight=.009*np.log1p((columns*(t[1]-t[0])/.43)**2)
    surface-=phase_weight[np.newaxis,:]
    penalty=np.full(len(ticks),stiffness,np.float64)
    for pos in holds:
        i=np.searchsorted(q[ticks],pos)
        penalty[max(0,i-3):i+4]*=.2
    for pos,p in pins.items():
        i=int(np.round(np.interp(pos,q[ticks],np.arange(len(ticks)))))
        if not 0<i<len(ticks)-1:continue
        off=np.interp(pos,q,t)-t[ticks[i]]
        residual=t[0]+(centers[i]+columns)*(t[1]-t[0])+off-p['seconds']
        surface[i]-=np.minimum(20.,1.6*np.log1p((residual/.065)**2))
    for span in (3,5):
        try:
            selected=decode(surface,centers,step,1,step*span,penalty)
            return np.interp(q,np.r_[q[ticks[:-1]],q[-1]],t[selected])
        except ValueError:
            if span==5:raise
