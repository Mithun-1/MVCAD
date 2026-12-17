"""python tubeview.py out geom.pkl axis lo hi u0 u1 v0 v1 : slab mean/max image with swept outline (discs) of vessels in the slab"""
import sys,pickle,numpy as np,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from matplotlib.patches import Circle; from matplotlib.collections import PatchCollection
O=r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\work'; a=sys.argv; ax_,lo,hi,u0,u1,v0,v1=map(int,a[3:10])
Z=np.load(O+r'\raw_fixed.npy',mmap_mode='r'); sl=[slice(None)]*3; oth=[k for k in range(3) if k!=ax_]; sl[ax_]=slice(lo,hi); sl[oth[0]]=slice(max(u0,0),u1); sl[oth[1]]=slice(max(v0,0),v1)
I=np.asarray(Z[tuple(sl)]).astype(np.float32).max(ax_) if '--max' in a else np.asarray(Z[tuple(sl)]).astype(np.float32).mean(ax_); g=pickle.load(open(a[2],'rb'))
fig,x=plt.subplots(1,2,figsize=(22,11*(u1-u0)/(v1-v0)+.5)); g_=float(a[a.index('--g')+1]) if '--g' in a else .5
for k in (0,1):
    x[k].imshow(np.clip(I,0,None)**g_,cmap='gray',extent=(max(v0,0)-.5,max(v0,0)+I.shape[1]-.5,max(u0,0)+I.shape[0]-.5,max(u0,0)-.5),vmin=np.percentile(I,5)**g_,vmax=np.percentile(I,99.5)**g_); x[k].set_xlim(v0,v1); x[k].set_ylim(u1,u0)
X,R,X0=g['X'],g['R'],g['X0']
for c in g['C']:
    P=X[c]; m=(P[:,ax_]>=lo-3)&(P[:,ax_]<=hi+3)&(P[:,oth[0]]>u0-20)&(P[:,oth[0]]<u1+20)&(P[:,oth[1]]>v0-20)&(P[:,oth[1]]<v1+20)
    if not m.any(): continue
    Q=P.copy(); Q[~m]=np.nan; x[1].plot(Q[:,oth[1]],Q[:,oth[0]],c='yellow',lw=1.2); T=np.gradient(P[:,[oth[0],oth[1]]],axis=0); n=np.c_[-T[:,1],T[:,0]]; n/=np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-6)
    for s in (1,-1): W=P[:,[oth[0],oth[1]]]+s*n*R[c][:,None]; W[~m]=np.nan; x[1].plot(W[:,1],W[:,0],c='cyan',lw=1)
    Q=X0[c].copy(); Q[~m]=np.nan; x[1].plot(Q[:,oth[1]],Q[:,oth[0]],c='r',lw=.6)
plt.tight_layout(); plt.savefig(a[1],dpi=60)
