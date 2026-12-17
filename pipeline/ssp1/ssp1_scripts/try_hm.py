import sys,numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from scipy import ndimage as ndi; from chunks import load
s0,s1,r0,r1,c0,c1=map(int,sys.argv[2:8]); f=float(sys.argv[8]); sz=int(sys.argv[9])
M=np.asarray(load('mask.npy')[s0-10:s1+10,r0:r1,c0:c1]); B=np.asarray(load('bgsub.npy')[s0-10:s1+10,r0:r1,c0:c1],np.float32)
L=ndi.maximum_filter(B,size=sz); H=M&(B>=f*L); H=H[10:-10]; M=M[10:-10]; S=B[10:-10]
I=S.max(0); fig,a=plt.subplots(1,3,figsize=(33,11)); v0,v1=np.percentile(I,[1,99.8])
for q,K,t in zip(a,[None,M.max(0),H.max(0)],['image','mask','mask & half of local max']):
    q.imshow(I,cmap='gray',vmin=v0,vmax=v1); q.set_axis_off(); q.set_title(t)
    if K is not None: q.contour(K,[.5],colors='r',linewidths=.6)
print('fraction',M.mean(),H.mean()); plt.tight_layout(); plt.savefig(sys.argv[1],dpi=55)
