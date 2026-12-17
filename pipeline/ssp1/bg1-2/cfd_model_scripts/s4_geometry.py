"""Smooth, sized, collision-free centreline with exits square to the domain faces.
Image frame = (z,y,x) um. Domain = image box grown by PAD=10 um on every side.  Output: geom.pkl (curves, radii, exits)."""
import sys, pickle, numpy as np, numba as nb, networkx as nx
from collections import defaultdict
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
from s3_graph import Net,plen,resample,faces,NORM,O,SHAPE,endtan
PAD=10.0; LO=np.array([-PAD]*3); HI=SHAPE-1+PAD; GAP=1.0; RMIN=1.6; GEO=3.0
FACE=dict(z0=(0,-1),z1=(0,1),y0=(1,-1),y1=(1,1),x0=(2,-1),x1=(2,1))
A=np.linspace(0,2*np.pi,16,endpoint=False)
def frame(T):
    r=np.where(np.abs(T[:,:1])<.9,np.array([[1.,0,0]]),np.array([[0,1.,0]])); u=np.cross(T,r); u/=np.linalg.norm(u,axis=1,keepdims=True); return u,np.cross(T,u)
def tang(P,k=3):
    n=len(P); i=np.arange(n); T=P[np.minimum(n-1,i+k)]-P[np.maximum(0,i-k)]; L=np.linalg.norm(T,axis=1,keepdims=True); T=T/np.maximum(L,1e-6); T[L[:,0]<1e-6]=[1,0,0]; return T
def fwhm(V,P,rguess,rmax=30.):
    """half-maximum radius (median of the lateral rays) at every point"""
    out=np.full(len(P),np.nan); T=tang(P); u,v=frame(T); R=np.arange(0,min(rmax,2.6*rguess+5),.25)
    d=np.cos(A)[None,:,None]*u[:,None]+np.sin(A)[None,:,None]*v[:,None]
    pr=ndi.map_coordinates(V,(P[:,None,None]+d[:,:,None]*R[None,None,:,None]).reshape(-1,3).T,order=1,mode='nearest').reshape(len(P),16,len(R))
    core=np.median(pr[:,:,:max(2,int(.5*rguess/.25))],axis=(1,2)); bg=np.percentile(pr.min(2),30,axis=1); half=bg+.5*(core-bg)
    below=pr<half[:,None,None]; has=below.any(2); k=np.clip(below.argmax(2),1,len(R)-1)
    p1=np.take_along_axis(pr,(k-1)[...,None],2)[...,0]; p2=np.take_along_axis(pr,k[...,None],2)[...,0]
    r=R[k-1]+(p1-half[:,None])/np.maximum(p1-p2,1e-6)*.25; ok=has&(np.abs(d[:,:,0])<.6)&(core>bg)[:,None]
    r=np.where(ok,r,np.nan)
    for i in range(len(P)):
        if ok[i].sum()>=4: out[i]=np.nanmedian(r[i])
    return out
def pair_trunks(G,rad):
    """at every junction the best-aligned (and widest) pair runs on as one curve"""
    nxt={}; 
    for n in G.N:
        ends=[]
        for e in set(G.adj[n]):
            a,b,P=G.E[e]
            for side,m in ((0,a),(1,b)):
                if m==n: Q=P if side==0 else P[::-1]; ends.append((e,side,-endtan(resample(Q,1.),int(max(6,2*rad[e]))),rad[e]))
        best=[]; 
        for i in range(len(ends)):
            for j in range(i+1,len(ends)):
                if ends[i][0]==ends[j][0]: continue
                kink=np.degrees(np.arccos(np.clip(-ends[i][2]@ends[j][2],-1,1))); rm=max(x[3] for x in ends); best.append((kink+60*(2-(ends[i][3]+ends[j][3])/rm),i,j))
        if best and G.deg(n)>=2: _,i,j=min(best); nxt[ends[i][:2]]=ends[j][:2]; nxt[ends[j][:2]]=ends[i][:2]
    used=set(); chains=[]
    def walk(e,side):           # leave e through `side`
        out=[]; seen={G.E[e][0],G.E[e][1]}
        while (e,side) in nxt:
            f,fs=nxt[(e,side)]
            far=G.E[f][1-fs]
            if f in used or far in seen: break
            used.add(f); seen.add(far); out.append((f,fs)); e,side=f,1-fs
        return out,seen
    for e in sorted(G.E,key=lambda e:-rad[e]*plen(G.E[e][2])):
        if e in used: continue
        used.add(e); fw,s1=walk(e,1)
        # walking backwards must not revisit nodes of the forward part
        bw=[]; cur=(e,0); seen=s1
        while cur in nxt:
            f,fs=nxt[cur]; far=G.E[f][1-fs]
            if f in used or far in seen: break
            used.add(f); seen.add(far); bw.append((f,1-fs)); cur=(f,1-fs)
        chains.append(bw[::-1]+[(e,0)]+fw)
    return chains               # list of (edge, entering side): side 0 = traversed a->b
@nb.njit(cache=True)
def geo_filter(I,J,start,nbr,wt,lim):
    """keep pairs whose distance along the network exceeds lim"""
    keep=np.ones(len(I),np.bool_); n=len(start)-1; D=np.full(n,1e9); st=np.empty(200000,np.int64); cur=-1; touched=np.empty(200000,np.int64); nt=0
    order=np.argsort(I)
    k=0
    while k<len(I):
        i=I[order[k]]; m=k; L=0.
        while m<len(I) and I[order[m]]==i: L=max(L,lim[order[m]]); m+=1
        for t in range(nt): D[touched[t]]=1e9
        nt=0; h=0; q=0; st[q]=i; q+=1; D[i]=0; touched[nt]=i; nt+=1
        while h<q and q<199000:
            x=st[h]; h+=1
            for a in range(start[x],start[x+1]):
                y=nbr[a]; d=D[x]+wt[a]
                if d<L and d<D[y]-1e-9:
                    if D[y]>1e8: touched[nt]=y; nt+=1
                    D[y]=d; st[q]=y; q+=1
        for t in range(k,m):
            p=order[t]
            if D[J[p]]<lim[p]: keep[p]=False
        k=m
    return keep
class Geo:
    def csr(s):
        a=np.concatenate([c[:-1] for c in s.C]); b=np.concatenate([c[1:] for c in s.C]); w=np.linalg.norm(s.X[a]-s.X[b],axis=1)
        s0=np.r_[a,b]; s1=np.r_[b,a]; w=np.r_[w,w]; o=np.argsort(s0,kind='stable'); s.start=np.r_[0,np.cumsum(np.bincount(s0,minlength=len(s.X)))].astype(np.int64); s.nbr=s1[o].astype(np.int64); s.wt=w[o]
    def pairs(s,gap,slack=0.):
        """points of different vessel stretches whose tubes come closer than gap"""
        s.csr(); X,R=s.X,s.R; out=[]
        for lo,hi in ((0,4),(4,9),(9,99)):
            big=np.where((R>=lo)&(R<hi))[0]
            if not len(big): continue
            sm=np.where(R<hi)[0]; t=cKDTree(X[sm]); rr=R[big].max()+min(hi,R[sm].max())+gap+slack
            for c in range(0,len(big),4000):
                q=big[c:c+4000]; L=t.query_ball_point(X[q],R[q]+min(hi,R[sm].max())+gap+slack)
                i=np.repeat(q,[len(l) for l in L]); j=sm[np.concatenate([np.array(l,int) for l in L])] if len(i) else np.empty(0,int)
                d=np.linalg.norm(X[i]-X[j],axis=1); k=(d<R[i]+R[j]+gap+slack)&((R[j]<R[i])|((R[j]==R[i])&(j<i))|((R[j]>=lo)&(R[i]>R[j])))&(i!=j); out.append(np.c_[i[k],j[k]])
        Q=np.unique(np.vstack(out),axis=0) if out else np.empty((0,2),int); I,J=Q[:,0],Q[:,1]
        keep=geo_filter(I.astype(np.int64),J.astype(np.int64),s.start,s.nbr,s.wt,GEO*(R[I]+R[J])+2.0); return I[keep],J[keep]
def build(G,ex,V,edt,log=print):
    Zs=np.load(O+r'\z.npy',mmap_mode='r')
    rg={}; prof={}
    for e,(a,b,P) in G.E.items():
        Q=resample(P,1.); i=tuple(np.clip(np.round(Q).astype(int),0,SHAPE-1).T); t=float(np.percentile(edt[i],60)); rg[e]=np.clip(t,2.,20.)
        f=fwhm(V,Q,rg[e]); s=np.arange(len(Q))*plen(Q)/max(1,len(Q)-1); L=s[-1]
        ra=edt[tuple(np.clip(np.round(Q[0]).astype(int),0,SHAPE-1))] if G.deg(a)>1 else 0; rb=edt[tuple(np.clip(np.round(Q[-1]).astype(int),0,SHAPE-1))] if G.deg(b)>1 else 0
        core=(s>min(ra+1,.35*L))&(s<L-min(rb+1,.35*L))&np.isfinite(f)
        prof[e]=(s/L,f,core)
    import robust; V2=ndi.gaussian_filter(V,1.0); nr=0; wide={}        # dim vessels: per-ray readings drown in noise, use the averaged profile
    for e,(a,b,P) in G.E.items():
        L=plen(P)
        if L<15: continue
        Q=resample(P,1.); i=tuple(np.clip(np.round(Q).astype(int),0,SHAPE-1).T); z=np.median(Zs[i])
        if not (L>30 or z<3): continue
        r,_=robust.ring_r(V2,Q); sf,f,core=prof[e]; m=np.nanmedian(f[core]) if core.sum()>=2 else np.nan; rr=np.nanmedian(r)/1.1
        if np.isfinite(rr) and (not np.isfinite(m) or rr>1.35*m or z<3): prof[e]=(sf,np.where(np.isfinite(r),r/1.1,rr),np.ones(len(Q),bool)); rg[e]=wide[e]=float(np.clip(rr,2,20)); nr+=1
    log('averaged-profile radius used on %d dim segments'%nr)
    med={e:(float(np.nanmedian(p[1][p[2]])) if p[2].sum()>=2 else np.nan) for e,p in prof.items()}
    # no reading: use the distance to the wall of the segmented vessel, scaled to agree with the half-maximum radii on average
    k=np.nanmedian([med[e]/rg[e] for e in med]); log('half-max / wall-distance radius ratio %.2f, no half-max reading on %d segments'%(k,sum(np.isnan(v) for v in med.values())))
    rad={e:float(np.clip(v if np.isfinite(v) else k*rg[e],RMIN,22)) for e,v in med.items()}
    rad={e:(r if r<1.9*rg[e]+1 else float(np.clip(1.4*rg[e],RMIN,22))) for e,r in rad.items()}
    chains=pair_trunks(G,rad); g=Geo(); X=[]; R=[]; C=[]; nid={}; g.ename=[]; g.exits=[]; own=[]
    def node(n):
        if n not in nid: nid[n]=len(X); X.append(G.N[n]); R.append(0.); own.append(-1)
        return nid[n]
    for ch in chains:
        idx=[]; secs=[]
        for e,side in ch:
            a,b,P=G.E[e]; sf,f,core=prof[e]
            if side: a,b,P=b,a,P[::-1]; sf,f,core=1-sf[::-1],f[::-1],core[::-1]
            Q=resample(P,1.2); m=len(Q); t=np.linspace(0,1,m)
            if core.sum()>=12:
                y=np.interp(t,sf[core],ndi.median_filter(f[core],9,mode='nearest')); y=ndi.gaussian_filter1d(y,8,mode='nearest'); y=np.clip(y,.72*rad[e],1.4*rad[e])
            else: y=np.full(m,rad[e])
            y=np.clip(y,RMIN,22); ia=node(a) if not idx else idx[-1]; s0=len(idx)-1 if idx else 0
            if not idx: idx.append(ia)
            for q,r in zip(Q[1:-1],y[1:-1]): idx.append(len(X)); X.append(q); R.append(r); own.append(e)
            ib=node(b); idx.append(ib); R[ia]=max(R[ia],y[0]); R[ib]=max(R[ib],y[-1]); secs.append((e,s0,len(idx)-1))
        C.append(idx); g.ename.append(secs)
    rad_edge=rad; nodeof={v:k for k,v in nid.items()}
    # exits: run on to the domain face
    for ci,idx in enumerate(C):
        for end in (0,-1):
            n=nodeof.get(idx[end])
            if n not in ex: continue
            f=ex[n]; ax,sg=FACE[f]; plane=HI[ax] if sg>0 else LO[ax]; p=np.array(X[idx[end]]); seq=idx if end==-1 else idx[::-1]; r=R[seq[-2]]; R[seq[-1]]=r
            t=endtan(np.array([X[i] for i in seq[::-1][:10]]),9); D=abs(plane-p[ax]); q=p+t*min(D,.6*D/max(.3,abs(t[ax]))); q[ax]=plane
            m=max(4,int(np.ceil(np.linalg.norm(q-p)/1.2))); new=[]
            for w in np.linspace(0,1,m+1)[1:]: new.append(len(X)); X.append(p+w*(q-p)); R.append(r); own.append(-2)
            if end==-1: idx.extend(new)
            else: idx[:0]=new[::-1]; g.ename[ci]=[(e,s0+m,s1+m) for e,s0,s1 in g.ename[ci]]
            g.exits.append(dict(curve=ci,end=end,face=f,axis=ax,sign=sg,plane=float(plane),node=n))
    g.X=np.array(X); g.R=np.array(R); g.C=[np.array(c) for c in C]; g.own=np.array(own); g.rad=rad_edge; g.X0=g.X.copy(); g.R0=g.R.copy(); g.nodeof=nodeof
    return g
def straight(g):
    for x in g.exits:
        c=g.C[x['curve']]; c=c if x['end']==-1 else c[::-1]; r=g.R[c[-1]]; need=(r+2.0 if r<6 else max(5.0,8-.25*(r-6))); s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(g.X[c[::-1]],axis=0),axis=1))]
        m=min(int(np.searchsorted(s,need))+1,len(c)-2); L=c[::-1][:max(3,m)]; ax=x['axis']; o=[k for k in range(3) if k!=ax]
        P=g.X[L].copy(); w=np.linspace(1,2,len(L)); mean=(P[:,o]*w[:,None]).sum(0)/w.sum(); mean=np.clip(mean,LO[o]+r+1.5,HI[o]-r-1.5); g.X[np.ix_(L,o)]=mean
        g.X[L,ax]=x['plane']-x['sign']*np.linspace(0,max(need,1.0*(len(L)-1)),len(L)); g.R[L]=r; x['idx']=L
def relax(g,iters=400,log=print):
    n=len(g.X); prev=np.full(n,-1); nx_=np.full(n,-1); deg=np.zeros(n)
    for c in g.C: prev[c[1:-1]]=c[:-2]; nx_[c[1:-1]]=c[2:]
    inn=np.where(prev>=0)[0]; ext=g.own==-2; near=np.zeros(n)            # weaker image pull near exits
    for x in g.exits:
        c=g.C[x['curve']]; c=c if x['end']==-1 else c[::-1]; r=g.R[c[-1]]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(g.X[c[::-1]],axis=0),axis=1))]; near[c[::-1]]=np.maximum(near[c[::-1]],np.clip(1.6-(s-PAD)/(4*r+10 if r<6 else 1.6*r+10),0,1))
    pull=.10*(1-near); pull[ext]=0; fixed=np.zeros(n,bool)
    straight(g); 
    for x in g.exits: fixed[x['idx']]=True
    free=~fixed; exr=g.exits
    for it in range(iters):
        if it%10==0: I,J=g.pairs(GAP+.1,slack=.6)
        X=g.X; a,b=X[prev[inn]],X[nx_[inn]]; mid=(a+b)/2; h=np.linalg.norm(b-a,axis=1)/2; sag=np.linalg.norm(mid-X[inn],axis=1); kap=2*sag/np.maximum(h,.3)**2
        al=np.clip(.22+.9*(kap*g.R[inn]-.45),.22,.9)
        dX=np.zeros_like(X); dX[inn]=al[:,None]*(mid-X[inn])
        # smoother (4th order) part so that smoothing does not shorten gentle arcs
        lap=np.zeros_like(X); lap[inn]=mid-X[inn]; l2=np.zeros_like(X); l2[inn]=(lap[prev[inn]]+lap[nx_[inn]])/2; soft=kap*g.R[inn]<.45; dX[inn[soft]]-=.2*l2[inn[soft]]
        dX+=pull[:,None]*(g.X0-X)
        v=X[I]-X[J]; d=np.linalg.norm(v,axis=1); need=g.R[I]+g.R[J]+GAP-d; k=need>0
        if k.any():
            u=v[k]/np.maximum(d[k],1e-3)[:,None]; wi=g.R[J[k]]**2; wj=g.R[I[k]]**2; s=wi+wj; m=need[k][:,None]*u; acc=np.zeros_like(X); cnt=np.zeros(n)
            np.add.at(acc,I[k],m*(wi/s)[:,None]); np.add.at(acc,J[k],-m*(wj/s)[:,None]); np.add.at(cnt,I[k],1); np.add.at(cnt,J[k],1)
            acc/=np.maximum(cnt,1)[:,None]
            for c in g.C: acc[c]=ndi.gaussian_filter1d(acc[c],2.,axis=0,mode='nearest') if len(c)>6 else acc[c]
            dX+=1.2*acc
        q=np.linalg.norm(dX,axis=1); dX*=np.minimum(1,.8/np.maximum(q,1e-9))[:,None]; g.X=X+dX
        g.X=np.where((g.own==-2)[:,None]|fixed[:,None],g.X,np.clip(g.X,LO+g.R[:,None]+.6,HI-g.R[:,None]-.6)); straight(g)
        if it%100==99 or it==iters-1: log(it+1,'overlaps',int(k.sum()),'max overlap %.2f'%(need.max() if len(need) else 0),'kappa*r p99 %.2f max %.2f'%tuple(np.percentile(kap*g.R[inn],[99,100])))
    return g
def bend(P,r):
    """curvature x radius at every point, measured over about +-0.8 radius of arc"""
    n=len(P); k=np.clip(np.round(.8*r/1.2).astype(int),2,12); i=np.arange(n); k=np.minimum(k,np.minimum(i,n-1-i)); a,b=P[i-k],P[i+k]; A_=np.linalg.norm(a-P,axis=1);B_=np.linalg.norm(b-P,axis=1);C_=np.linalg.norm(a-b,axis=1)
    out=np.zeros(n); q=k>0; out[q]=(2*np.linalg.norm(np.cross(a-P,b-P),axis=1)/np.maximum(A_*B_*C_,1e-6)*r)[q]; return out
def fair(g,kmax=.6,rounds=16,passes=2):
    """give every curve the least extra stiffness that keeps its bend radius above r/kmax"""
    from scipy.linalg import solveh_banded
    lock={}
    for x in g.exits: lock.setdefault(x['curve'],[]).append(x['idx'])
    worst=0; cnt=np.bincount(np.concatenate(g.C),minlength=len(g.X)); thr={}
    for c in g.C:
        for i in c[1:-1]:
            if cnt[i]>1: thr[int(i)]=max(thr.get(int(i),0),g.R[i])
    for ps in range(passes):
        for ci,c in enumerate(g.C):
            n=len(c)
            if n<6: continue
            x=g.X[c].copy(); r=np.maximum(g.R[c],ndi.maximum_filter1d(g.R[c],5)); w=np.ones(n)
            for i in (0,-1):      # inside the vessel it joins, a branch may take the straightest way to the axis
                if int(c[i]) in thr: w[np.linalg.norm(x-x[i],axis=1)<thr[int(c[i])]]=.02
            w[[0,-1]]=1e6
            for idx in lock.get(ci,()): w[np.isin(c,idx)]=1e6
            lam=.3*np.clip(ndi.gaussian_filter1d(r,4,mode='nearest')[1:-1]/2.6,1,6)**4; y=x
            for it in range(rounds):
                k=bend(y,r); bad=np.where(k>kmax)[0]
                if it and not len(bad): break
                if it:
                    m=np.zeros(n,bool)
                    for b in bad: h=int(2.5*r[b]/1.2)+2; m[max(0,b-h):b+h+1]=True
                    lam[m[1:-1]]*=2.5
                ab=np.zeros((3,n)); ab[2]=w; L=lam   # upper banded form of W + D'LD, D = second difference
                ab[2,:-2]+=L; ab[2,1:-1]+=4*L; ab[2,2:]+=L; ab[1,1:-1]+=-2*L; ab[1,2:]+=-2*L; ab[0,2:]+=L
                y=solveh_banded(ab,w[:,None]*x)
            g.X[c[1:-1]]=y[1:-1]; worst=max(worst,bend(y,r).max())
    straight(g); return worst
def respace(g,h=1.2):
    """even point spacing between junctions; X0 carried along"""
    keep=set(); cnt=defaultdict(int)
    for c in g.C:
        for i in c: cnt[i]+=1
    keep={i for i,k in cnt.items() if k>1}|{c[0] for c in g.C}|{c[-1] for c in g.C}|set(g.nodeof)
    for x in g.exits: keep|=set(x['idx'].tolist())
    X,X0,R,own=[],[],[],[]; new={}
    def add(i):
        if i not in new: new[i]=len(X); X.append(g.X[i]); X0.append(g.X0[i]); R.append(g.R[i]); own.append(g.own[i])
        return new[i]
    C=[];names=[]
    for c,sec in zip(g.C,g.ename):
        k=[j for j,i in enumerate(c) if i in keep]; out=[add(c[0])]; mp={0:0}
        for a,b in zip(k[:-1],k[1:]):
            if b>a+1:
                s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(g.X[c[a:b+1]],axis=0),axis=1))]; m=max(2,int(round(s[-1]/h))); t=np.linspace(0,s[-1],m+1)[1:-1]
                for arr,dst in ((g.X,X),(g.X0,X0)): dst.extend(np.c_[tuple(np.interp(t,s,arr[c[a:b+1],q]) for q in range(3))])
                R.extend(np.interp(t,s,g.R[c[a:b+1]])); own.extend([g.own[c[a+1]]]*len(t)); out.extend(range(len(R)-len(t),len(R)))
            out.append(add(c[b])); mp[b]=len(out)-1
        C.append(np.array(out)); names.append([(e,mp[s0],mp[s1]) for e,s0,s1 in sec])
    g.X,g.X0,g.R,g.own=map(np.array,(X,X0,R,own)); g.C=C; g.ename=names; g.nodeof={new[i]:n for i,n in g.nodeof.items() if i in new}
    for x in g.exits: x['idx']=np.array([new[i] for i in x['idx']])
    return g
def squeeze(g,log=print,gap=GAP,lim=.75):
    """last resort for tubes that still touch: thin both locally"""
    for it in range(40):
        I,J=g.pairs(gap); 
        if not len(I): break
        d=np.linalg.norm(g.X[I]-g.X[J],axis=1); need=g.R[I]+g.R[J]+gap-d; f=np.ones(len(g.X)); s=1-np.minimum(.03,need/(g.R[I]+g.R[J])); np.minimum.at(f,I,s); np.minimum.at(f,J,s)
        for c in g.C: f[c]=np.minimum(f[c],ndi.minimum_filter1d(f[c],5))
        g.R=np.maximum(g.R*f,np.maximum(1.45,lim*g.R))
    I,J=g.pairs(gap*.5); log('pairs still closer than',gap*.5,':',len(I)); return I,J
if __name__=='__main__':
    src=sys.argv[1] if len(sys.argv)>1 else O+r'\net.pkl'; dst=sys.argv[2] if len(sys.argv)>2 else O+r'\geom.pkl'
    raw=np.load(O+r'\raw_fixed.npy').astype(np.float32); V=ndi.gaussian_filter(raw,.6); edt=np.load(O+r'\edt2.npy')
    N,E,ex,_=pickle.load(open(src,'rb')); G=Net({},[]); G.N=N; G.E=E; G.reindex()
    def unfold(P):
        Q=resample(P,1.)
        for rev in (0,1):
            if rev: Q=Q[::-1]
            d=np.linalg.norm(Q-Q[0],axis=1); s=np.arange(len(Q)); j=np.where((s>=4)&(s<=min(16,len(Q)-1))&(d<.72*s))[0]
            if len(j): j=j[-1]; n=max(2,int(round(d[j]))+1); Q=np.vstack([np.linspace(Q[0],Q[j],n),Q[j+1:]])
        return Q[::-1]
    for k in range(6):
        sh=[e for e,(a,b,P) in G.E.items() if a!=b and G.deg(a)>1 and G.deg(b)>1 and plen(P)<max(3.0,1.1*float(np.median(edt[tuple(np.clip(np.round(P).astype(int),0,SHAPE-1).T)])))]
        if not sh: break
        for e in sh:
            if e in G.E: G.contract(e)
        G.merge2()
    H=defaultdict(list)
    for e,(a,b,P) in G.E.items(): H[(min(a,b),max(a,b))].append(e)
    dbl=[max(v,key=lambda e:plen(G.E[e][2])) for k,v in H.items() if len(v)==2 and k[0]!=k[1] and (sum(plen(G.E[e][2]) for e in v)<34 or (np.linalg.norm(G.N[k[0]]-G.N[k[1]])<12 and max(plen(G.E[e][2]) for e in v)<60))]; print('short doubles dropped',len(dbl),[G.E[e][2][len(G.E[e][2])//2].round().tolist() for e in dbl]); G.drop(dbl); G.merge2()
    lp=[e for e,(a,b,P) in G.E.items() if a==b]; print('loops dropped',[round(plen(G.E[e][2])) for e in lp]); G.drop(lp); G.merge2()
    def zipup(G):
        R=lambda p:float(edt[tuple(np.clip(np.round(p).astype(int),0,SHAPE-1))]); nz=0
        for n in list(G.N):
            again=True
            while again and G.deg(n)>=3:
                again=False; es=sorted(set(G.adj[n]))
                for ii in range(len(es)):
                    for jj in range(ii+1,len(es)):
                        e,f=es[ii],es[jj]
                        if G.E[e][0]==G.E[e][1] or G.E[f][0]==G.E[f][1]: continue
                        P=resample(G.E[e][2] if G.E[e][0]==n else G.E[e][2][::-1],1.); Q=resample(G.E[f][2] if G.E[f][0]==n else G.E[f][2][::-1],1.); m=min(len(P),len(Q),60)
                        d,k=cKDTree(Q[:m+10]).query(P[:m]); r1,r2=sorted((np.median([R(p) for p in P[::3]]),np.median([R(p) for p in Q[::3]]))); lim=max(2.8,r1,.9*r2); far=np.where(d>lim)[0]; s=(far[0] if len(far) else m)-1
                        if s<max(5.5,1.4*R(G.N[n])+2,1.6*r2) or s>=min(len(P),len(Q))-4: continue
                        j=int(k[s]); q=(P[s]+Q[j])/2; x=max(G.N)+1; G.N[x]=q; i=max(G.E)+1
                        for h,W,c in ((e,P,s),(f,Q,j)):
                            o=G.E[h][1] if G.E[h][0]==n else G.E[h][0]; W2=W[c:].copy(); w=np.clip(1-np.arange(len(W2))/8,0,1)[:,None]; W2+=w*(q-W2[0]); G.E[h]=[x,o,W2]
                        M=(P[:s+1]+Q[k[:s+1]])/2; M[0]=G.N[n]; M[-1]=q; G.E[i]=[n,x,M]; N_=dict(G.N); G.N=N_; G.reindex(); nz+=1; again=True; break
                    if again: break
        return nz
    print('parallel branch starts joined',zipup(G)); G.merge2()
    nf=0
    for e in G.E: L0=plen(G.E[e][2]); G.E[e][2]=unfold(G.E[e][2]); nf+=plen(G.E[e][2])<L0-3
    print('folded ends straightened',nf,'edges',len(G.E))
    g=build(G,ex,V,edt); print('points',len(g.X),'curves',len(g.C),'exits',len(g.exits)); D=2*np.array(list(g.rad.values())); print('diameter pct',np.percentile(D,[1,5,25,50,75,95,99,100]).round(2))
    # vessel near slice 238, row 22, column 290: only a thin capillary is visible, haze from the wide neighbour inflated the radius
    for k,c in enumerate(g.C):
        for e,a,b in g.ename[k]:
            if np.linalg.norm(g.X[c[a:b+1]]-[236,27,284],axis=1).min()<3 and np.median(g.R[c[a:b+1]])>8: print('radius override, edge',e); g.R[c[a:b+1]]=3.2
    for rep in range(3):       # a short section between two much wider ones is a misreading, not a narrowing
        nd=0
        for k,c in enumerate(g.C):
            S=[(a,b,float(np.median(g.R[c[a:b+1]]))) for e,a,b in g.ename[k]]
            for j in range(1,len(S)-1):
                a,b,m=S[j]; lo=min(S[j-1][2],S[j+1][2]); L=np.linalg.norm(np.diff(g.X[c[a:b+1]],axis=0),axis=1).sum()
                if m<.72*lo and L<4*lo: g.R[c[a:b+1]]=np.linspace(S[j-1][2],S[j+1][2],b-a+1); nd+=1
        print('false narrowings filled',nd)
        if not nd: break
    straight(g)
    print('bend',round(fair(g,.8),2)); relax(g,250); respace(g); relax(g,200); respace(g); print('bend',round(fair(g,.75),2)); relax(g,80); respace(g); print('bend',round(fair(g,.75),2)); relax(g,30); print('bend',round(fair(g,.78,passes=3),2)); R1=g.R.copy(); GEO=6.0; squeeze(g); q=g.R/R1; print('thinned points <.95,<.8,<.6:',(q<.95).sum(),(q<.8).sum(),(q<.6).sum()); mv=np.linalg.norm(g.X-g.X0,axis=1)[g.own!=-2]; print('moved from image centre: median %.2f p95 %.2f p99 %.2f max %.2f'%tuple(np.percentile(mv,[50,95,99,100])))
    pickle.dump(g.__dict__,open(dst,'wb'))
