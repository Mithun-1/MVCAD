"""v2 centreline: through-vessels chosen with the v2 diameters, constant radius per segment, smoothed and kept apart, in a 580 x 377 x 580 box (y = depth).
Works in image axes (z,y,x) with the box given by PAD, then writes model axes x = col+10.5, y = slice+8, z = 569.5-row.  -> work/geom.pkl"""
import sys,pickle,numpy as np; from collections import Counter,defaultdict; from scipy.spatial import cKDTree; import scipy.ndimage as ndi
sys.path.insert(0,'../cfd_model/scripts'); import s4_geometry as G4; from s4_geometry import Geo,SHAPE
P3=np.array([8.,10.5,10.5]); G4.LO=-P3; G4.HI=SHAPE-1+P3; G4.GAP=GAP=1.3
src=open('../cfd_model/scripts/s4_geometry.py').read(); i=src.index('def fair('); j=src.index('def respace('); exec(src[i:j].replace('lam=.3*np.clip','lam=SOFT*np.clip').replace('[1:-1]/2.6,1,6)**4; y=x','[1:-1]/2.6,1,6)**4*SZ(g,ci,c)[1:-1]; y=x; lm=LIM(g)[c]').replace('                ab=np.zeros((3,n)); ab[2]=w;','                if it: w[np.linalg.norm(y-g.X0[c],axis=1)>lm]*=3.\n                ab=np.zeros((3,n)); ab[2]=w;').replace('def fair(g,','def fair2(g,'),G4.__dict__); G4.SOFT=5.
g0=pickle.load(open('../cfd_model/work/geom10.pkl','rb')); net=pickle.load(open('../flow_1d/work/net_lab.pkl','rb')); S=net['S']; at=net['at']; d=pickle.load(open('work/diam.pkl','rb')); D=d['D']
deg=Counter()
for c in g0['C']:
    for a,b in zip(c[:-1],c[1:]): deg[a]+=1; deg[b]+=1
key={i for i in deg if deg[i]!=2}; I=[]
for c in g0['C']:
    cut=[0]+[q for q in range(1,len(c)-1) if c[q] in key]+[len(c)-1]; I+=[np.array(c[a:b+1]) for a,b in zip(cut[:-1],cut[1:])]
assert len(I)==len(S) and all(np.allclose(g0['X'][i[0]][::-1]+10,s['P'][0]) for i,s in zip(I,S))
def crop(X):                                            # the 10 um margins become 8 (depth) and 10.5 (sides)
    X=X.copy(); s=SHAPE-1.
    for k in range(3): f=P3[k]/10; X[:,k]=np.where(X[:,k]<0,X[:,k]*f,np.where(X[:,k]>s[k],s[k]+(X[:,k]-s[k])*f,X[:,k]))
    return X
X,X0=crop(g0['X']),crop(g0['X0'])
def tan(q,v):
    P=X[I[q]] if S[q]['a']==v else X[I[q]][::-1]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(P,axis=0),axis=1))]; r=max(6,1.2*D[q]); t=np.array([np.interp(min(r,s[-1]),s,P[:,k]) for k in range(3)])-P[0]; return t/max(np.linalg.norm(t),1e-9)
nxt={}; kk=[]
for v,E in at.items():
    if len(E)<3: continue
    t=[tan(q,v) for q in E]; best=min((np.degrees(np.arccos(np.clip(-t[i]@t[j],-1,1)))+150*(2-(D[E[i]]+D[E[j]])/max(D[E])),i,j) for i in range(len(E)) for j in range(i) if E[i]!=E[j]); i,j=best[1:]; a,b=E[i],E[j]; nxt[a,v]=b; nxt[b,v]=a; kk.append(np.degrees(np.arccos(np.clip(-t[i]@t[j],-1,1))))
used=set(); CH=[]
other=lambda q,v: S[q]['b'] if S[q]['a']==v else S[q]['a']
for q in np.argsort(-D*np.sqrt(d['L'])):
    if q in used: continue
    used.add(q); ends=[S[q]['a'],S[q]['b']]; ch=[(int(q),0)]; seen=set(ends)
    for side in (1,0):
        v=ends[side]; e=int(q)
        while (e,v) in nxt:
            f=nxt[e,v]; w=other(f,v)
            if f in used or w in seen: break
            used.add(f); seen.add(w); 
            if side: ch.append((f,0 if S[f]['a']==v else 1))
            else: ch.insert(0,(f,0 if S[f]['b']==v else 1))
            e,v=f,w
    CH.append(ch)
print('curves',len(CH),'v1 had',len(g0['C']),'| kink at through-vessels pct 50/90/99',np.percentile(kk,[50,90,99]).round())
g=Geo(); g.X=X.copy(); g.X0=X0.copy(); g.R=np.zeros(len(X)); g.own=np.full(len(X),-1); g.C=[]; g.ename=[]; g.exits=[]
for q,i in enumerate(I): g.R[i[1:-1]]=D[q]/2; g.own[i[1:-1]]=q
for q,i in enumerate(I):
    for e in (i[0],i[-1]): g.R[e]=max(g.R[e],D[q]/2)
g.own[g0['own']==-2]=-2; ex={int(x['idx'][0]):x for x in g0['exits']}; nodes={}
for ci,ch in enumerate(CH):
    idx=[]; sec=[]
    for q,rev in ch:
        i=I[q][::-1] if rev else I[q]; s0=max(len(idx)-1,0); idx+=list(i if not idx else i[1:]); sec.append((q,s0,len(idx)-1)); nodes[int(i[0])]=S[q]['b' if rev else 'a']; nodes[int(i[-1])]=S[q]['a' if rev else 'b']
    g.C.append(np.array(idx)); g.ename.append(sec)
    for end in (0,-1):
        x=ex.get(int(idx[end]))
        if x is not None: ax=x['axis']; g.exits.append(dict(curve=ci,end=end,face=x['face'],axis=ax,sign=x['sign'],plane=float(G4.HI[ax] if x['sign']>0 else G4.LO[ax]),node=nodes[int(idx[end])]))
g.nodeof=nodes; g.R0=g.R.copy(); assert len(g.exits)==242
G4.straight(g); G4.respace(g)
def setR():
    """constant radius per segment; junction points take the wider one"""
    g.R[:]=0
    for c,sec in zip(g.C,g.ename):
        for q,a,b in sec: g.R[c[a+1:b]]=D[q]/2; g.R[c[a]]=max(g.R[c[a]],D[q]/2); g.R[c[b]]=max(g.R[c[b]],D[q]/2)
def stat(t):
    m=np.linalg.norm(g.X-g.X0,axis=1)[g.own!=-2]; I_,J=g.pairs(1.); print(t,'| moved from image axis median %.2f p95 %.2f p99 %.2f max %.2f'%tuple(np.percentile(m,[50,95,99,100])),'| pairs under 1 um',len(I_),flush=True)
def limits():
    """how far each point may sit from the image axis: a few um, more where a vessel is turned square to a face"""
    L=4+.3*g.R
    for x in g.exits: c=g.C[x['curve']]; c=c if x['end']==0 else c[::-1]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(g.X[c],axis=0),axis=1))]; L[c]=np.maximum(L[c],8*np.clip(2-s/(12+4*g.R[c[0]]),0,1))
    return L
def relax(g,n,log=print):
    for k in range(0,n,15):
        G4.relax(g,15,log=lambda *a:None); dv=g.X-g.X0; m=np.linalg.norm(dv,axis=1); L=limits(); f=np.where(g.own==-2,1,np.minimum(1,L/np.maximum(m,1e-9)))
        for c in g.C: f[c]=ndi.gaussian_filter1d(f[c],2.,mode='nearest') if len(c)>6 else f[c]
        g.X=g.X0+dv*f[:,None]; G4.straight(g)
def soft(g,ci,c):
    f=np.ones(len(c))
    for x in g.exits:
        if x['curve']==ci: e=c if x['end']==0 else c[::-1]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(g.X[e],axis=0),axis=1))]; r=g.R[e[0]]; h=.06+.94*np.clip((s-5*r)/(3*r),0,1); f=np.minimum(f,h if x['end']==0 else h[::-1])
    return f
G4.SZ=soft; G4.LIM=lambda g: limits()
for x in g.exits:          # v1 already found good turns at the faces: aim for those there, for the image axis elsewhere
    c=g.C[x['curve']]; c=c if x['end']==0 else c[::-1]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(g.X[c],axis=0),axis=1))]; r=g.R[c[0]]; h=np.clip((9*r-s)/(3*r),0,1)[:,None]; g.X0[c]=h*g.X[c]+(1-h)*g.X0[c]
stat('start'); setR(); print('bend',round(G4.fair2(g,.75),2)); stat('faired'); relax(g,240); G4.respace(g); setR(); print('bend',round(G4.fair2(g,.7),2)); relax(g,150); G4.respace(g); setR(); print('bend',round(G4.fair2(g,.7),2)); G4.SOFT=2.; relax(g,60); G4.respace(g); setR(); print('bend',round(G4.fair2(g,.72,passes=3),2)); stat('end')
fix=np.zeros(len(g.X),bool)
for x in g.exits: fix[x['idx']]=True
def arc(P): return np.r_[0,np.cumsum(np.linalg.norm(np.diff(P,axis=0),axis=1))]
for it in range(80):       # last pairs that are still close: shift both along the line between them, spread smoothly along each vessel
    I_,J=g.pairs(GAP); v=g.X[I_]-g.X[J]; dd=np.linalg.norm(v,axis=1); need=g.R[I_]+g.R[J]+GAP-dd; k=need>.02
    if not k.any(): break
    acc=np.zeros_like(g.X); u=v[k]/dd[k][:,None]; a_=I_[k]; b_=J[k]; sh=np.where(fix[a_],0.,np.where(fix[b_],1.,g.R[b_]/(g.R[a_]+g.R[b_])))
    for q,p,m in zip(range(k.sum()),a_,need[k]):
        for e,w,sg in ((p,sh[q],1),(b_[q],(1-sh[q]) if not fix[b_[q]] else 0.,-1)):
            t=sg*w*m*u[q]; acc[e]=np.where(abs(t)>abs(acc[e]),t,acc[e])
    cnt=np.bincount(np.concatenate(g.C),minlength=len(g.X)); out=np.zeros_like(g.X)
    for c in g.C:
        if not abs(acc[c]).any(): continue
        P=arc(g.X[c]); 
        for e in np.where(abs(acc[c]).any(1))[0]: h=np.exp(-.5*((P-P[e])/max(5.,1.6*g.R[c[e]]))**2)[:,None]; t=.35*h*acc[c[e]]; out[c]=np.where(abs(t)>abs(out[c]),t,out[c])
    out[fix]=0; g.X+=out
print('pairs still closer than %.1f after the last shifts:'%GAP,int(k.sum()),'worst gap %.2f'%(dd-g.R[I_]-g.R[J]).min() if len(I_) else '')
G4.SOFT=.5; print('bend',max(G4.bend(g.X[c],g.R[c]).max() for c in g.C).round(2)); stat('end')
g.S_=S; pickle.dump(g.__dict__,open('work/geom_a.pkl','wb'))
