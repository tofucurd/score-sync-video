"""Native-sample partial-envelope measurement on an analysis copy only.

Adapted from the recording-transplant native attack detector. Combine powers,
not waveforms. Keep register-dependent windows even in monophonic recordings.
"""
import numpy as np
from scipy import fft, sparse
from scipy.ndimage import gaussian_filter1d
import subprocess
SR=12000; HOP=12
PITCH=np.arange(24,109)
def curves(path,channels):
    audio=np.frombuffer(subprocess.check_output(['ffmpeg','-v','error','-i',str(path),'-map','0:a:0','-nostdin','-ar',str(SR),'-f','f32le','-']),'<f4').reshape(-1,channels)
    n=(len(audio)-1)//HOP+1
    # Float16 storage keeps the native 1 ms grid accessible for a full movement.
    bank=np.empty((n,len(PITCH)),np.float16)
    for width,select in [(1408,PITCH<53),(768,(PITCH>=53)&(PITCH<75)),(384,PITCH>=75)]:
        hz=440*2**((PITCH[select]-69)/12)
        bins=np.fft.rfftfreq(width,1/SR)
        w=np.maximum(0,1-abs(hz[:,None]-bins)/np.maximum(1.4*SR/width,.055*hz)[:,None])
        weights=sparse.csr_matrix((w/np.maximum(w.sum(1)[:,None],.001)).astype('float32'))
        views=[np.lib.stride_tricks.sliding_window_view(np.pad(ch,(width//2,width//2)),width)[::HOP][:n] for ch in audio.T]
        window=np.hanning(width).astype('float32')
        for a in range(0,n,1200):
            mag=np.sqrt(sum(abs(fft.rfft(view[a:a+1200]*window,axis=1))**2 for view in views)/channels)
            bank[a:a+len(mag),select]=(weights@mag.T).T
    return bank

def locate(bank,centre,pitches,prev,nxt,windows):
    centre=centre*1000
    # A fast repeated note needs its own Voronoi cell. Long held notes still have historical onset uncertainty.
    lo=max(0,int(centre-min(105,.44*max(15,centre-prev*1000))))
    hi=min(len(bank)-1,int(centre+min(125,.44*max(15,nxt*1000-centre))))
    if hi<=lo+2:return centre/1000,0.,.125
    pad=90
    a=max(0,lo-pad);b=min(len(bank),hi+pad+1)
    unique=np.unique(np.clip(pitches,24,108)).astype(int)-24
    channels=np.r_[unique,np.minimum(unique+12,len(PITCH)-1),np.minimum(unique+19,len(PITCH)-1)]
    raw=bank[a:b,channels].astype(float)
    log=np.log(np.maximum(1e-6,raw)+np.maximum(.00002,np.quantile(raw,.3,axis=0)*.32))
    times=np.arange(lo,hi+1)
    choices=[]
    for width in windows:
        env=gaussian_filter1d(log,width,axis=0,order=1)
        scale=np.maximum(.003,np.quantile(abs(env),.73,axis=0))
        v=np.tanh(env/scale)
        values=.52*v[:,:len(unique)]+.32*v[:,len(unique):2*len(unique)]+.16*v[:,2*len(unique):]
        agree=np.quantile(values,.65,axis=1)
        z=agree[times-a]-.18*((times-centre)/68.)**2
        k=int(np.argmax(z))
        # Quadratic interpolation in the physical envelope, with 1 ms support.
        sub=0.
        if 0<k<len(z)-1:
            denom=z[k-1]-2*z[k]+z[k+1]
            if denom<0:sub=np.clip(.5*(z[k-1]-z[k+1])/denom,-.5,.5)
        choices.append(((times[k]+sub)/1000,float(agree[times[k]-a])))
    vals,qual=np.array(choices).T
    return float(np.median(vals)),float(np.median(qual)),float(np.ptp(vals))
