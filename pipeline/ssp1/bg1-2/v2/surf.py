import numpy as np
def load(fn):
    b=np.memmap(fn,np.uint8,'r'); assert bytes(b[:8])==b'MVSURF1\n'; nv,nt,no,nr=np.frombuffer(b[8:40],np.int64); p=40
    def take(n,dt):
        nonlocal p; a=np.frombuffer(b,dt,int(n),p); p+=a.nbytes; return a
    X=take(nv*3,float).reshape(-1,3); od=take(no*4,float).reshape(-1,4); oi=take(no*4,np.int32).reshape(-1,4); T=take(nt*3,np.int32).reshape(-1,3); ring=take(nr,np.int32)
    return X,T,od,oi,np.split(ring,np.cumsum(oi[:,1])[:-1])
