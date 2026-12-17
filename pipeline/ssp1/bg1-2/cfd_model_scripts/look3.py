import numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from scipy import ndimage as ndi
W=r'D:\Mithun_Files\Hernandez_Fig1_pointcloud\work'
raw=np.load(W+r'\raw_vessel_channel_1um.npy',mmap_mode='r');m=np.load(W+r'\vessel_mask_1um.npy',mmap_mode='r')
fig,ax=plt.subplots(3,3,figsize=(27,16));ax=ax.ravel()
def yz(a,x): I=ndi.gaussian_filter(np.asarray(raw[:,:,x-1:x+2]).astype('f4').mean(2),.8); a.imshow(I,cmap='gray',vmax=np.percentile(I,99.7)); a.contour(np.asarray(m[:,:,x]),[.5],colors='c',linewidths=.5); a.set_title(f'zy x={x}')
def xz(a,y): I=ndi.gaussian_filter(np.asarray(raw[:,y-1:y+2]).astype('f4').mean(1),.8); a.imshow(I,cmap='gray',vmax=np.percentile(I,99.7)); a.contour(np.asarray(m[:,y]),[.5],colors='c',linewidths=.5); a.set_title(f'zx y={y}')
for a,x in zip(ax[:4],(100,300,440,500)): yz(a,x)
for a,y in zip(ax[4:],(60,130,260,350,460)): xz(a,y)
plt.tight_layout();plt.savefig(r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\checks\look3.png',dpi=55)
