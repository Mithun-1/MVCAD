"""MyGeom.dat against the CFD mesh: same triangles, same nodes. Read in blocks of lines."""
import sys,numpy as np,itertools; from surf import load
X,T,*_=load((sys.argv[2] if len(sys.argv)>2 else 'final/Hernandez_Fig1_v2_fine.surf') if 1 else 'final/Hernandez_Fig1_v2_fine.surf'); f=open(sys.argv[1],'rb'); h=[f.readline().decode().strip() for _ in range(4)]; print(h); n,m=len(X),len(T)
assert h[2].startswith('ZONE N=%d,E=%d,'%(n,m)); B=500000; worst=0.; ok=True; zero=True; lo=np.full(3,9e9); hi=-lo
def rows(count,k):
    for a in range(0,count,B):
        c=min(B,count-a); l=list(itertools.islice(f,c)); assert len(l)==c; v=np.array(b' '.join(l).split(),dtype=float); assert len(v)==c*k; yield a,v.reshape(-1,k)
for a,v in rows(n,6): worst=max(worst,abs(v[:,:3]-X[a:a+len(v)]).max()); zero&=not v[:,3:].any(); lo=np.minimum(lo,v[:,:3].min(0)); hi=np.maximum(hi,v[:,:3].max(0))
for a,v in rows(m,3): ok&=bool((v-1==T[a:a+len(v)]).all())
print('nodes',n,'triangles',m,'largest node difference',worst,'triangles identical',ok,'force columns zero',zero,'range',lo,hi,'nothing left over',f.read()==b'')
