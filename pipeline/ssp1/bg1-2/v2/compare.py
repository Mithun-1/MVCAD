import numpy as np,matplotlib.pyplot as plt; from surf import load; import look as L
d=np.load('../cfd_model/box580/Hernandez_Fig1_box580_R3.npz'); X1,T1=d['X'],d['T']; X2,T2,*_=load('final/Hernandez_Fig1_v2_coarse.surf')
import sys; M=np.load('work/v2_model.npz'); P,off,runs,D=M['P'],M['off'],M['runs'],M['D']
# the widest vessels, at places spread along them, and busy junctions
C=[]; 
for c,a,b,q in sorted(runs.tolist(),key=lambda r:-D[r[3]]):
    m=P[off[c]+(a+b)//2]
    if b-a>15 and (m>30).all() and (m<np.array([550,347,550])).all() and all(np.linalg.norm(m-z)>120 for z,_ in C): C.append((m,max(70,5*D[q])))
    if len(C)==4: break
f,ax=plt.subplots(2,4,figsize=(18,9.6))
for a,(c,s) in zip(ax.T,C):
    v=[0,1,0.15]
    for q,(X,T),n in zip(a,((X1,T1),(X2,T2)),('v1','v2')): L.look(X,T,c,s,v,q,640,up=np.array([0,0,1.])); q.set_title('%s  (%d µm across)'%(n,s),fontsize=14)
plt.tight_layout(pad=1.2,h_pad=2.5); plt.savefig(sys.argv[1],dpi=110)
