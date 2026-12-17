# Image (sm1) next to mask, same region. python look_mask.py OUT.png s0 s1 r0 r1 c0 c1 [AXIS 0|1|2] [MASK]
import sys, numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from chunks import load
o=sys.argv[1]; s0,s1,r0,r1,c0,c1=map(int,sys.argv[2:8]); ax=int(sys.argv[8]) if len(sys.argv)>8 else 0; mn=sys.argv[9] if len(sys.argv)>9 else 'mask.npy'
S=np.asarray(load('sm1.npy')[s0:s1,r0:r1,c0:c1],np.float32); M=np.asarray(load(mn)[s0:s1,r0:r1,c0:c1])
I=S.max(ax); K=M.max(ax)
fig,a=plt.subplots(1,2,figsize=(22,11)); v0,v1=np.percentile(I,[1,99.8])
a[0].imshow(I,cmap='gray',vmin=v0,vmax=v1); a[1].imshow(I,cmap='gray',vmin=v0,vmax=v1); a[1].contour(K,[.5],colors='r',linewidths=.6)
for q in a: q.set_axis_off()
plt.suptitle(f's {s0}-{s1} r {r0}-{r1} c {c0}-{c1} projected along axis {ax}'); plt.tight_layout(); plt.savefig(o,dpi=60)
