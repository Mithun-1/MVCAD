"""v2 centrelines and diameters in the model frame (box 580 x 377 x 580, y shortest) -> v2_model.npz"""
import pickle,csv,sys,numpy as np
H='D:/Mithun_Files/Hernandez_Fig1_network/'; G=pickle.load(open(H+'v2/work/geom_a.pkl','rb')); DM=pickle.load(open(H+'v2/work/diam.pkl','rb')); D=DM['D']; BOX=np.array([580.,377.,580.]); RHO=3.
X=np.c_[G['X'][:,2]+10.5,G['X'][:,0]+8,569.5-G['X'][:,1]]; nodeof=G['nodeof']
X0=np.c_[G['X0'][:,2]+10.5,G['X0'][:,0]+8,569.5-G['X0'][:,1]]; P0=[]   # the axis seen in the image
off=[0]; P=[]; runs=[]; J=[]; vn=[]
# links that only close a loop too small for the image (hole under 3.5 um, see loops2.py): walls that touched in the threshold
DROP={2000,1934,1998,1929,1932,1962,1995}; D=D.copy(); S=G['S_']; keep=[k for k,sec in enumerate(G['ename']) if not(len(sec)==1 and sec[0][0] in DROP)]; assert len(keep)==len(G['C'])-len(DROP); ren={k:i for i,k in enumerate(keep)}
deg=np.bincount([S[q][e] for q in range(len(S)) if q not in DROP for e in 'ab'],minlength=1+max(max(s['a'],s['b']) for s in S)); touched={S[q][e] for q in DROP for e in 'ab'}
for x in G['exits']: x['curve']=ren[x['curve']]
G['C']=[G['C'][k] for k in keep]; G['ename']=[G['ename'][k] for k in keep]; L=lambda c,a,b: np.linalg.norm(np.diff(X[c[a:b+1]],axis=0),axis=1).sum(); nm=0
for c,sec in zip(G['C'],G['ename']):   # where a dropped link leaves a plain vessel, both sides get one diameter
  for _ in range(40):
    i=0
    while i+1<len(sec):
        n=int(nodeof[int(c[sec[i][2]])])
        if n in touched and deg[n]==2:
            (p,a,b),(q,_,e)=sec[i],sec[i+1]; l1,l2=L(c,a,b),L(c,b,e); d=(D[p]*l1+D[q]*l2)/(l1+l2); nm+=_==0; D[p]=D[q]=d
        i+=1
print('links dropped',len(DROP),'vessels joined',nm,'of',sum(deg[n]==2 for n in touched))
for ci,(c,sec) in enumerate(zip(G['C'],G['ename'])):
    P.append(X[c]); P0.append(X0[c]); off.append(off[-1]+len(c)); ends=sorted({a for _,a,_ in sec}|{b for _,_,b in sec}); assert sec[0][1]==0 and sec[-1][2]==len(c)-1
    for q,a,b in sec: runs.append((ci,a,b,q))
    vn.append([(int(nodeof[int(c[e])]),e) for e in ends])
count={}
for v in vn:
    for n,_ in v: count[n]=count.get(n,0)+1
jid={n:k for k,n in enumerate(sorted(n for n,k in count.items() if k>1))}
for ci,v in enumerate(vn):
    L=off[ci+1]-off[ci]-1
    for n,e in v:
        if n in jid: J.append((jid[n],ci,e,0 if 0<e<L else 1 if e==0 else 2))
P=np.concatenate(P); ex=G['exits']; at=np.array([P[off[x['curve']]+(0 if x['end']==0 else off[x['curve']+1]-off[x['curve']]-1)] for x in ex])
F=[min(((abs(p[k]-w),'XYZ'[k]+('max' if w else 'min'),k,w) for k in range(3) for w in (0,BOX[k]))) for p in at]; print('end point off its face, max',max(f[0] for f in F))
# number the openings as in v1: same face, nearest centre
R=list(csv.DictReader(open(H+'cfd_model/box580/Hernandez_Fig1_box580_R3_openings.csv'))); from scipy.optimize import linear_sum_assignment
Q=np.array([[float(r[z]) for z in ('x_um','y_um','z_um')] for r in R]); M=np.linalg.norm(Q[:,None]-at[None],axis=2)+1e4*np.array([[r['face']!=f[1] for f in F] for r in R]); a,b=linear_sum_assignment(M); sh=M[a,b]; print('openings',len(R),'shift against v1: median %.2f p95 %.2f max %.2f um'%tuple(np.percentile(sh,[50,95,100])))
order=b; s2=np.sort(M,1); print('second nearest opening on the same face at least',round((s2[:,1]/np.maximum(s2[:,0],.5)).min(),2),'times further')
oe=np.array([(ex[k]['curve'],0 if ex[k]['end']==0 else 1) for k in order],np.int32)
for k in range(len(at)):   # exactly on the face
    i=off[ex[k]['curve']]+(0 if ex[k]['end']==0 else off[ex[k]['curve']+1]-off[ex[k]['curve']]-1); P[i,F[k][2]]=F[k][3]
d=np.linalg.norm(np.diff(P,axis=0),axis=1); d=np.delete(d,np.array(off[1:-1])-1); print('sample spacing min/median/max',d.min().round(3),np.median(d).round(3),d.max().round(3))
off=np.array(off,np.int32); rr=np.array([D[q]/2 for *_,q in runs]); J=np.array(J,np.int32); n=[len(off)-1,len(P),len(runs),len(J),len(jid),len(oe)]; print('strands, points, runs, joint rows, joints, openings',n,'joint kinds',np.bincount(J[:,3]))
np.savez(H+'v2/work/v2_model_a.npz',P0=np.concatenate(P0),drop=np.array(sorted(DROP)),P=P,off=off,runs=np.array(runs),D=D,J=J,jnode=np.array(sorted(jid)),open=oe,open_node=np.array([ex[k]['node'] for k in order]),box=BOX,cls=np.array(DM['cls']),Dm=DM['Dm'],D1=DM['D1'],open_xyz=at[order],v1_shift=sh)
