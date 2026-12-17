import numpy as np,pickle,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
V=np.load('../../Hernandez_Fig1_pointcloud/work/raw_vessel_channel_1um.npy',mmap_mode='r'); print(V.shape)
M=np.load('work/v2_model.npz'); P,off,runs,D=(M[k] for k in('P','off','runs','D')); G=pickle.load(open('work/geom_a.pkl','rb')); X0=np.c_[G['X0'][:,2]+10.5,G['X0'][:,0]+8,569.5-G['X0'][:,1]]
f,a=plt.subplots(3,1,figsize=(16,17))
# model box coords: x=col+10.5, y=slice+8, z=569.5-row
for ax,(lo,hi,k,name) in zip(a,(((0,8,500),(260,62,580),1,'top view: z against x, brightest over y 8-62'),((0,0,540),(260,90,570),2,'side view: y against x, brightest over z 540-570'),((0,0,562),(260,90,570),2,'side view, only the last 8 um at the image edge'))):
    c0,c1=max(0,int(lo[0]-10.5)),int(hi[0]-10.5); s0,s1=max(0,lo[1]-8),hi[1]-8; r0,r1=max(0,int(569.5-hi[2])),int(569.5-lo[2]); I=np.asarray(V[s0:s1,r0:r1,c0:c1]).astype(float)
    if k==1: J=I.max(0); ext=(c0+10.5,c1+10.5,569.5-r1,569.5-r0); ax.imshow(J,cmap='gray',extent=ext,vmax=np.percentile(J,99.5)); u,v=0,2
    else: J=I.max(1); ext=(c0+10.5,c1+10.5,s1+8,s0+8); ax.imshow(J,cmap='gray',extent=ext,vmax=np.percentile(J,99.5)); u,v=0,1
    for c in range(len(off)-1):
        p=P[off[c]:off[c+1]]; m=((p>=lo)&(p<=hi)).all(1); q=np.where(m[:,None],p,np.nan); ax.plot(q[:,u],q[:,v],color='#39d0ff' if c==3 else '#4f8f5a',lw=2 if c==3 else .8)
    i=G['C'][3] if np.abs(np.c_[G['X'][:,2]+10.5,G['X'][:,0]+8,569.5-G['X'][:,1]][G['C'][3]][0]-P[off[3]]).max()<2 else G['C'][3]; q=X0[i]; ax.plot(q[:,u],q[:,v],'--',color='#ffb000',lw=1.2); ax.plot(106.65,(0,31.5,569.3)[v],'r+',ms=16,mew=2); ax.set_xlim(0,260); ax.set_title(name+' | blue v2, dashed image axis')
plt.tight_layout(); plt.savefig('work/vein.png',dpi=65)
