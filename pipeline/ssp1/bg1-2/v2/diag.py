import sys,pickle,numpy as np; sys.path.insert(0,'../cfd_model/scripts'); import s4_geometry as G4; from s4_geometry import Geo,SHAPE; from scipy.spatial import cKDTree
P3=np.array([8.,10.5,10.5]); G4.LO=-P3; G4.HI=SHAPE-1+P3; G4.GEO=3.
g=Geo(); g.__dict__.update(pickle.load(open(sys.argv[1] if len(sys.argv)>1 else 'work/geom_a.pkl','rb'))); D=pickle.load(open('work/diam.pkl','rb'))['D']
seg=np.full(len(g.X),-1); cv=np.full(len(g.X),-1)
for ci,(c,sec) in enumerate(zip(g.C,g.ename)):
    for q,a,b in sec: seg[c[a:b+1]]=q; cv[c[a:b+1]]=ci
m=np.linalg.norm(g.X-g.X0,axis=1)*(g.own!=-2); done=set()
for i in np.argsort(-m):
    if seg[i] in done: continue
    done.add(seg[i]); print('moved %.1f'%m[i],'seg',seg[i],'curve',cv[i],g.X[i].round(),'r %.1f'%g.R[i],'exit curve',any(x['curve']==cv[i] for x in g.exits))
    if len(done)>14: break
for ci,c in enumerate(g.C):
    k=G4.bend(g.X[c],g.R[c]); j=k.argmax()
    if k[j]>.8: print('bend %.2f'%k[j],'curve',ci,'seg',seg[c[j]],'at',g.X[c[j]].round(),'r %.1f'%g.R[c[j]])
I,J=g.pairs(1.); w=np.linalg.norm(g.X[I]-g.X[J],axis=1)-g.R[I]-g.R[J]; T={}
for i,j,v in zip(I,J,w): k=tuple(sorted((int(seg[i]),int(seg[j])))); T[k]=min(T.get(k,(9,))+(v,)),i,j
for k,(v,i,j) in sorted(T.items(),key=lambda z:z[1][0])[:40]: print('gap %.2f'%v,k,'same curve' if cv[i]==cv[j] else '','share node' if {g.S_[k[0]]['a'],g.S_[k[0]]['b']}&{g.S_[k[1]]['a'],g.S_[k[1]]['b']} else '',g.X[i].round(),'D',D[list(k)].round(1))
print(len(T))
if len(sys.argv)>2:
    for q in map(int,sys.argv[2:]):
        s=g.S_[q]; p=s['P'][:,::-1]-10; print('seg',q,'nodes',s['a'],s['b'],'L %.0f'%s['L'],'D',D[q].round(1),'v1',p[::max(1,len(p)//6)].round().astype(int).tolist()); i=np.where(seg==q)[0]; print('    now',g.X[i][::max(1,len(i)//6)].round().astype(int).tolist(),'curve',set(cv[i]))
