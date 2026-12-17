"""merge the shortest edges of a refined mesh: python thin.py IN.npz OUT.npz SIZE"""
import sys,numpy as np,numba as nb; from refine import *
@nb.njit(cache=True)
def collapse(X,N,T,ptr,vt,Ue,order,bd,lo,hi):
    n=len(X); lock=np.zeros(n,nb.boolean); done=0; ra=np.empty(64,np.int32); tag=np.full(n,-1,np.int32)
    for q in range(len(order)):
        e=order[q]; a,b=Ue[e]
        if lock[a] or lock[b] or (bd[a] and bd[b]): continue
        if bd[b]: a,b=b,a
        va=ptr[a+1]-ptr[a]; vb=ptr[b+1]-ptr[b]
        if va+vb>13: continue
        if bd[a]: p=X[a].copy()
        else:
            d=X[b]-X[a]; w1=(d*N[a]).sum(); w2=-(d*N[b]).sum(); p=(X[a]+X[b])/2-(w1*N[a]+w2*N[b])/8
        c=0; common=0
        for i in range(ptr[a],ptr[a+1]):
            for k in range(3):
                v=T[vt[i],k]
                if v!=a and tag[v]!=2*q: tag[v]=2*q; ra[c]=v; c+=1
        for i in range(ptr[b],ptr[b+1]):
            for k in range(3):
                v=T[vt[i],k]
                if v==a or v==b: continue
                if tag[v]==2*q: common+=1; tag[v]=2*q+1
                elif tag[v]!=2*q+1: tag[v]=2*q+1; ra[c]=v; c+=1
        if common!=2: continue
        ok=True
        for z in range(c):
            v=ra[z]
            if v!=b and (lock[v] or ((X[v]-p)**2).sum()>hi*hi): ok=False; break
        if not ok: continue
        for s in range(2):
            u=a if s==0 else b; o=b if s==0 else a
            for i in range(ptr[u],ptr[u+1]):
                t=vt[i]; P=np.empty((3,3)); Q=np.empty((3,3)); has=False
                for k in range(3):
                    v=T[t,k]; P[k]=X[v]; Q[k]=p if v==u else X[v]
                    if v==o: has=True
                if has: continue
                m0=np.cross(P[1]-P[0],P[2]-P[0]); m1=np.cross(Q[1]-Q[0],Q[2]-Q[0]); l1=np.sqrt((m1**2).sum()); l0=np.sqrt((m0**2).sum()); ss=((Q[1]-Q[0])**2).sum()+((Q[2]-Q[1])**2).sum()+((Q[0]-Q[2])**2).sum()
                if (m0*m1).sum()<.9*l0*l1 or 3.4641*l1/ss<.55: ok=False; break
            if not ok: break
        if not ok: continue
        X[a]=p
        for i in range(ptr[b],ptr[b+1]):
            t=vt[i]
            if T[t,0]==a or T[t,1]==a or T[t,2]==a: T[t,0]=-1; continue
            for k in range(3):
                if T[t,k]==b: T[t,k]=a
        lock[a]=True; lock[b]=True; done+=1
        for z in range(c): lock[ra[z]]=True
    return done
@nb.njit(cache=True)
def vtri(T,n):
    ptr=np.zeros(n+1,np.int64)
    for t in range(len(T)):
        for k in range(3): ptr[T[t,k]+1]+=1
    for i in range(n): ptr[i+1]+=ptr[i]
    pos=ptr[:-1].copy(); vt=np.empty(3*len(T),np.int32)
    for t in range(len(T)):
        for k in range(3): v=T[t,k]; vt[pos[v]]=t; pos[v]+=1
    return ptr,vt
def thin(X,T,size):
    lo=.8*size; hi=1.33*size
    for ps in range(5):
        n=len(X); E,Ue,cnt,o,f=edge_table(T,n); bd=np.zeros(n,bool); bd[Ue[cnt==1].ravel()]=True; L=np.empty(len(Ue))
        for q in range(0,len(Ue),5000000): L[q:q+5000000]=np.linalg.norm(X[Ue[q:q+5000000,0]]-X[Ue[q:q+5000000,1]],axis=1)
        log('thin',ps,'tris',len(T),'edges pct 1/5/50/95/99/100',np.percentile(L[::7],[1,5,50,95,99]).round(3),L.max().round(3),'mean',L.mean().round(3))
        if ps: tri=tritab(E,cnt,o,f,len(T)); val=np.bincount(T.ravel(),minlength=n).astype(np.int32); z=flips(X,T,E,Ue,cnt,tri,2,val); relax(X,T,Ue,cnt,2,.5); log('  flips',z); L=np.concatenate([np.linalg.norm(X[Ue[q:q+5000000,0]]-X[Ue[q:q+5000000,1]],axis=1) for q in range(0,len(Ue),5000000)]); del tri
        del E,o,f; c=np.where(L<lo)[0]; c=c[np.argsort(L[c])]; del L; N=vnormals(X,T); ptr,vt=vtri(T,n); k=collapse(X,N,T,ptr,vt,Ue,c,bd,lo,hi); del ptr,vt,N; T=T[T[:,0]>=0]; used=np.zeros(n,bool); used[T.ravel()]=True; idx=np.cumsum(used)-1; X=X[used]; T=idx[T].astype(np.int32); log('  merged',k)
        if k<.002*len(X): break
    for r in range(4):
        E,Ue,cnt,o,f=edge_table(T,len(X)); relax(X,T,Ue,cnt,4,.5); tri=tritab(E,cnt,o,f,len(T)); val=np.bincount(T.ravel(),minlength=len(X)).astype(np.int32); z=flips(X,T,E,Ue,cnt,tri,3,val); log('relax',r,'flips',z)
    stats(X,T,'final'); return X,T
if __name__=='__main__':
    d=np.load(sys.argv[1]); X,T=thin(d['X'],d['T'],float(sys.argv[3])); q=X[T[::max(1,len(T)//2000000)]]; a=np.linalg.norm(q-np.roll(q,-1,1),axis=2); A=np.linalg.norm(np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0]),axis=1)/2; Q=4*np.sqrt(3)*A/(a**2).sum(1); log('quality pct 0/.1/1/50',np.percentile(Q,[0,.1,1,50]).round(3)); np.savez(sys.argv[2],X=X,T=T)
