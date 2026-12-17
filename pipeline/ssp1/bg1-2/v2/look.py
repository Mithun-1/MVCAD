"""zoomed views of a surface mesh: look(X,T,centre,size,direction,file)"""
import numpy as np,numba as nb,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
src=open('../cfd_model/scripts/render.py').read(); exec(src[src.index('@nb.njit'):src.index('def view')].replace('(cache=True)',''))
def look(X,T,cen,size,f,ax,px=700,up=None):
    f=np.array(f,float); f/=np.linalg.norm(f); up=np.array([0,1.,0] if abs(f[1])<.9 else [0,0,1.]) if up is None else up; r=np.cross(up,f); r/=np.linalg.norm(r); u=np.cross(f,r); M=np.c_[r,u,f]; s=px/size; P=(X-cen)@M
    w=(abs(P[T[:,0]])<size*.6).all(1); t=T[w]; q=P[t]; N=np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0]); N/=np.maximum(np.linalg.norm(N,axis=1,keepdims=True),1e-12); S=np.abs(N@np.array([-.3,.45,.84])); Q=q.copy(); Q[...,0]=q[...,0]*s+px/2; Q[...,1]=px/2-q[...,1]*s; Q[...,2]=q[...,2]*s
    Z,I=ras(Q,S,px,px); m=Z>-1e8; col=np.ones((px,px,3)); dd=np.where(m,(Z-Z[m].min())/max(np.ptp(Z[m]),1),0) if m.any() else 0; c=np.clip(np.stack([.55+.4*dd,.15+.2*dd,.15+.18*dd],-1)*(.2+.85*I)[...,None]*1.15,0,1); col[m]=c[m]; ax.imshow(col); ax.axis('off')
