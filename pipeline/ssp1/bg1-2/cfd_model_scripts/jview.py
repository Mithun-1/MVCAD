"""before/after close-ups: python jview.py OUT A.npz B.npz "[[x,y,z],...]" half"""
import sys,json,numpy as np,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
src=open('render.py').read(); a=src.index('@nb.njit'); b=src.index('def view'); import numba as nb; exec(src[a:b].replace('(cache=True)',''))
out,fa,fb,pts,h=sys.argv[1:6]; pts=json.loads(pts); h=float(h); fig,ax=plt.subplots(2,len(pts),figsize=(4.2*len(pts),8.6))
for r,f in enumerate((fa,fb)):
    d=np.load(f); X,T=d['X'],d['T']; C=X[T].mean(1)
    for k,p in enumerate(pts):
        p=np.array(p,float); w=(abs(C-p)<h*1.3).all(1); t=T[w]
        # view along the least-variance direction of the local centre line cloud
        if r==0: 
            u,s,vt=np.linalg.svd(C[w]-C[w].mean(0),full_matrices=False); pts[k]=list(p); VT=globals().setdefault('VT',{}); VT[k]=vt
        vt=VT[k]; sc=600/(2*h); Q=(X[t]-p)@vt.T; N=np.cross(Q[:,1]-Q[:,0],Q[:,2]-Q[:,0]); N/=np.maximum(np.linalg.norm(N,axis=1,keepdims=True),1e-12); N*=np.sign(N[:,2:3]+1e-12); S=.3+.7*np.clip(N@(np.array([-.45,-.5,.74])),0,1)
        P=np.stack([(Q[:,:,0]+h)*sc,(Q[:,:,1]+h)*sc,Q[:,:,2]],-1); Z,I=ras(P,S,600,600); I[Z<-1e8]=1.; ax[r,k].imshow(np.where((Z<-1e8)[...,None],1.,I[...,None]*np.array([.95,.35,.32])+.05)); ax[r,k].axis('off'); ax[r,k].set_title(('Before' if r==0 else 'After, 3 µm')+'  (%d, %d, %d)'%tuple(p.round()),fontsize=12)
plt.tight_layout(); plt.savefig(out,dpi=80)
