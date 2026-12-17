import sys,pickle,numpy as np; from scipy import ndimage as ndi
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
O=r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\work'
def overlay(paths,out,slabs,box=None,dpi=50,cols=2,extra=None,colors=None):
    raw=np.load(O+r'\raw_fixed.npy',mmap_mode='r'); rows=int(np.ceil(len(slabs)/cols)); fig,ax=plt.subplots(rows,cols,figsize=(20*cols,20*rows),squeeze=False)
    for a,(z0,z1) in zip(ax.ravel(),slabs):
        I=ndi.gaussian_filter(np.asarray(raw[z0:z1]).astype(np.float32),1).max(0); a.imshow(I**.7,cmap='gray',vmin=np.percentile(I,5)**.7,vmax=np.percentile(I,99.5)**.7)
        for c,PP in (('c',extra or []),('r',paths)):
            for k,P in enumerate(PP):
                P=np.asarray(P); s=(P[:,0]>=z0)&(P[:,0]<z1)
                if s.sum()>1: Q=P.copy(); Q[~s]=np.nan; a.plot(Q[:,2],Q[:,1],lw=1.3,c=c if colors is None or c=='c' else colors[k])
        a.set_title((z0,z1)); 
        if box: a.set_xlim(box[0],box[1]); a.set_ylim(box[3],box[2])
        else: a.set_xlim(-12,572); a.set_ylim(572,-12)
    plt.tight_layout(); plt.savefig(out,dpi=dpi); plt.close()
if __name__=='__main__':
    N,E,ex,cuts=pickle.load(open(O+r'\net.pkl','rb')); C=r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\checks'
    overlay([p for *_,p in E.values()],C+r'\net_A.png',[(0,25),(25,60),(60,100),(100,140)],extra=cuts)
    overlay([p for *_,p in E.values()],C+r'\net_B.png',[(220,260),(300,330),(330,348),(348,362)],extra=cuts)
