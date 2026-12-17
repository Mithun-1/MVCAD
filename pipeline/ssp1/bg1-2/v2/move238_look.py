import numpy as np
from scipy.spatial import cKDTree
M=np.load('work/v2_model.npz'); P,off,runs,D=M['P'],M['off'],M['runs'],M['D']; pr=np.zeros(len(P)); cu=np.repeat(np.arange(len(off)-1),np.diff(off)); sg=np.zeros(len(P),int)
for c,a,b,q in runs: pr[off[c]+a:off[c]+b+1]=np.maximum(pr[off[c]+a:off[c]+b+1],D[q]/2); sg[off[c]+a:off[c]+b+1]=q
for k in (238,23):
    c,e=M['open'][k-1]; p=P[off[c]:off[c+1]]; print('opening',k,'curve',c+1,'end',e,'points',len(p),'runs',[(int(a),int(b),int(q),round(D[q],1),str(M['cls'][q])) for cc,a,b,q in runs if cc==c],'joints',[(int(j),int(s)) for j,cc,s,_ in M['J'] if cc==c])
c,e=M['open'][237]; i=np.arange(off[c],off[c+1]); i=i if e==0 else i[::-1]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(P[i],axis=0),axis=1))]; t=cKDTree(P)
for a,j in list(enumerate(i))[::4][:40]:
    n=[q for q in t.query_ball_point(P[j],60) if cu[q]!=c]; g=np.linalg.norm(P[n]-P[j],axis=1)-pr[n]-pr[j]; o=np.argsort(g); near=[]; 
    for q in o:
        if cu[n[q]] not in [z[0] for z in near]: near.append((cu[n[q]],round(g[q],1),P[n[q]].round().astype(int).tolist()))
        if len(near)==3: break
    print('%.0f'%s[a],P[j].round(1),'d%.1f'%(2*pr[j]),[(int(z[0])+1,float(z[1]),z[2]) for z in near])
O=M['open_xyz']; print([(k+1,O[k].round(1).tolist()) for k in range(242) if abs(O[k,0]-580)<.1 and O[k,1]<60 and 370<O[k,2]<480])
