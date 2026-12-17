# Whole box: image max projection beside the vessel graph, same view. python overview.py NET.pkl OUT.png AXIS(0 top view | 2 side view along x)
import sys,pickle,numpy as np,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from chunks import load
N,E,ex,cuts=pickle.load(open(sys.argv[1],'rb')); ax=int(sys.argv[3]); S=load('sm1.npy')
if ax==0: I=np.max([np.asarray(S[k:k+50],np.float32).max(0) for k in range(0,1000,50)],0); i1,i2=2,1; lab=('x','1000 - z')
else: I=np.max([np.asarray(S[:,:,k:k+50],np.float32).max(2) for k in range(0,1000,50)],0)[:, :]; i1,i2=1,0; lab=('1000 - z','y (depth)')
fig,a=plt.subplots(1,2,figsize=(24,12.5)); g=I**.5; v0,v1=np.percentile(g,[2,99.7])
for q in a: q.imshow(g,cmap='gray',vmin=v0,vmax=v1,extent=(-.5,999.5,999.5,-.5)); q.set_xlabel(lab[0]); q.set_ylabel(lab[1])
a[1].imshow(np.zeros_like(g),cmap='gray',extent=(-.5,999.5,999.5,-.5))
segs=[P[:,[i1,i2]] for a_,b_,P in E.values()]; dep=np.array([P[:,0].mean() for a_,b_,P in E.values()]) if ax==0 else np.array([P[:,2].mean() for a_,b_,P in E.values()])
lc=LineCollection(segs,colors=plt.cm.turbo(dep/1000),linewidths=.5); a[1].add_collection(lc)
X=np.array([N[n] for n in ex]); a[1].plot(X[:,i1],X[:,i2],'.',ms=2,c='w')
a[0].set_title('image (smoothed 1 um), max projection'); a[1].set_title('vessel graph, %d segments, colour = %s, white dots = openings'%(len(E),'depth y' if ax==0 else 'x'))
plt.tight_layout(); plt.savefig(sys.argv[2],dpi=60)
