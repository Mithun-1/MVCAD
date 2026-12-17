"""model mesh -> filled lumen on the stack's own pixel grid, so both can be drawn by the same see-through renderer"""
from raw3d import *
@nb.njit(cache=True)
def fill(X,T,nz,nr,nc):
    A=np.zeros((nz+1,nr,nc),np.int8); O=np.zeros((nr,nc),np.int8)
    for t in range(len(T)):
        p,q,r=X[T[t,0]],X[T[t,1]],X[T[t,2]]; den=(q[1]-r[1])*(p[0]-r[0])+(r[0]-q[0])*(p[1]-r[1])
        if den==0: continue
        for j in range(max(0,int(np.ceil(min(p[1],q[1],r[1])))),min(nr-1,int(np.floor(max(p[1],q[1],r[1]))))+1):
            for i in range(max(0,int(np.ceil(min(p[0],q[0],r[0])))),min(nc-1,int(np.floor(max(p[0],q[0],r[0]))))+1):
                a=((q[1]-r[1])*(i-r[0])+(r[0]-q[0])*(j-r[1]))/den; b=((r[1]-p[1])*(i-r[0])+(p[0]-r[0])*(j-r[1]))/den
                if a>=0 and b>=0 and a+b<=1: s=1 if den>0 else -1; k=int(np.ceil(a*p[2]+b*q[2]+(1-a-b)*r[2])); A[min(max(k,0),nz),j,i]+=s; O[j,i]+=s
    return A,O
Q=np.c_[(X[:,0]-10.5)/PX-.4931,(569.5-X[:,2])/PX-.5067,X[:,1]-8+.0013]; A,O=fill(Q,T,*R.shape); W=np.cumsum(A,0,dtype=np.int8)[:-1]; s=1 if (W>0).sum()>(W<0).sum() else -1; W=W*s; W+=(W.min(0)<0)[None]; print('values',np.unique(W,return_counts=True)); M_=(W>0).astype(np.uint16); v=M_.sum()*PX*PX; print('lumen volume in the field %.4g um3'%v)
P=X[T]; c=P.mean(1); print('mesh volume %.4g'%abs(np.einsum('ij,ij->i',P[:,0]-290,np.cross(P[:,1]-290,P[:,2]-290)).sum()/6)); np.save('solid.npy',M_.astype(np.uint8))
for x,y in ((.62,-.72),): pass
f,ax=plt.subplots(3,2,figsize=(20,26),facecolor='k')
for a,l in zip(ax,([.62,.62,-.72],[-.3,.75,.6],[.25,.8,.6])):
    e=Cam(l,[0,-1,0] if l[1]<.7 else [0,-.6,1],[290,185,290],800,680,1.2); I=front(R,e.o,e.ex,e.ey,e.ez,e.W,e.H,e.sc,e.L,55,200,.3); J=front(M_,e.o,e.ex,e.ey,e.ez,e.W,e.H,e.sc,e.L,0,1,.12); a[0].imshow(np.clip(I/np.percentile(I,99.5),0,1),cmap='gray'); a[1].imshow(cm(np.clip(J*.85,0,1))); [q.axis('off') for q in a]
plt.tight_layout(); plt.savefig('p_f.jpg',dpi=62,facecolor='k')
