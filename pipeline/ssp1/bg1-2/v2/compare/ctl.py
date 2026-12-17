"""is every stretch of the model centerline backed by signal in the stack? brightest voxel within 3 um of the axis against the ring around the vessel"""
import numpy as np; from scipy.ndimage import map_coordinates as mc
V=np.load('vivo.npy').astype(np.float32); M=np.load('../work/v2_model.npz'); P,off,R,D=M['P'],M['off'],M['runs'],M['D']; ac=np.arange(0,2*np.pi,np.pi/8)
def at(p): c=np.stack([p[...,1]-8,(569.5-p[...,2])*1024/560,(p[...,0]-10.5)*1024/560]); ok=(c[0]>=0)&(c[0]<=361)&(c[1]>=0)&(c[1]<=1023)&(c[2]>=0)&(c[2]<=1023); v=mc(V,c.reshape(3,-1),order=1,mode='nearest').reshape(c.shape[1:]); return np.where(ok,v,np.nan)
rng=np.random.default_rng(1)
for sh in ([0,0,0],[17,0,-13],[-15,9,12],[12,-8,17]):
  res=[]; sh=np.array(sh,float)
  for c,a,b,q in R.tolist():
      p=P[off[c]+a:off[c]+b+1]+sh; t=np.gradient(p,axis=0) if len(p)>1 else np.array([[0,0,1.]]); t/=np.linalg.norm(t,axis=1)[:,None]; u=np.cross(t,np.eye(3)[np.abs(t).argmin(1)]); u/=np.linalg.norm(u,axis=1)[:,None]; w=np.cross(t,u); ring=lambda r: p[:,None]+r*(np.cos(ac)[:,None]*u[:,None]+np.sin(ac)[:,None]*w[:,None])
      with np.errstate(all='ignore'):
          import warnings; warnings.simplefilter('ignore'); core=np.nanmax(np.c_[at(p),at(ring(1.5)),at(ring(3.))],axis=1); bg=np.nanmedian(at(ring(D[q]/2+5)),axis=1)
      L=np.r_[0,np.linalg.norm(np.diff(p,axis=0),axis=1)]; res+= [(q,c,*x,l,k,g) for x,l,k,g in zip(p,L,core,bg)]
  O=np.array(res); ok=np.isfinite(O[:,6])&np.isfinite(O[:,7]); L=O[:,5]; e=O[:,6]-O[:,7]
  print(sh,[ 'thr %.2f: %.1f%%'%(t,100*L[ok&(O[:,6]>.3)&(e>t)].sum()/L[ok].sum()) for t in (.12,.2,.3)])
