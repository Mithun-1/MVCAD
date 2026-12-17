import sys; sys.path.insert(0,r'D:\Mithun_Files\Hernandez_Fig1_network\cleanup\scripts')
from netio import *
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
raw=np.load(WORK/'raw_vessel_channel_1um.npy',mmap_mode='r'); m=np.load(WORK/'vessel_mask_1um.npy',mmap_mode='r')
g=Graph.load(CLEAN/'final2/graph_v1.pkl')
from scipy import ndimage as ndi
fig,ax=plt.subplots(2,4,figsize=(40,20))
for j,(z0,z1) in enumerate([(0,30),(180,210),(300,330),(335,362)]):
    I=ndi.gaussian_filter(np.asarray(raw[z0:z1]).astype(np.float32),.7).max(0)
    for i in (0,1):
        a=ax[i,j]; a.imshow(I,cmap='gray',vmin=np.percentile(I,5),vmax=np.percentile(I,99.5)); a.set_title(f'z {z0}-{z1}')
    a=ax[1,j]; a.contour(np.asarray(m[z0:z1]).max(0),[.5],colors='c',linewidths=.4)
    for e in g.edges.values():
        P=e['P']; s=(P[:,0]>=z0)&(P[:,0]<z1)
        if s.sum()>1: Q=P.copy(); Q[~s]=np.nan; a.plot(Q[:,2],Q[:,1],lw=1,c='r')
plt.tight_layout(); plt.savefig(r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\checks\look2.png',dpi=50)
