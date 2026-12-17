"""geom.pkl -> curves JSON for build.mjs. Model frame (um): X = image x + 10, Y = image y + 10, Z = slice + 10."""
import pickle, json, sys, numpy as np
from collections import defaultdict
from s4_geometry import O, SHAPE, PAD, Geo
STEP=0.018
def spans_for(r,s,r0,r1,bl0,bl1):
    """constant at both ends over the blend zones, then changing no faster than one 1.8 % stair per 0.8 radius"""
    n=len(s); r=r.copy(); L=s[-1]
    if r0 is not None: r[s<=bl0]=np.minimum(r[s<=bl0],r0)
    if r1 is not None: r[L-s<=bl1]=np.minimum(r[L-s<=bl1],r1)
    for a,b in ((s<=bl0,'f'),(L-s<=bl1,'l')): 
        if a.any(): r[a]=r[a].min() if (b=='f' and r0 is not None) or (b=='l' and r1 is not None) else np.median(r[a])
    k=STEP/.8
    for i in range(1,n): r[i]=min(r[i],r[i-1]+k*(s[i]-s[i-1]))
    for i in range(n-2,-1,-1): r[i]=min(r[i],r[i+1]+k*(s[i+1]-s[i]))
    return r
def export(g,path,name='Hernandez Fig 1 network',only=None):
    X=g.X; R=g.R; pts=[]; pid={}; curves=[]; cnt=defaultdict(int); joint=defaultdict(list); exitset={int(x['idx'][0]):x for x in g.exits}
    for c in g.C:
        for i in c: cnt[int(i)]+=1
    def P(i,xyz): 
        if i is not None and i in pid: return pid[i]
        pts.append([round(float(xyz[2])+PAD,5),round(float(xyz[1])+PAD,5),round(float(xyz[0])+PAD,5)])
        if i is not None: pid[i]=len(pts)-1
        return len(pts)-1
    # radius of the through-vessel at every junction (narrower side)
    thr={}; SH=getattr(g,'short',{})
    for c in g.C:
        for k in range(1,len(c)-1):
            if cnt[int(c[k])]>1: thr[int(c[k])]=max(thr.get(int(c[k]),0),min(np.median(R[c[max(0,k-4):k]]),np.median(R[c[k+1:k+5]])))
    for ci,c in enumerate(g.C):
        if only is not None and ci not in only: continue
        c=c.astype(int); cuts=[0]+[k for k in range(1,len(c)-1) if cnt[c[k]]>1]+[len(c)-1]; nodes=[]; d=[]; cut=[]
        for q,(a,b) in enumerate(zip(cuts[:-1],cuts[1:])):
            seg=c[a:b+1]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(X[seg],axis=0),axis=1))]; L=s[-1]; r=R[seg].copy()
            if len(r)>4: r[0]=r[1]; r[-1]=r[-2]
            rm=np.median(r); bl=min(1.5*rm,.40*L); e0=seg[0] in exitset; e1=seg[-1] in exitset
            r0=r1=None
            if a==0 and not e0 and c[0] in thr: r0=.93*thr[c[0]]
            if b==len(c)-1 and not e1 and c[-1] in thr: r1=.93*thr[c[-1]]
            r=spans_for(r,s,r0,r1,bl if not e0 else rm+2.2,bl if not e1 else rm+2.2)
            # nodes of this section
            lo=0.; hi=L; pre=[]; post=[]
            if e0: w=SH.get(int(seg[0]),r[0]+2.0); pre=[w/2]; lo=w
            if e1: w=SH.get(int(seg[-1]),r[-1]+2.0); post=[L-w/2]; hi=L-w
            m=max(1,int(round((hi-lo)/np.clip(.9*rm,2.0,6.)))); mid=np.linspace(lo,hi,m+1); t=np.unique(np.round(np.r_[0,pre,mid,post,L],6)); t=t[np.r_[True,np.diff(t)>.25]]; t[-1]=L
            if len(t)==2 and L>3: t=np.array([0,L/2,L])
            mids=(t[1:]+t[:-1])/2; rr=np.interp(mids,s,r)
            lev=np.round(np.log(rr)/STEP*1.0); lv=lev.copy()                # quantise with hysteresis
            for k in range(1,len(lv)): lv[k]=lv[k-1] if abs(np.log(rr[k])/STEP-lv[k-1])<.8 else lev[k]
            z0=mids<=bl; z1=L-mids<=bl
            if z0.any(): lv[z0]=lv[z0][0] if r0 is None else lv[z0].min()
            if z1.any(): lv[z1]=lv[z1][-1] if r1 is None else lv[z1].min()
            dd=2*np.exp(lv*STEP); xyz=np.c_[tuple(np.interp(t,s,X[seg][:,k]) for k in range(3))]
            for k in range(0 if not nodes else 1,len(t)):
                i=seg[0] if k==0 else seg[-1] if k==len(t)-1 else None
                nodes.append(P(int(i) if i is not None else None,X[i] if i is not None else xyz[k])); d.append(round(float(dd[max(0,k-1)]),5)); cut.append(None)
            pc=round(float(np.clip(100*bl/L,5,45)),3)
            if q>0: cut[len(cut)-len(t)][1]=pc
            if b<len(c)-1: cut[-1]=[pc,10]
        curves.append(dict(name='V%04d'%(ci+1),nodes=nodes,d=d,cut=[x or None for x in cut]))
    box=[float(SHAPE[2]-1+2*PAD),float(SHAPE[1]-1+2*PAD),float(SHAPE[0]-1+2*PAD)]
    json.dump(dict(name=name,points=pts,curves=curves,box=box),open(path,'w')); print('points',len(pts),'curves',len(curves),'box',box)
def load(p=O+r'\geom.pkl'):
    g=Geo(); g.__dict__.update(pickle.load(open(p,'rb'))); return g
def tweak(g,path=O+r'\tweaks.json'):
    """local thinning at places the kernel refused: [[z,y,x],reach um,factor]"""
    import os
    if not os.path.exists(path): return
    for at,reach,f,*o in json.load(open(path)):
        if o: d=np.linalg.norm(g.X-np.array(at,float),axis=1); k=d<reach; g.R[k]=f; print('radius set',at,k.sum()); continue
        d=np.linalg.norm(g.X-np.array(at,float),axis=1); w=np.clip((reach-d)/(.4*reach),0,1); g.R=np.maximum(g.R*(1-(1-f)*w),1.4); print('thinned',at,(w>0).sum(),'points')
if __name__=='__main__':
    import sys; a=sys.argv; g=load(a[1]) if len(a)>1 else load(); tweak(g); export(g,a[2] if len(a)>2 else O+r'\curves.json')
