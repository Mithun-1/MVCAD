import sys; sys.path.insert(0,r'D:\Mithun_Files\Hernandez_Fig1_network\cleanup\scripts')
from netio import *
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
v=np.load(WORK/'vessel_normalised_1um.npy',mmap_mode='r'); m=np.load(WORK/'vessel_mask_1um.npy',mmap_mode='r')
raw=np.load(WORK/'raw_vessel_channel_1um.npy',mmap_mode='r')
g=Graph.load(CLEAN/'final2/graph_v1.pkl')
print(v.shape,m.dtype,m.mean())
print('mask by x col',m.mean((0,1))[[0,2,5,10,15,20,30,50,100,500,540,550,555,559]].round(3));print('y',m.mean((0,2))[[0,2,5,10,15,20,30,50,100,500,540,550,555,559]].round(3));print('z',m.mean((1,2))[::30].round(3))
A=np.concatenate([e['P'] for e in g.edges.values()]);print('min max',A.min(0),A.max(0))
fig,ax=plt.subplots(2,3,figsize=(24,16))
for a,(z0,z1) in zip(ax.flat,[(0,30),(60,90),(120,150),(180,210),(260,290),(330,361)]):
    I=np.asarray(v[z0:z1]).max(0); a.imshow(I,cmap='gray',vmax=np.percentile(I,99.5))
    for e in g.edges.values():
        P=e['P']; s=(P[:,0]>=z0)&(P[:,0]<z1)
        if s.sum()>1: Q=P.copy(); Q[~s]=np.nan; a.plot(Q[:,2],Q[:,1],lw=.8,c=plt.cm.turbo(min(1,e['diam']/20)))
    a.set_title(f'z {z0}-{z1}')
plt.tight_layout(); plt.savefig(r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\checks\look1.png',dpi=70)
