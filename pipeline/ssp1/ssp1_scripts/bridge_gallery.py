# Gallery of bridges: three projections around each bridge (sm1 image), the bridge drawn in red on the right copy.
import sys,pickle,numpy as np,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
from chunks import load
B=pickle.load(open('../work/bridges.pkl','rb')); rng=np.random.default_rng(int(sys.argv[2]) if len(sys.argv)>2 else 0)
pick=rng.choice(len(B),min(12,len(B)),replace=False); S=load('sm1.npy'); h=22
fig,ax=plt.subplots(len(pick),4,figsize=(16,4*len(pick)))
for row,k in zip(ax,pick):
    P,L,sig=B[k]; p,q=P[0],P[-1]; c=np.round(P[len(P)//2]).astype(int); lo=np.maximum(c-h,0); hi=np.minimum(c+h,1000)
    V=np.asarray(S[lo[0]:hi[0],lo[1]:hi[1],lo[2]:hi[2]],np.float32)
    for j,(axn,(i1,i2)) in enumerate([(0,(2,1)),(1,(2,0)),(2,(1,0))]):
        I=V[max(0,h-4):h+5].max(0) if axn==0 else (V[:,max(0,h-4):h+5].max(1) if axn==1 else V[:,:,max(0,h-4):h+5].max(2))
        a=row[j]; a.imshow(I,cmap='gray',vmin=np.percentile(I,2),vmax=np.percentile(I,99.5)); a.plot(P[:,i1]-lo[i1],P[:,i2]-lo[i2],'r-',lw=1)
        a.set_title('bridge %d  L %.1f sig %.2f  view %d'%(k,L,sig,axn),fontsize=8); a.set_axis_off()
    I=V.max(0); row[3].imshow(I,cmap='gray',vmin=np.percentile(I,2),vmax=np.percentile(I,99.5)); row[3].set_title('full max s %d-%d'%(lo[0],hi[0]),fontsize=8); row[3].set_axis_off()
plt.tight_layout(); plt.savefig(sys.argv[1],dpi=55)
