"""refine a smooth closed-wall mesh to a uniform edge length on its curved (PN) surface: python refine.py IN.npz OUT.npz SIZE"""
import sys,time,numpy as np,numba as nb; t0=time.time()
def log(*a): print('%5.0fs'%(time.time()-t0),*a,flush=True)
@nb.njit(cache=True)
def vnormals(X,T):
    N=np.zeros_like(X)
    for t in range(len(T)):
        a,b,c=T[t]; u=X[b]-X[a]; v=X[c]-X[a]; n=np.cross(u,v); 
        for k in (a,b,c): N[k]+=n
    for i in range(len(N)): N[i]/=max(np.sqrt((N[i]**2).sum()),1e-30)
    return N
def edge_table(T,n):
    """edge id per triangle side (side k is T[k],T[k+1]); ends; use count"""
    m=len(T); key=np.empty(3*m,np.int64)
    for k in range(3): a=T[:,k].astype(np.int64); b=T[:,(k+1)%3].astype(np.int64); key[k*m:(k+1)*m]=np.minimum(a,b)*n+np.maximum(a,b)
    o=np.argsort(key,kind='stable'); ks=key[o]; del key; new=np.r_[True,ks[1:]!=ks[:-1]]; gid=np.cumsum(new)-1; E=np.empty(3*m,np.int32); E[o]=gid; u=ks[new]; cnt=np.bincount(gid).astype(np.int8); return E.reshape(3,m).T.copy(),np.c_[u//n,u%n].astype(np.int32),cnt,o,np.where(new)[0]
@nb.njit(cache=True)
def midpoints(X,N,Ue,bd,box,outX,outN):
    for q in range(len(Ue)):
        a,b=Ue[q]; na=N[a].copy(); nb_=N[b].copy(); d=X[b]-X[a]; ax=-1
        if bd[q]:
            for k in range(3):
                if abs(X[a,k]-X[b,k])<1e-6 and (abs(X[a,k])<1e-6 or abs(X[a,k]-box[k])<1e-6): ax=k
            if ax>=0: na[ax]=0; nb_[ax]=0; na/=np.sqrt((na**2).sum()); nb_/=np.sqrt((nb_**2).sum())
        w1=(d*na).sum(); w2=-(d*nb_).sum(); L=np.sqrt((d**2).sum()); corr=(w1*na+w2*nb_)/8
        c=np.sqrt((corr**2).sum()); 
        if c>.12*L: corr*=.12*L/c
        m=(X[a]+X[b])/2-corr
        if ax>=0: m[ax]=X[a,ax]
        outX[q]=m; s=N[a]+N[b]; v=2*(d*s).sum()/max(L*L,1e-12); n=s-v*d; outN[q]=n/max(np.sqrt((n**2).sum()),1e-30)
@nb.njit(cache=True)
def retri(X,T,M,out):
    """conforming split of every triangle by its marked sides"""
    o=0
    for t in range(len(T)):
        a,b,c=T[t]; p,q,r=M[t]; k=(p>=0)+(q>=0)+(r>=0)
        if k==0: out[o]=(a,b,c); o+=1; continue
        if k==3: out[o]=(a,p,r); out[o+1]=(p,b,q); out[o+2]=(r,q,c); out[o+3]=(p,q,r); o+=4; continue
        if k==1:
            if q>=0: a,b,c,p=b,c,a,q
            elif r>=0: a,b,c,p=c,a,b,r
            out[o]=(a,p,c); out[o+1]=(p,b,c); o+=2; continue
        # two marked: rotate so that the unmarked side is c-a
        if p<0: a,b,c,p,q=b,c,a,q,r
        elif q<0: a,b,c,p,q=c,a,b,r,p
        out[o]=(p,b,q); d1=((X[a]-X[q])**2).sum(); d2=((X[p]-X[c])**2).sum()
        if d1<d2: out[o+1]=(a,p,q); out[o+2]=(a,q,c)
        else: out[o+1]=(a,p,c); out[o+2]=(p,q,c)
        o+=3
    return o
@nb.njit(cache=True)
def flips(X,T,E,Ue,cnt,tri,passes,val):
    """flip sides that fail the angle test, if the two triangles are nearly coplanar"""
    total=0; nE=len(Ue)
    for ps in range(passes):
        z=0
        for e in range(nE):
            if cnt[e]!=2: continue
            t1,t2=tri[e]; a,b=Ue[e]
            for k in range(3):
                if E[t1,k]==e: k1=k
                if E[t2,k]==e: k2=k
            a=T[t1,k1]; b=T[t1,(k1+1)%3]; c=T[t1,(k1+2)%3]; d=T[t2,(k2+2)%3]
            if c==d or T[t2,k2]!=b: continue
            u=X[a]-X[c]; v=X[b]-X[c]; u2=X[a]-X[d]; v2=X[b]-X[d]; c1=(u*v).sum()/np.sqrt((u**2).sum()*(v**2).sum()); c2=(u2*v2).sum()/np.sqrt((u2**2).sum()*(v2**2).sum())
            if c1+c2>-1e-3: continue           # opposite angles sum to less than 180 degrees
            n1=np.cross(X[b]-X[a],X[c]-X[a]); n2=np.cross(X[a]-X[b],X[d]-X[b]); m1=np.cross(X[d]-X[a],X[c]-X[a]); m2=np.cross(X[b]-X[d],X[c]-X[d]); s=np.sqrt((n1**2).sum()*(n2**2).sum()); r=np.sqrt((m1**2).sum()*(m2**2).sum())
            if r<1e-12 or (n1*n2).sum()<.85*s or (m1*m2).sum()<.85*r or (m1*n1).sum()<=0 or (m2*n2).sum()<=0: continue
            if val[a]<=4 or val[b]<=4 or val[c]>=9 or val[d]>=9: continue
            val[a]-=1; val[b]-=1; val[c]+=1; val[d]+=1
            eca=E[t1,(k1+2)%3]; ebc=E[t1,(k1+1)%3]; ead=E[t2,(k2+1)%3]; edb=E[t2,(k2+2)%3]
            # t1 -> a d c , t2 -> d b c
            T[t1,0]=a;T[t1,1]=d;T[t1,2]=c; E[t1,0]=ead;E[t1,1]=e;E[t1,2]=eca; T[t2,0]=d;T[t2,1]=b;T[t2,2]=c; E[t2,0]=edb;E[t2,1]=ebc;E[t2,2]=e; Ue[e,0]=min(c,d);Ue[e,1]=max(c,d)
            for q in range(2):
                if tri[ebc,q]==t1: tri[ebc,q]=t2; break
            for q in range(2):
                if tri[ead,q]==t2: tri[ead,q]=t1; break
            z+=1
        total+=z
        if z<1e-5*nE: break
    return total
@nb.njit(cache=True)
def relax(X,T,Ue,cnt,it,lam):
    n=len(X); fix=np.zeros(n,nb.boolean); 
    for e in range(len(Ue)):
        if cnt[e]==1: fix[Ue[e,0]]=True; fix[Ue[e,1]]=True
    for r in range(it):
        N=vnormals(X,T); S=np.zeros_like(X); w=np.zeros(n)
        for e in range(len(Ue)):
            a,b=Ue[e]; S[a]+=X[b]; S[b]+=X[a]; w[a]+=1; w[b]+=1
        for i in range(n):
            if fix[i]: continue
            d=S[i]/w[i]-X[i]; X[i]+=lam*(d-(d*N[i]).sum()*N[i])
def tritab(E,cnt,o,first,m):
    tri=np.full((len(cnt),2),-1,np.int32); tri[:,0]=o[first]%m; k=cnt==2; tri[k,1]=o[first[k]+1]%m; return tri
def stats(X,T,tag):
    E,Ue,cnt,o,f=edge_table(T,len(X)); L=np.linalg.norm(X[Ue[:,0]]-X[Ue[:,1]],axis=1); log(tag,'tris',len(T),'edges pct 1/5/50/95/99/100',np.percentile(L,[1,5,50,95,99,100]).round(3),'mean',L.mean().round(3),'use',np.bincount(cnt)); return E,Ue,cnt,o,f,L
def run(X,T,size,verbose=True):
    box=np.array([579.,579.,381.]); T=T.astype(np.int32); lim=1.33*size; N=vnormals(X,T)
    for ps in range(8):
        E,Ue,cnt,o,f,L=stats(X,T,'pass %d'%ps); lm=max(lim,L.max()/2+1e-9) if ps<3 else lim; mk=L>lm
        if not mk.any() : 
            if lm<=lim: break
        nid=np.full(len(Ue),-1,np.int32); k=int(mk.sum()); nid[mk]=len(X)+np.arange(k); A=np.empty((k,3)); B=np.empty((k,3)); midpoints(X,N,Ue[mk],cnt[mk]==1,box,A,B); X=np.vstack([X,A]); N=np.vstack([N,B]); M=nid[E]; q=(M>=0).sum(1); out=np.empty((len(T)+int(q.sum()),3),np.int32); del E,o,f,nid,L; c=retri(X,T,M,out); assert c==len(out); T=out; del M
        if k<.002*len(Ue) and lm<=lim: pass
        E,Ue,cnt,o,f=edge_table(T,len(X)); tri=tritab(E,cnt,o,f,len(T)); val=np.bincount(T.ravel(),minlength=len(X)).astype(np.int32); z=flips(X,T,E,Ue,cnt,tri,4,val); log('  split',k,'flips',z)
    del E
    for r in range(4):
        E,Ue,cnt,o,f=edge_table(T,len(X)); relax(X,T,Ue,cnt,4,.5); tri=tritab(E,cnt,o,f,len(T)); val=np.bincount(T.ravel(),minlength=len(X)).astype(np.int32); z=flips(X,T,E,Ue,cnt,tri,3,val); log('relax',r,'flips',z)
    stats(X,T,'final'); return X,T
if __name__=='__main__':
    d=np.load(sys.argv[1]); X,T=d['X'],d['T']
    if len(sys.argv)>4:        # trial on a block
        C=X[T].mean(1); w=(C>200).all(1)&(C<300).all(1); u,i=np.unique(T[w],return_inverse=True); X,T=X[u],i.reshape(-1,3)
    X,T=run(X.copy(),T.copy(),float(sys.argv[3])); q=X[T[::max(1,len(T)//2000000)]]; a=np.linalg.norm(q-np.roll(q,-1,1),axis=2); A=np.linalg.norm(np.cross(q[:,1]-q[:,0],q[:,2]-q[:,0]),axis=1)/2; Q=4*np.sqrt(3)*A/(a**2).sum(1); log('quality pct 0/.1/1/50',np.percentile(Q,[0,.1,1,50]).round(3)); np.savez(sys.argv[2],X=X,T=T)
