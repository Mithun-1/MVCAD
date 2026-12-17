"""direction-constrained fit: arterioles carry blood away from their feeding openings, venules towards their outlets,
capillary branches leave arterioles and enter venules. v2 of the labels fills gaps between marked pieces."""
import time,heapq; import solve as s0; from solve import *
from scipy.optimize import minimize
IN={**IN,6:'A',115:'A',117:'A'}; OUT={k:c for k,c in OUT.items() if k not in (6,115,117)}; marked=cls.copy()
def nodes(c): m=cls==c; N=np.zeros(nN,bool); N[np.r_[a[m],b[m]]]=1; return N
def label_comp(c):
    m=cls==c; lab_=-np.ones(nN,int); k=0
    for n in np.where(nodes(c))[0]:
        if lab_[n]>=0: continue
        st=[n]; lab_[n]=k
        while st:
            u=st.pop()
            for q in at[u]:
                if m[q]:
                    w_=b[q] if a[q]==u else a[q]
                    if lab_[w_]<0: lab_[w_]=k; st.append(w_)
        k+=1
    return lab_,k
grown=[]; NA_,NV_=nodes('A'),nodes('V')
vt[:]=s0.target(D,cls)*1e-3; fixed={**{inv[k]:-1. for k in IN},**{inv[k]:1. for k in OUT}}
ob=np.array([at[n][0] for n in B]); fx=np.array([fixed.get(n,0.) for n in B]); isC=cls=='-'
# desired direction in each tree from a potential problem on the tree alone
want=np.zeros(nS); Qt_=vt*A
for c in 'AV':
    lb,k=label_comp(c); m=cls==c
    for j in range(k):
        N=np.where(lb==j)[0]; ix={n:i for i,n in enumerate(N)}; E=[q for q in np.where(m)[0] if lb[a[q]]==j]; src=np.zeros(len(N)); cap=np.zeros(len(N))
        for n in N:
            cap[ix[n]]=sum(Qt_[q] for q in at[n] if isC[q])
            if n in op and cls[at[n][0]]==c: src[ix[n]]-=fixed.get(n,0)*Qt_[at[n][0]]
        pos_,neg=src.clip(0).sum(),-src.clip(None,0).sum(); opn=sorted(op[n]+1 for n in N if n in op)
        if c=='A':
            if pos_==0: print('  no feeder: arteriole piece',opn,L[E].sum().round(),D[E].max().round(1)); continue
            src[src<0]*=min(1,.8*pos_/max(neg,1e-30)); src-=cap/cap.sum()*src.sum()
        else:
            if neg==0: print('  no outlet: venule piece',opn,L[E].sum().round(),D[E].max().round(1)); continue
            src[src>0]*=min(1,.7*neg/max(pos_,1e-30)); src-=cap/max(cap.sum(),1e-30)*src.sum()
        g=np.zeros((len(N),)*2)
        for q in E: i,j_=ix[a[q]],ix[b[q]]; g[i,i]+=G[q]; g[j_,j_]+=G[q]; g[i,j_]-=G[q]; g[j_,i]-=G[q]
        ph=np.linalg.lstsq(g/G.max(),src/G.max(),rcond=1e-13)[0]
        for q in E: want[q]=np.sign(ph[ix[a[q]]]-ph[ix[b[q]]])
        print(' ',c,'piece',opn,'length %.0f'%L[E].sum())
for q in np.where(isC)[0]:
    u,w_=a[q],b[q]
    if NA_[u] and not NA_[w_]: want[q]=1
    elif NA_[w_] and not NA_[u]: want[q]=-1
    elif NV_[u] and not NV_[w_]: want[q]=-1
    elif NV_[w_] and not NV_[u]: want[q]=1
    if (NA_[u]&NV_[w_]): want[q]=1
    if (NV_[u]&NA_[w_]): want[q]=-1
DG=pickle.load(open('../work/diam.pkl','rb')); up_=np.array(DG['up'])[net['old']]; dsg=np.where(up_==a,1.,-1.); t_=(cls!='-')&(want!=0); print('tree directions taken over from v1 where the new guess differs:',int((want[t_]!=dsg[t_]).sum())); want[t_]=dsg[t_]
Vs=VM/vt[:,None]*MMHG; w=np.minimum(L,150.)/60.; w[cls!='-']*=2; kw=want!=0; Wd=Vs[kw]*want[kw,None]; NAi,NVi=np.where(NA_)[0],np.where(NV_)[0]; TA,TV=T[NAi],T[NVi]; tree=cls[kw]!='-'
# the diameters were chosen for these flow directions (v2/diam.py): keep them
DG=pickle.load(open('../work/diam.pkl','rb')); up_=np.array(DG['up'])[net['old']]; dsg=np.where(up_==a,1.,-1.); assert ((up_==a)|(up_==b)).all(); Vd=Vs*dsg[:,None]; WD=12.*np.minimum(L,60)/30.
p1=np.full(len(B),25.)
for k,c in {**IN,**OUT}.items(): p1[pos[inv[k]]]=34. if c=='A' else 17.
def obj4(p,eps,PA,PV,wdir,lam=.005,wo=20.,wsep=40.,wf=15.,rmax=3.,rmin=.3):
    r=Vs@p; m=r*r+eps*eps; l=.5*np.log(m); f=(w*l*l).sum(); dl=2*w*l; x=np.maximum(l-np.log(rmax),0); f+=wf*(w*x*x).sum(); dl=dl+2*wf*w*x; g=Vs.T@(dl*r/m); d=p-25.; f+=lam*(d*d).sum(); g+=2*lam*d
    k=np.where(fx!=0)[0]; e=r[ob[k]]*sgn_out[k]*fx[k]-1; f+=wo*(e*e).sum(); g+=2*wo*Vs[ob[k]].T@(e*sgn_out[k]*fx[k])
    e=np.maximum(PA-TA@p,0); f+=wsep*(e*e).mean(); g-=2*wsep/len(e)*(TA.T@e); e=np.maximum(TV@p-PV,0); f+=wsep*(e*e).mean(); g+=2*wsep/len(e)*(TV.T@e)
    e=np.maximum(rmin-Wd@p,0); ww=wdir*np.where(tree,2.,1.); f+=(ww*(e*e+e)).sum(); g-=Wd.T@(ww*(2*e+(e>0)))
    e=np.maximum(.05-Vd@p,0); f+=(WD*(e*e*4+e)).sum(); g-=Vd.T@(WD*(8*e+(e>0))); return f,g
def fit4(seed,PA=30,PV=20,wdir=20.,lo=10.,hi=45.):
    R=np.random.default_rng(seed); p=np.clip(p1+np.where(fx==0,R.normal(0,6,len(B)),R.normal(0,2,len(B))),lo,hi)
    for eps in (1.,.5,.25,.1,.05): q=minimize(obj4,p,args=(eps,PA,PV,wdir),jac=True,method='L-BFGS-B',bounds=[(lo,hi)]*len(B),options=dict(maxiter=2000,maxcor=40)); p=q.x
    return p*MMHG,q.fun
def check(p,tag):
    v=VM@p; Q=QM@p; out=sgn_out*Q[ob]; P=T@p/MMHG; r=abs(v)/vt; bad=kw&(np.sign(v)!=want); tr=cls!='-'
    print(tag,'| r 5/50/95',np.percentile(r,[5,50,95]).round(2),'slow <.1: %.1f%%'%(100*L[abs(v)<1e-4].sum()/L.sum()),'max cap %.1f'%(abs(v[isC]).max()*1e3),'| wrong way: tree %d of %d (%.0f um), branches %d of %d (flow %.1f%%)'%((bad&tr).sum(),(kw&tr).sum(),L[bad&tr].sum(),(bad&~tr).sum(),(kw&~tr).sum(),100*abs(Q[bad&~tr]).sum()/abs(Q[kw&~tr]).sum()),'openings',[k for k in {**IN,**OUT} if np.sign(out[pos[inv[k]]])!=fixed[inv[k]]],'| P A %.1f (%.1f-%.1f) V %.1f (%.1f-%.1f) all %.1f-%.1f'%(P[NAi].mean(),P[NAi].min(),P[NAi].max(),P[NVi].mean(),P[NVi].min(),P[NVi].max(),P.min(),P.max()),'| caps in/out',((out<0)&(fx==0)).sum(),((out>0)&(fx==0)).sum(),flush=True); return v,Q,out,P,r,bad
if __name__=='__main__':
    old=pickle.load(open('../../flow_1d/work/new.pkl','rb'))['p']; check(old,'v1 pressures on v2'); R=[]; t=time.time()
    for s in range(-1,8):
        if s<0:
            p=old/MMHG
            for eps in (.5,.25,.1,.05): q=minimize(obj4,p,args=(eps,30,20,20.),jac=True,method='L-BFGS-B',bounds=[(10.,45.)]*len(B),options=dict(maxiter=2000,maxcor=40)); p=q.x
            R.append((q.fun,s,p*MMHG))
        else: p,f=fit4(s); R.append((f,s,p))
        check(R[-1][2],'seed %d objective %.0f %.0fs'%(s,R[-1][0],time.time()-t))
    R.sort(key=lambda x:x[0]); p=R[0][2]; v,Q,out,P,r,bad=check(p,'BEST %d'%R[0][1]); pickle.dump(dict(p=p,v=v,Q=Q,out=out,P=P,r=r,cls=cls,want=want,bad=bad),open('work/new.pkl','wb'))
    u=np.where(Q>=0,a,b); w_=np.where(Q>=0,b,a); oldQ=pickle.load(open('../../flow_1d/work/new.pkl','rb'))['Q'][net['old']]; f=np.sign(oldQ)!=np.sign(Q*0+Q); print('opening flow direction changed against v1:',int((np.sign(out)!=np.sign(pickle.load(open('../../flow_1d/work/new.pkl','rb'))['out'])).sum()))
    nI=np.bincount(w_,minlength=nN); nO=np.bincount(u,minlength=nN); wide=[0,0]
    for n in range(nN):
        i=[q for q in at[n] if w_[q]==n]; o_=[q for q in at[n] if u[q]==n]
        if len(i)==1 and len(o_)>1: wide[0]+=sum(D[c]>D[i[0]]*1.05 for c in o_)
        if len(o_)==1 and len(i)>1: wide[1]+=sum(D[c]>D[o_[0]]*1.05 for c in i)
    print('segments flowing against the direction their diameter was chosen for:',int((np.sign(Q)!=dsg).sum()),'%.2f%% of length'%(100*L[np.sign(Q)!=dsg].sum()/L.sum()),[(int(net['old'][q]),cls[q],round(D[q],1),round(v[q]*1e3,3)) for q in np.where(np.sign(Q)!=dsg)[0]][:30]); print('diameter rule with the new flow: child wider than parent at',wide[0],'splits, inflow wider than outflow at',wide[1],'merges')
