import numpy as np,matplotlib.pyplot as plt; from surf import load; import look as L
from scipy.spatial import cKDTree
d=np.load('../cfd_model/box580/Hernandez_Fig1_box580_R3.npz'); X1,T1=d['X'],d['T']; X2,T2,*_=load('final/Hernandez_Fig1_v2_fine.surf')
q=np.array([20.2216,159.598,444.467]); M=np.load('work/v2_model.npz'); P,off,runs,D,D1,Dm,cls=(M[k] for k in('P','off','runs','D','D1','Dm','cls'))
r=runs.tolist(); f=lambda z:((P[off[z[0]]+z[1]:off[z[0]]+z[2]+1]-q)**2).sum(1).min()**.5
for z in sorted(r,key=f)[:3]: print('near',round(f(z),1),'vessel',z[0]+1,'segment',z[3]+1)
c=min(r,key=f)[0]
for z in [z for z in r if z[0]==c]:
    p=P[off[c]+z[1]:off[c]+z[2]+1]; print('segment',z[3]+1,cls[z[3]],'y %.0f..%.0f'%(p[0,1],p[-1,1]),'length %.0f'%np.linalg.norm(np.diff(p,axis=0),axis=1).sum(),'v1 %.1f image %.1f v2 %.1f'%(D1[z[3]],Dm[z[3]],D[z[3]]))
C=P[off[c]:off[c+1]]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(C,axis=0),axis=1))]; res={}
for n,X in (('v1',X1),('v2',X2)):
    t=cKDTree(X); out=[]
    for i in range(3,len(C)-3,max(1,len(C)//40)):
        tg=C[i+2]-C[i-2]; tg/=np.linalg.norm(tg); v=X[t.query_ball_point(C[i],26)]-C[i]; h=v@tg; v=v[abs(h)<.8]; v=v-np.outer(v@tg,tg); e=np.cross(tg,[0,0,1.]); e/=np.linalg.norm(e); g=np.cross(tg,e); b=((np.arctan2(v@e,v@g)+np.pi)/(2*np.pi)*16).astype(int)%16; rr=np.linalg.norm(v,axis=1); m=[rr[b==j].min() for j in range(16) if (b==j).any()]
        out.append((int(C[i,1]),round(float(2*np.median(m)),1)))
    print(n,'(y,diameter)',out)
fig,a=plt.subplots(1,2,figsize=(15,10.6))
for ax,(X,T),n in zip(a,((X1,T1),(X2,T2)),('v1 (the mesh in your picture)','v2')):
    L.look(X,T,np.array([60.,163.,444.]),150,[0,0,1],ax,1100,up=np.array([0,-1.,0])); ax.plot(550+(60-q[0])*1100/150,550+(q[1]-163)*1100/150,'k+',ms=14,mew=2); ax.set_title(n,fontsize=16)
plt.tight_layout(); plt.savefig('work/spot_user.png',dpi=95)
