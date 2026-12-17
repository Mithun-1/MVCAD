"""second radius estimate: half maximum of the ring-averaged, length-averaged profile"""
import numpy as np; from scipy import ndimage as ndi
from s4_geometry import tang,frame
A=np.linspace(0,2*np.pi,24,endpoint=False)
def ring_r(V,P,rmax=26.,sl=5.):
    T=tang(P,5); u,v=frame(T); R=np.arange(0,rmax,.5); d=np.cos(A)[None,:,None]*u[:,None]+np.sin(A)[None,:,None]*v[:,None]
    q=(P[:,None,None]+d[:,:,None]*R[None,None,:,None]); S=np.array(V.shape)-1; inb=((q>=0)&(q<=S)).all(-1)
    pr=ndi.map_coordinates(V,np.clip(q,0,S).reshape(-1,3).T,order=1).reshape(q.shape[:3]); w=inb.astype(float)*(np.abs(d[:,:,:1])<.75)
    m=(pr*w).sum(1)/np.maximum(w.sum(1),1e-6); n=w.sum(1)>3; num=ndi.gaussian_filter1d(m*n,sl,axis=0,mode='constant'); den=ndi.gaussian_filter1d(n.astype(float),sl,axis=0,mode='constant'); m=num/np.maximum(den,1e-6)
    out=np.full(len(P),np.nan); con=np.zeros(len(P))
    for i in range(len(P)):
        p=m[i]; c=p[:3].mean(); 
        # background: first place where the profile flattens or turns up
        g=np.diff(p); k=3
        mn=np.minimum.accumulate(p); j=len(p)-1
        for k in range(4,len(p)-4):
            if p[k:k+5].min()>=mn[k]-.02*(c-mn[k]) and mn[k]<c-.5*(c-mn[-1]): j=k; break
        bg=mn[j]; h=.5*(c+bg); b=np.where(p[:j+1]<h)[0]
        if len(b) and c>bg and b[0]>0: k=b[0]; out[i]=.5*(k-1+(p[k-1]-h)/max(p[k-1]-p[k],1e-6)); con[i]=c-bg
    return out,con
