"""same orthographic camera for the stack and for the model surface"""
import sys,numpy as np,numba as nb; sys.path.insert(0,'..')
PX=560/1024
@nb.njit(parallel=True,fastmath=True,cache=True)
def vol(V,o,ex,ey,ez,W,H,sc,L,lo,hi,op,fade,step=.6):
    out=np.zeros((H,W,2)); nz,nr,nc=V.shape
    for j in nb.prange(H):
        for i in range(W):
            T=1.; I=0.; Zs=0.
            for k in range(int(L/step)):
                t=k*step; x=o[0]+ex[0]*i/sc+ey[0]*j/sc+ez[0]*t; y=o[1]+ex[1]*i/sc+ey[1]*j/sc+ez[1]*t; z=o[2]+ex[2]*i/sc+ey[2]*j/sc+ez[2]*t
                c=(x-10.5)/PX; s=y-8; r=(569.5-z)/PX
                if c<0 or s<0 or r<0 or c>=nc-1 or s>=nz-1 or r>=nr-1: continue
                a=int(s);b=int(r);d=int(c); u=s-a;v=r-b;w=c-d
                q=((V[a,b,d]*(1-w)+V[a,b,d+1]*w)*(1-v)+(V[a,b+1,d]*(1-w)+V[a,b+1,d+1]*w)*v)*(1-u)+((V[a+1,b,d]*(1-w)+V[a+1,b,d+1]*w)*(1-v)+(V[a+1,b+1,d]*(1-w)+V[a+1,b+1,d+1]*w)*v)*u
                e=(q-lo)/(hi-lo)
                if e<=0: continue
                e=min(e,1.); al=1-np.exp(-op*e*e*step); I+=T*al*e**.5; Zs+=T*al*t; T*=1-al
                if T<.01: break
            out[j,i,0]=I; out[j,i,1]=Zs/(1-T) if T<.9999 else -1
    return out
@nb.njit(cache=True)
def ras(P,T,W,H):
    Z=np.full((H,W),1e9); N=np.zeros((H,W,3))
    for t in range(len(T)):
        p,q,r=P[T[t,0]],P[T[t,1]],P[T[t,2]]; den=(q[1]-r[1])*(p[0]-r[0])+(r[0]-q[0])*(p[1]-r[1])
        if abs(den)<1e-12: continue
        u=q-p; v=r-p; n=np.array([u[1]*v[2]-u[2]*v[1],u[2]*v[0]-u[0]*v[2],u[0]*v[1]-u[1]*v[0]]); n/=np.sqrt((n**2).sum())+1e-30
        for j in range(max(0,int(np.floor(min(p[1],q[1],r[1])))),min(H-1,int(np.ceil(max(p[1],q[1],r[1]))))+1):
            for i in range(max(0,int(np.floor(min(p[0],q[0],r[0])))),min(W-1,int(np.ceil(max(p[0],q[0],r[0]))))+1):
                a=((q[1]-r[1])*(i-r[0])+(r[0]-q[0])*(j-r[1]))/den; b=((r[1]-p[1])*(i-r[0])+(p[0]-r[0])*(j-r[1]))/den; c=1-a-b
                if a>=-1e-6 and b>=-1e-6 and c>=-1e-6:
                    z=a*p[2]+b*q[2]+c*r[2]
                    if z<Z[j,i]: Z[j,i]=z; N[j,i]=n
    return Z,N
class Cam:
    def __init__(s,look,up,center,w,h,sc):   # look = viewing direction, up = image up, w,h in um
        ez=np.array(look,float); ez/=np.linalg.norm(ez); u=np.array(up,float); u-=ez*(u@ez); u/=np.linalg.norm(u); s.ey=-u; s.ez=ez; s.ex=np.cross(ez,u); s.ex/=np.linalg.norm(s.ex); s.sc=sc; s.W,s.H=int(w*sc),int(h*sc); s.L=1100.; s.o=np.array(center,float)-s.ex*w/2-s.ey*h/2-ez*s.L/2
    def vivo(s,V,lo=.25,hi=1.1,op=.25): return vol(V,s.o,s.ex,s.ey,s.ez,s.W,s.H,s.sc,s.L,lo,hi,op,0.)
    def model(s,X,T): P=(X-s.o)@np.c_[s.ex,s.ey,s.ez]; P[:,:2]*=s.sc; Z,N=ras(P,T,s.W,s.H); s.inside=N[...,2]>0; N[s.inside]*=-1; return Z,N
