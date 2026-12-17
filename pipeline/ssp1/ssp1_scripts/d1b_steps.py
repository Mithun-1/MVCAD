# Step offsets at the 50 um section boundaries (first slice of a section = 1401+10k): phase correlation across the
# boundary minus the mean step inside sections (vessels run obliquely, so every 5 um step moves the image a little).
import os, numpy as np, pandas as pd
from scipy import ndimage as ndi
from skimage.registration import phase_cross_correlation as pcc
ROOT=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..'); A=np.load(ROOT+'/raw/crop.npy',mmap_mode='r'); S0=1404
def hp(k): im=np.asarray(A[k-S0],np.float32)[100:1580,100:1550]; return np.log1p(np.maximum(im-ndi.gaussian_filter(im,10),0))
rows=[]
for b in range(1411,1656,10):
    if b-2<S0 or b+1>=S0+A.shape[0]: continue
    a1,a0,b0,b1=hp(b-2),hp(b-1),hp(b),hp(b+1)
    s_in=(pcc(a1,a0,upsample_factor=10,normalization=None)[0]+pcc(b0,b1,upsample_factor=10,normalization=None)[0])/2
    s_x=pcc(a0,b0,upsample_factor=10,normalization=None)[0]
    rows.append(dict(first=b,in_r=s_in[0],in_c=s_in[1],x_r=s_x[0],x_c=s_x[1],step_r=s_x[0]-s_in[0],step_c=s_x[1]-s_in[1]))
D=pd.DataFrame(rows); print(D.round(2).to_string()); D.to_csv(ROOT+'/work/steps.csv',index=False)
print('mean |step|',np.hypot(D.step_r,D.step_c).mean().round(2),'cum r',D.step_r.cumsum().round(1).tolist(),'cum c',D.step_c.cumsum().round(1).tolist())
