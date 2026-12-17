"""is every stretch of the model centerline backed by signal in the stack? brightest voxel within 3 um of the axis against the ring around the vessel"""
import numpy as np; from scipy.ndimage import map_coordinates as mc
V=np.load('vivo.npy').astype(np.float32); M=np.load('../work/v2_model.npz'); P,off,R,D=M['P'],M['off'],M['runs'],M['D']; ac=np.arange(0,2*np.pi,np.pi/8)
def at(p): c=np.stack([p[...,1]-8,(569.5-p[...,2])*1024/560,(p[...,0]-10.5)*1024/560]); ok=(c[0]>=0)&(c[0]<=361)&(c[1]>=0)&(c[1]<=1023)&(c[2]>=0)&(c[2]<=1023); v=mc(V,c.reshape(3,-1),order=1,mode='nearest').reshape(c.shape[1:]); return np.where(ok,v,np.nan)
out=[]
for c,a,b,q in R.tolist():
    p=P[off[c]+a:off[c]+b+1]; t=np.gradient(p,axis=0) if len(p)>1 else np.array([[0,0,1.]]); t/=np.linalg.norm(t,axis=1)[:,None]; u=np.cross(t,np.eye(3)[np.abs(t).argmin(1)]); u/=np.linalg.norm(u,axis=1)[:,None]; w=np.cross(t,u); ring=lambda r: p[:,None]+r*(np.cos(ac)[:,None]*u[:,None]+np.sin(ac)[:,None]*w[:,None])
    with np.errstate(all='ignore'):
        import warnings; warnings.simplefilter('ignore'); core=np.nanmax(np.c_[at(p),at(ring(1.5)),at(ring(3.))],axis=1); bg=np.nanmedian(at(ring(D[q]/2+5)),axis=1)
    L=np.r_[0,np.linalg.norm(np.diff(p,axis=0),axis=1)]; out+= [(q,c,*x,l,k,g) for x,l,k,g in zip(p,L,core,bg)]
O=np.array(out); np.save('support.npy',O); ok=np.isfinite(O[:,6]); L=O[:,5]; s=(O[:,6]>.3)&(O[:,6]-np.nan_to_num(O[:,7])>.12); print('length mm %.1f outside the imaged field %.1f%%'%(L.sum()/1e3,100*L[~ok].sum()/L.sum())); print('backed by signal %.1f%% of the length inside the field'%(100*L[ok&s].sum()/L[ok].sum()))
for n,m in (('y<30',O[:,3]<30),('30-100',(O[:,3]>30)&(O[:,3]<100)),('100-200',(O[:,3]>100)&(O[:,3]<200)),('200-300',(O[:,3]>200)&(O[:,3]<300)),('>300',O[:,3]>300)): print(n,'backed %.1f%%'%(100*L[ok&s&m].sum()/L[ok&m].sum()),'mm %.1f'%(L[ok&m].sum()/1e3))
bad={}
for q in np.unique(O[:,0]): m=O[:,0]==q; bad[int(q)]=(L[m&ok&~s].sum(),L[m].sum(),int(O[m,1][0])+1,O[m,2:5].mean(0).round(0).tolist(),round(float(D[int(q)]),1))
for q,b in sorted(bad.items(),key=lambda z:-z[1][0])[:40]: print('seg',q,'unbacked %.0f of %.0f um vessel %d at %s D %s'%b)
