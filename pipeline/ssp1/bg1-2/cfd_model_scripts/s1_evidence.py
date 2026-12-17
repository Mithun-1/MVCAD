import sys; sys.path.insert(0,r'D:\Mithun_Files\Hernandez_Fig1_network\cleanup\scripts')
from netio import *; from scipy import ndimage as ndi; import pickle, pandas as pd
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
O=r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\work'; C=r'D:\Mithun_Files\Hernandez_Fig1_network\cfd_model\checks'
raw=np.load(O+r'\raw_fixed.npy').astype(np.float32)
S=ndi.gaussian_filter(raw,1.5); edt=np.load(O+r'\edt.npy')
bgz=np.array([np.median(p[::3,::3]) for p in S]); sig=np.array([1.4826*np.median(np.abs(p[::3,::3]-np.median(p[::3,::3]))) for p in S]); sig=ndi.gaussian_filter1d(sig,5)
print('noise',sig[::30].round(2))
def frame(T):
    r=np.where(np.abs(T[:,:1])<.9,np.array([[1.,0,0]]),np.array([[0,1.,0]])); u=np.cross(T,r); u/=np.linalg.norm(u,axis=1,keepdims=True); return u,np.cross(T,u)
A=np.linspace(0,2*np.pi,16,endpoint=False)
def contrast(P,R):
    """centre minus lower-quartile ring (at R+3..R+5 um), in units of the background noise of that depth"""
    n=len(P); k=min(3,n-1); T=np.array([P[min(n-1,i+k)]-P[max(0,i-k)] for i in range(n)]); T/=np.maximum(np.linalg.norm(T,axis=1,keepdims=True),1e-6)
    u,v=frame(T); d=np.cos(A)[None,:,None]*u[:,None]+np.sin(A)[None,:,None]*v[:,None]
    c=ndi.map_coordinates(S,P.T,order=1,mode='nearest')
    ring=np.median([np.median(ndi.map_coordinates(S,(P[:,None]+d*(R+q)).reshape(-1,3).T,order=1,mode='nearest').reshape(n,-1),1) for q in (3,5)],0)
    return (c-ring)/sig[np.clip(np.round(P[:,0]).astype(int),0,361)]
if __name__=='__main__':
    g=Graph.load(CLEAN/'final2/graph_v1.pkl'); ev={}
    for e,d in g.edges.items():
        P=d['P']; c=contrast(P,min(d['diam'],30)/2); i=tuple(np.clip(np.round(P).astype(int),0,np.array(SHAPE)-1).T); t=edt[i]
        face=np.minimum(559-P[:,1],559-P[:,2])
        ev[e]=dict(snr=float(np.median(c)),lo=float(np.percentile(c,20)),inm=float((t>0).mean()),tmax=float(t.max()),tmed=float(np.median(t)),z=float(P[:,0].mean()),L=plen(P),diam=d['diam'],strip=float((face<6).mean()))
    pickle.dump(ev,open(O+r'\ev.pkl','wb')); D=pd.DataFrame(ev).T
    for a,b in [(0,50),(50,100),(100,200),(200,300),(300,330),(330,345),(345,362)]:
        q=D[(D.z>=a)&(D.z<b)]; print(a,b,len(q),'L',q.L.sum().round(),'snr pct',np.percentile(q.snr,[2,5,10,25,50,75]).round(1),'short<8',(q.L<8).sum())
    fig,ax=plt.subplots(1,2,figsize=(36,18))
    for a,(z0,z1) in zip(ax,[(325,345),(345,362)]):
        I=S[z0:z1].max(0); a.imshow(I,cmap='gray',vmin=np.percentile(I,5),vmax=np.percentile(I,99.3))
        for e,d in g.edges.items():
            P=d['P']; s=(P[:,0]>=z0)&(P[:,0]<z1)
            if s.sum()>1: Q=P.copy(); Q[~s]=np.nan; x=ev[e]['snr']; a.plot(Q[:,2],Q[:,1],lw=1.2,c='r' if x<4 else 'orange' if x<7 else 'yellow' if x<10 else 'lime')
        a.set_title((z0,z1))
    plt.tight_layout(); plt.savefig(C+r'\evidence_bottom.png',dpi=55)
