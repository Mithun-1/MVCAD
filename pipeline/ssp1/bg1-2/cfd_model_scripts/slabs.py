"""local-contrast slabs with reviewed network (cyan) and additions (orange). python slabs.py out z0 z1 [y0 y1 x0 x1] [net]"""
import sys,pickle,numpy as np,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from scipy.spatial import cKDTree
O=r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\work'
a=sys.argv; out=a[1]; z0,z1=int(a[2]),int(a[3]); y0,y1,x0,x1=map(int,a[4:8]) if len(a)>7 else (0,560,0,560); net=a[8] if len(a)>8 else O+r'\net_ext.pkl'
Z=np.load(O+r'\z.npy',mmap_mode='r'); I=np.clip(np.asarray(Z[z0:z1,y0:y1,x0:x1]),0,12).max(0)
old=cKDTree(np.vstack([p for *_,p in pickle.load(open(O+r'\net.pkl','rb'))[1].values()])); N,E,ex,_=pickle.load(open(net,'rb'))
fig,ax=plt.subplots(1,2,figsize=(26,13*(y1-y0)/(x1-x0)+.6))
for k in (0,1): ax[k].imshow(I,cmap='gray',extent=(x0-.5,x1-.5,y1-.5,y0-.5),vmin=1,vmax=12)
for _,_,P in E.values():
    s=(P[:,0]>=z0)&(P[:,0]<=z1)
    if s.sum()<2: continue
    new=old.query(P)[0]>4; 
    for m,c in ((s&~new,'cyan'),(s&new,'orange')):
        Q=P.copy(); Q[~m]=np.nan; ax[1].plot(Q[:,2],Q[:,1],c=c,lw=1.5)
for n,p in N.items():
    if z0<=p[0]<=z1: ax[1].plot(p[2],p[1],'*' if n in ex else '.',c='lime' if n in ex else 'r',ms=9 if n in ex else 5)
for k in (0,1): ax[k].set_xlim(x0,x1); ax[k].set_ylim(y1,y0)
plt.tight_layout(); plt.savefig(out,dpi=60)
