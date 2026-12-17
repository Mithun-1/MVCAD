"""class of every surface vertex: the vessel it lies on. 0 capillary, 1 artery, 2 venule; +10 = not labelled in Fig 1e of the paper, our call"""
import sys,glob,numpy as np; sys.path.insert(0,'..'); from surf import load; import build as bb
X,T=load(sys.argv[1])[:2]; X=np.array(X); T=np.array(T); print(len(X),len(T)); B=bb.B; raw=[bb.S[b['i']]['lab'] for b in B]; cl=np.array([{'A':1,'V':2,'C':0}[bb.lab[b['i']][0]]+(10 if bb.lab[b['i']][0]!='C' and not raw[k] else 0) for k,b in enumerate(B)]); L=np.array([b['L'] for b in B]); print({int(c):(int((cl==c).sum()),round(L[cl==c].sum())) for c in np.unique(cl)})
o=np.zeros(len(X),int)
for a in range(0,len(X),200000):
    P=X[a:a+200000]; k=bb.KD.query(P,k=60,workers=-1)[1]; d=P[:,None]-bb.C[k]; s=(d*bb.T[k]).sum(2); q=np.sqrt(np.maximum((d**2).sum(2)-s*s,0))/bb.R[k]+10*(abs(s)>.8); o[a:a+200000]=bb.own[k[np.arange(len(P)),q.argmin(1)]]
bad=[b for b in B if bb.lab[b['i']][0]!='C' and not bb.S[b['i']]['lab']]; print('our call: ',[(bb.B.index(b)+1,bb.lab[b['i']],round(b['L']),round(b['D'],1),bb.op.get(b['u'],''),bb.op.get(b['v'],'')) for b in bad])
np.savez('av.npz',X=X,T=T,own=o,cl=cl)
