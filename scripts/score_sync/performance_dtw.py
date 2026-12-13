# Ported from recording-transplant/scripts/dtw.py
"""Slope-flexible acoustic DTW for long fermatas and contrasting tempi."""
import numpy as np
import os
from numba import njit


# An installed skill may be read-only. Compile in memory unless a separate cache was requested.
@njit(cache=bool(os.environ.get('NUMBA_CACHE_DIR')))
def solve(cost, starts, total_b):
    rows,width = cost.shape
    back = np.zeros((rows,width),np.uint8)
    recent = np.full((6,total_b),np.inf)
    recent[0,0]=2*cost[0,0]
    for i in range(1,rows):
        cur=recent[i%6]
        cur[:]=np.inf
        for k in range(width):
            j=starts[i]+k
            if j==0: continue
            c=cost[i,k]
            best=recent[(i-1)%6,j-1]+2*c
            move=1
            sum_h=c
            sum_v=c
            for n in range(2,6):
                if k>=n-1 and j>=n:
                    sum_h+=cost[i,k-n+1]
                    val=recent[(i-1)%6,j-n]+(n+1)*sum_h/n + .018*(n-1)**1.55
                    if val<best: best,move=val,n
                if i>=n:
                    h=j-starts[i-n+1]
                    if 0<=h<width:
                        sum_v+=cost[i-n+1,h]
                    else: sum_v=np.inf
                    val=recent[(i-n)%6,j-1]+(n+1)*sum_v/n + .018*(n-1)**1.55
                    if val<best: best,move=val,n+4
            cur[j]=best
            back[i,k]=move
    if not np.isfinite(recent[(rows-1)%6,total_b-1]):raise ValueError('Disconnected corridor')
    path=np.empty((rows+total_b,2),np.int32)
    i,j,n=rows-1,total_b-1,0
    while i or j:
        path[n,0]=i;path[n,1]=j;n+=1
        move=back[i,j-starts[i]]
        if move<1:raise ValueError('Disconnected backtrack')
        if move<=5: i-=1;j-=move
        else: i-=move-4;j-=1
    path[n,0]=0;path[n,1]=0
    return path[:n+1][::-1]


def track(source,target,centers,width):
    width = min(width,len(target))
    starts=np.clip(np.rint(centers).astype('int64')-width//2,0,len(target)-width)
    c=np.empty((len(source),width),np.float32)
    for i,lo in enumerate(starts):
        c[i]=np.maximum(0,1-target[lo:lo+width]@source[i])
    p=solve(c,starts,len(target))
    return np.interp(np.arange(len(source)),p[:,0],p[:,1])
