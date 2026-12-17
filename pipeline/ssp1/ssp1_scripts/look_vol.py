# Max projections of work/vol.npy in the model frame. python look_vol.py OUT.png AXIS lo hi [x0 x1 z0 z1 y0 y1]
# AXIS y: look down (x right, z up); x: look along x (z right, y down); z: look along z (x right, y down)
import sys, numpy as np, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
V=np.load(sys.argv[5] if len(sys.argv)>5 and sys.argv[5].endswith('.npy') else '../work/vol.npy',mmap_mode='r')
out,ax,lo,hi=sys.argv[1],sys.argv[2],int(sys.argv[3]),int(sys.argv[4])
if ax=='y': I=np.asarray(V[lo:hi]).astype(np.float32).max(0); ext=[0,1000,0,1000]; xl,yl='x','z'      # rows r: z=1000-r -> origin upper means z down... use extent
elif ax=='x': I=np.asarray(V[:,:,lo:hi]).astype(np.float32).max(2)[:, ::-1]; ext=[0,1000,1000,0]; xl,yl='z','y'
else: I=np.asarray(V[:,1000-hi:1000-lo,:]).astype(np.float32).max(1); ext=[0,1000,1000,0]; xl,yl='x','y'
if ax=='y': ext=[0,1000,0,1000]
v0,v1=np.percentile(I,[1,99.7]); fig=plt.figure(figsize=(14,14)); plt.imshow(I,cmap='gray',vmin=v0,vmax=v1,extent=ext); plt.xlabel(xl); plt.ylabel(yl); plt.title(f'{ax} {lo}-{hi}')
plt.tight_layout(); plt.savefig(out,dpi=70)
