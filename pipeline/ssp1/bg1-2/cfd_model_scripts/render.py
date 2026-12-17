"""shaded views of the final surface: simple z-buffer point/triangle splat"""
import numpy as np, numba as nb, matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
d=np.load('../final/Hernandez_Fig1_surface.npz'); X,T=d['X'],d['T']; N=np.cross(X[T[:,1]]-X[T[:,0]],X[T[:,2]]-X[T[:,0]]); N/=np.linalg.norm(N,axis=1,keepdims=True)
@nb.njit(cache=True)
def ras(P,S,W,H):
    Z=np.full((H,W),-1e9); I=np.zeros((H,W)); 
    for t in range(len(P)):
        x0,y0,z0,x1,y1,z1,x2,y2,z2=P[t].ravel(); den=(y1-y2)*(x0-x2)+(x2-x1)*(y0-y2)
        if abs(den)<1e-9: continue
        for j in range(max(0,int(min(y0,y1,y2))),min(H-1,int(max(y0,y1,y2))+1)+1):
            for i in range(max(0,int(min(x0,x1,x2))),min(W-1,int(max(x0,x1,x2))+1)+1):
                a=((y1-y2)*(i-x2)+(x2-x1)*(j-y2))/den; b=((y2-y0)*(i-x2)+(x0-x2)*(j-y2))/den; c=1-a-b
                if a>=-.01 and b>=-.01 and c>=-.01:
                    z=a*z0+b*z1+c*z2
                    if z>Z[j,i]: Z[j,i]=z; I[j,i]=S[t]
    return Z,I
def view(right,up,out,s=3.0):
    r=np.array(right,float); r/=np.linalg.norm(r); u=np.array(up,float); u-=r*(u@r); u/=np.linalg.norm(u); f=np.cross(r,u); C=np.array([289.5,289.5,190.5]); Q=(X-C)@np.c_[r,u,f]; lo=Q.min(0)-8; W,H=(np.ptp(Q[:,:2],axis=0)*s+16*s).astype(int); P=np.c_[(Q[:,0]-lo[0])*s,H-(Q[:,1]-lo[1])*s,Q[:,2]]; n=N@np.c_[r,u,f]; S=np.abs(n@np.array([-.3,.45,.84]))
    Z,I=ras(P[T],S,W,H); m=Z>-1e8; d_=np.where(m,(Z-Z[m].min())/np.ptp(Z[m]),0); sh=.25+.75*I; col=np.ones((H,W,3)); base=np.stack([.55+.4*d_,.12+.2*d_,.12+.18*d_],-1); col[m]=(base*sh[...,None]*1.15)[m]; plt.imsave(out,np.clip(col,0,1)); print(out,W,H)
view([1,0,0],[0,-1,0],'../checks/model_top.png',2.6); view([1,.45,0],[-.15,.3,-1],'../checks/model_oblique.png',2.6)
