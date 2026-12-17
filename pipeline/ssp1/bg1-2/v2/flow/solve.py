"""1D Poiseuille network. Opening pressures are estimated so that segment velocities approach diameter-based targets
(least squares with flow directions updated each pass, after Fry et al. 2012), mass conserved exactly at every junction."""
import pickle,sys,numpy as np,scipy.sparse as sp,scipy.sparse.linalg as sl; from collections import Counter
net=pickle.load(open('work/net_lab.pkl','rb')); S=net['S']; X=net['X']; at=net['at']; op=net['open']; inv={k+1:n for n,k in op.items()}; nN=len(X); nS=len(S)
MU=1e-3; HD=.35; MMHG=133.322; a=np.array([s['a'] for s in S]); b=np.array([s['b'] for s in S]); L=np.array([s['L'] for s in S]); D=np.array([s['Dh'] for s in S]); lab=np.array([s['lab'] or '-' for s in S])
def murel(d,hd=HD):   # Pries et al. 1992, blood in glass tubes
    m45=220*np.exp(-1.3*d)+3.2-2.44*np.exp(-.06*d**.645); C=(.8+np.exp(-.075*d))*(-1+1/(1+1e-11*d**12))+1/(1+1e-11*d**12); return 1+(m45-1)*((1-hd)**C-1)/((1-.45)**C-1)
G=np.zeros(nS)
for q,s in enumerate(S):
    m=np.diff(s['s']); w=s['r'][1:]+s['r'][:-1]; G[q]=1/((128*MU*murel(w)/np.pi/(w*1e-6)**4*m*1e-6).sum())          # m3/s/Pa
A=np.pi/4*(D*1e-6)**2
# class of every opening: marked in Fig 1e, or continued from a marked vessel without narrowing, or judged from vessel size
IN={91:'A',92:'A',2:'A',5:'A',4:'V',94:'V',183:'V',184:'V',28:'V',30:'V',96:'V',186:'V',190:'V',200:'V',236:'V'}; OUT={1:'A',3:'A',182:'A',185:'A',6:'A',7:'A',115:'A',117:'A',23:'V',24:'V',34:'V',95:'V',93:'V',113:'V',240:'V'}
cls=net['cls'].copy().astype('<U1')   # arteriole, venule or capillary: as in v1
def target(D,c):
    """mean blood velocity (mm/s): centreline RBC speeds of Santisakultarm et al. 2012, times 0.63 for the blunted profile (arterioles, venules) or times tube/discharge hematocrit in capillaries"""
    v=np.full(len(D),1.5*.22/HD); A_=c=='A'; V_=c=='V'; v[A_]=.63*np.where(D[A_]>10,3+.2*(D[A_]-10),1.5+1.5*np.clip((D[A_]-5)/5,0,1)); v[V_]=.63*np.where(D[V_]>10,1+.06*(D[V_]-10),1.25); return v
vt=target(D,cls)*1e-3
B=np.array(sorted(op)); I=np.setdiff1d(np.arange(nN),B); inc=sp.csr_matrix((np.r_[np.ones(nS),-np.ones(nS)],(np.r_[np.arange(nS),np.arange(nS)],np.r_[a,b])),shape=(nS,nN)); Gd=sp.diags(G*1e15); K=(inc.T@Gd@inc).tocsr(); K_=sl.splu(K[I][:,I].tocsc()); T=np.zeros((nN,len(B))); T[B,np.arange(len(B))]=1; T[I]=-K_.solve(K[I][:,B].toarray())   # node pressure = T @ opening pressure
VM=(inc@T)*(G/A)[:,None]          # velocity a->b per Pa at the openings
QM=VM*A[:,None]; pos={n:i for i,n in enumerate(B)}; sgn_out=np.array([1. if S[at[n][0]]['b']==n else -1. for n in B])   # + = leaves the block
fixed={}; 
for k in IN: fixed[inv[k]]=-1.
for k in OUT: fixed[inv[k]]=1.
p0=np.full(len(B),22.); 
for k,c in {**IN,**OUT}.items(): p0[pos[inv[k]]]=40. if c=='A' else 12.
p0*=MMHG
def run(lamP=.02,wfix=6.,it=80,verbose=True,seed=None,smin=0.):
    p=p0.copy(); w=np.sqrt(np.minimum(L,200.)/60.); W=w.copy(); sg=None; ob=np.array([at[n][0] for n in B]); fx=np.array([n in fixed for n in B]); H=[]
    for t in range(it):
        v=VM@p; s=np.sign(v); s[s==0]=1
        if seed is not None and t<3: s=np.where(np.random.default_rng(seed+t).random(nS)<.15,-s,s)
        goal=vt*s
        for i,n in enumerate(B):
            if n in fixed: goal[ob[i]]=fixed[n]*sgn_out[i]*vt[ob[i]]; W[ob[i]]=wfix*max(1,w[ob[i]])
        u=1/vt; M=np.vstack([VM*(W*u)[:,None],np.eye(len(B))*lamP/MMHG*5]); y=np.r_[goal*u*W,p0*lamP/MMHG*5]; pn=np.linalg.lstsq(M,y,rcond=None)[0]; ch=abs(pn-p).max()/MMHG; p=.5*p+.5*pn if t<it//2 else pn; H.append(ch)
        if ch<1e-3 and t>it//2: break
    return p,H
def report(p,tag=''):
    v=VM@p*1e3; Q=QM@p; out=sgn_out*Q[[at[n][0] for n in B]]; r=abs(v)/(vt*1e3); P=T@p/MMHG; print(tag,'| speed/target pct 5/25/50/75/95',np.percentile(r,[5,25,50,75,95]).round(2),'| segments slower than .1 mm/s: %d (%.1f%% of length), faster than 5x target: %d'%((abs(v)<.1).sum(),100*L[abs(v)<.1].sum()/L.sum(),(r>5).sum()),'| P range mmHg',P.min().round(1),P.max().round(1),'| in/out nL/s',(-out[out<0].sum()*1e12).round(2),(out[out>0].sum()*1e12).round(2)); return v,Q,out,P,r
if __name__=='__main__':
    d=np.array([3.2,4,5,6,8,10.5,14,16,30]); print('viscosity check D',d,'mu_rel',murel(d).round(2)); print('class counts',Counter(cls)); 
    for lp in (.003,.01,.03,.1):
        p,H=run(lp); v,Q,out,P,r=report(p,'lamP %.3f its %d'%(lp,len(H)))
        for c in 'AV-': print('   ',c,'median speed',np.median(abs(v[cls==c])).round(2),'pressure',P[a[cls==c]].mean().round(1),end='')
        print(); print('    fixed openings wrong way:',[k for k in {**IN,**OUT} if np.sign(out[pos[inv[k]]])!=fixed[inv[k]]])
