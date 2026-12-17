from make import *
W=V.copy(); W[30:]=-1; raw=np.load('D:/Mithun_Files/Hernandez_Fig1_pointcloud/work/raw_vessel_channel_1um.npy',mmap_mode='r')
c=Cam([0,1,0],[0,0,1],[290.5,188.5,289.5],560,560,2.); a,b=pair(c,clip(10.5,570.5,0,38,9.5,569.5),W,fl=.5)
f,x=plt.subplots(1,3,figsize=(27,9)); x[0].imshow(raw[0:30].max(0),cmap='gray',vmin=40,vmax=230); x[1].imshow(a); x[2].imshow(b); [q.axis('off') for q in x]; plt.tight_layout(pad=.3); plt.savefig('p_surf.jpg',dpi=65)
