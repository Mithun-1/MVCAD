"""1D flow for a small geometry change: opening pressures stay those of the delivered pressure deck, flows are recomputed"""
import sys,csv,pickle,numpy as np; from opt4 import *
PS=MU*5e-3/5.2e-6; R=list(csv.DictReader(open(sys.argv[1]))); fit=pickle.load(open('work/new.pkl','rb')); p=np.zeros(len(B))
for r in R: p[pos[inv[int(r['ID'])]]]=float(r['Pr'])*PS
print('refit would have moved the opening pressures by up to %.2f mmHg'%(abs(fit['p']-p).max()/MMHG)); v,Q,out,P,r,bad=check(p,'kept pressures'); pickle.dump(dict(p=p,v=v,Q=Q,out=out,P=P,r=r,cls=cls,want=want,bad=bad),open('work/new.pkl','wb'))
M={int(m['segment'])-1:m for m in csv.DictReader(open('../../v2_geometry/Branch_Map.csv'))}; q0=np.array([float(M[s['old']]['flow_1d_um3_per_s']) for s in S]); q1=abs(Q)*1e18; d=abs(q1-q0); i=np.argsort(-d)[:6]; print('flow change over 1%%: %d segments, over 5%%: %d'%((d>.01*q0).sum(),(d>.05*q0).sum()),[(int(S[k]['old'])+1,round(q0[k]),round(q1[k])) for k in i]); O=list(csv.DictReader(open('../../v2_geometry/openings_1d_flow.csv'))); print('opening directions changed',sum((o['direction']=='out')!=(out[pos[inv[int(o['opening'])]]]>0) for o in O))
