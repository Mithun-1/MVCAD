import pickle,numpy as np
d=pickle.load(open('work/diam.pkl','rb')); F=pickle.load(open('../flow_1d/work/new.pkl','rb')); net=pickle.load(open('../flow_1d/work/net_lab.pkl','rb')); S=net['S']; a,b,L,D=d['a'],d['b'],d['L'],d['D']; n=len(D); nN=len(F['P']); P0=F['P']; op=sorted(net['open'])
import scipy.sparse as sp; from scipy.sparse.linalg import spsolve
def solve(G):
    K=sp.coo_matrix((np.r_[G,G,-G,-G],(np.r_[a,b,a,b],np.r_[a,b,b,a])),shape=(nN,nN)).tocsr(); f=np.ones(nN,bool); f[op]=0; p=P0.copy(); p[f]=spsolve(K[f][:,f].tocsc(),-K[f][:,~f]@P0[~f]); return p
p=solve(D**4/L); q0=np.where(d['up']==a,1,-1); q=np.sign(p[a]-p[b]); fl=q!=q0; Q=abs(p[a]-p[b])*D**4/L; print('segments whose flow reverses with the v2 diameters (same opening pressures):',fl.sum(),'length share %.3f'%(L[fl].sum()/L.sum()),'in trees',(fl&(d['cls']!='-')).sum(),'flow of reversed, pct of median',np.percentile(Q[fl]/np.median(Q),[50,95]).round(2))
