"""v2 segments in the format of flow_1d/solve.py (net_lab.pkl), in the order of the v1 segments without the dropped links"""
import pickle,numpy as np
N=pickle.load(open('../../flow_1d/work/net_lab.pkl','rb')); M=np.load('../work/v2_model.npz'); P,off,D=M['P'],M['off'],M['D']; old=N['S']; S=[]; X=np.array(N['X'],float); sid=[]
for c,a,b,q in sorted(M['runs'].tolist(),key=lambda r:r[3]):
    p=P[off[c]+a:off[c]+b+1]; o=old[q]; G=None; S.append([q,p])
import pickle as pk; G=pk.load(open('../work/geom_a.pkl','rb')); nodeof=G['nodeof']; GS=G['S_']; out=[]; box=lambda g: np.array([g[2]+10.5,g[0]+8,569.5-g[1]])
pos={}
for q,p in S:
    u,v=GS[q]['a'],GS[q]['b']; pos.setdefault(u,[]).append((q,p)); pos.setdefault(v,[]).append((q,p))
def ends(n,l): # the end shared by all segments of a node
    E=[(p[0],p[-1]) for _,p in l]
    if len(E)==1: return None
    return min((e for e in E[0]),key=lambda e: sum(min(np.linalg.norm(e-f[0]),np.linalg.norm(e-f[1])) for f in E[1:]))
xy={n:ends(n,l) for n,l in pos.items()}
for q,p in S:
    u,v=GS[q]['a'],GS[q]['b']; r=lambda n,e: 0 if xy[n] is None else np.linalg.norm(p[e]-xy[n])
    if r(u,0)+r(v,-1)>r(u,-1)+r(v,0): p=p[::-1]
    assert r(u,0)+r(v,-1)<1e-6,(q,r(u,0),r(v,-1)); X[u]=p[0]; X[v]=p[-1]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]; o=old[q]; assert {o['a'],o['b']}=={u,v}
    out.append(dict(a=u,b=v,P=p,s=s,r=np.full(len(p),D[q]/2),L=s[-1],Dh=D[q],D=D[q],lab=o['lab'],old=q)); sid.append(q)
at=[[] for _ in X]
for i,s in enumerate(out): at[s['a']].append(i); at[s['b']].append(i)
at=dict(enumerate(at)) if isinstance(N['at'],dict) else at
O=np.array([X[n] for n,_ in sorted(N['open'].items(),key=lambda z:z[1])]); print('openings match the model',np.abs(O-M['open_xyz']).max()); assert np.abs(O-M['open_xyz']).max()<1e-6
pickle.dump(dict(S=out,X=X,at=at,open=N['open'],old=np.array(sid),cls=M['cls'][sid]),open('work/net_lab.pkl','wb')); print(len(out),'segments')
