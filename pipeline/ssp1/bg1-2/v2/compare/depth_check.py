from raw_make import *
M_=np.load('solid.npy',mmap_mode='r'); r0,r1,c0,c1=180,500,480,760; A=R[:,r0:r1,c0:c1]; B=np.asarray(M_[:,r0:r1,c0:c1])
f,x=plt.subplots(2,6,figsize=(30,12))
for k,(a,b) in enumerate(((0,60),(60,120),(120,180),(180,240),(240,300),(300,362))):
    p=A[a:b].max(0); x[0,k].imshow(p,cmap='gray',vmin=np.percentile(p,2),vmax=np.percentile(p,99.7)); x[1,k].imshow(p,cmap='gray',vmin=np.percentile(p,2),vmax=np.percentile(p,99.7)); x[1,k].contour(B[a:b].max(0),[.5],colors='r',linewidths=1); x[0,k].set_title('slices %d-%d'%(a,b)); x[0,k].axis('off'); x[1,k].axis('off')
plt.tight_layout(); plt.savefig('p_chk.jpg',dpi=70)
