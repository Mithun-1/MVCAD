"""Border-corrected 1 um volume + mask (the last row/column of the earlier volume was zero, which put false vessels along the image edges)."""
import numpy as np, time
from scipy import ndimage as ndi
from skimage.filters import apply_hysteresis_threshold, threshold_otsu
W=r'D:\Mithun_Files\Hernandez_Fig1_pointcloud\work'; O=r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\work'
raw=np.load(W+r'\raw_vessel_channel_1um.npy').astype(np.float32)
raw[:,-1]=raw[:,-2]; raw[:,:,-1]=raw[:,:,-2]
np.save(O+r'\raw_fixed.npy',raw.astype(np.float16))
v=ndi.gaussian_filter(raw,1.0); np.save(O+r'\smooth1.npy',v.astype(np.float16))
for z in range(len(v)):
    v[z]-=ndi.gaussian_filter(ndi.grey_opening(v[z],size=(41,41)),5)
np.maximum(v,0,out=v)
lev=ndi.uniform_filter1d(np.array([np.percentile(v[z],99) for z in range(len(v))]),15,mode='nearest')
v/=lev[:,None,None]
hi=threshold_otsu(v[::3,::3,::3].ravel()); m=apply_hysteresis_threshold(v,.5*hi,hi)
m=ndi.binary_fill_holes(ndi.binary_closing(m,ndi.generate_binary_structure(3,1)))
lab,n=ndi.label(m); k=np.bincount(lab.ravel())>=1000; k[0]=False; m=k[lab]
old=np.load(W+r'\vessel_mask_1um.npy')
print('thr',hi,'mask',m.mean(),'old',old.mean(),'dice with old',2*(m&old).sum()/(m.sum()+old.sum()))
print('edge strip y>=553',m[:,553:].mean(),old[:,553:].mean(),'x',m[:,:,553:].mean(),old[:,:,553:].mean())
np.save(O+r'\mask.npy',m); np.save(O+r'\norm.npy',v.astype(np.float16)); np.save(O+r'\edt.npy',ndi.distance_transform_edt(np.pad(m,1,mode='edge'))[1:-1,1:-1,1:-1].astype(np.float32))
