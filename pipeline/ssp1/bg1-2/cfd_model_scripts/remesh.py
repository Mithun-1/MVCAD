"""even out the triangles where the mesh was moved: python remesh.py IN.npz OUT.npz"""
import sys,numpy as np; inp,out=sys.argv[1:3]; s=open('folds.py').read(); src2=open('clean.py').read(); src2=src2[:src2.index("for r in range(8):")].replace("np.load(pre+'_closed.npz')","np.load(inp)"); sys.argv=['x','']; exec(src2); from scipy.spatial import cKDTree
exec(s[s.index("def turn"):s.index("def lsmooth")]); s0=src2.index('def collapse'); s1=src2.index('def flip'); c2=open('clean2.py').read(); exec(c2[c2.index("def rep"):c2.index("u,c,L,q=rep")])
exec(src2[s0:s1].replace("ok=((n0*n1).sum(1)>.5)|(A0<1e-4)","ok=((n0*n1).sum(1)>.3)|(A0<.02)").replace("(A1<1e-7).any()","(qual(Q)<.05).any()").replace("def collapse","def collapse3").replace("(bd[a] and bd[b] and not be)","(bd[a] and bd[b])").replace(".max()>3.6",".max()>2.6"))
sys.path.insert(0,'../verify_cfd'); from selfint import find_intersections
def split(X,T,lim):
    h,e=edges(T); m=len(T); u,inv,c=np.unique(e,axis=0,return_inverse=True,return_counts=True); inv=inv.ravel(); L=np.linalg.norm(X[u[:,0]]-X[u[:,1]],axis=1); mk=(L>lim)&(c==2); nid=np.full(len(u),-1); nid[mk]=len(X)+np.arange(mk.sum()); X=np.vstack([X,(X[u[mk,0]]+X[u[mk,1]])/2])
    M=nid[inv].reshape(3,m).T; n=(M>=0).sum(1); O=[T[n==0]]
    for k in range(3):
        a,b,c_=T[:,k],T[:,(k+1)%3],T[:,(k+2)%3]; ab,bc,ca=M[:,k],M[:,(k+1)%3],M[:,(k+2)%3]
        w=(n==1)&(ab>=0); O+=[np.c_[a,ab,c_][w],np.c_[ab,b,c_][w]]
        w=(n==2)&(ca<0); O+=[np.c_[ab,b,bc][w],np.c_[a,ab,bc][w],np.c_[a,bc,c_][w]]
    w=n==3; a,b,c_=T.T; ab,bc,ca=M.T; O+=[np.c_[a,ab,ca][w],np.c_[ab,b,bc][w],np.c_[ca,bc,c_][w],np.c_[ab,bc,ca][w]]
    return X,np.vstack(O),mk.sum()
def tang(X,T,mk,it,lam=.4,nf=0.):
    n=len(X); h,e=edges(T); u,c=np.unique(e,axis=0,return_counts=True); bd=np.zeros(n,bool); bd[u[c==1].ravel()]=True; mk=mk&~bd; uu=u[mk[u].any(1)]; w=np.zeros(n); np.add.at(w,uu[:,0],1); np.add.at(w,uu[:,1],1)
    for r in range(it):
        S=np.zeros((n,3)); np.add.at(S,uu[:,0],X[uu[:,1]]); np.add.at(S,uu[:,1],X[uu[:,0]]); D=S[mk]/w[mk,None]-X[mk]; N=np.zeros((n,3)); cr=np.cross(X[T[:,1]]-X[T[:,0]],X[T[:,2]]-X[T[:,0]])
        for k in range(3): np.add.at(N,T[:,k],cr)
        N=N[mk]; N/=np.maximum(np.linalg.norm(N,axis=1,keepdims=True),1e-12); D-=(1-nf)*(D*N).sum(1)[:,None]*N; X[mk]+=lam*D
d=np.load(inp); X=d['X'].copy(); T=d['T'].copy(); M=d['moved']; e,a,_=turn(X,T); print('turns >60,>90,>120',[(a>v).sum() for v in (60,90,120)],flush=True)
for r in range(3): M[T[M[T].any(1)]]=True
XF=X; sel=M[T].any(1); keepT=T[~sel]; MX=cKDTree(X[M]); X,T=compact(X,T[sel]); print('patch',len(T),flush=True)
for it in range(5):
    X,T,ns=split(X,T,2.1-.1*it); T,z=flip(X,T); mk=MX.query(X)[0]<1.2; tang(X,T,mk,4,nf=.25 if it<2 else .0); X,T,c1,t=collapse3(X,T,.5); T,z2=flip(X,T); tang(X,T,mk[:0] if 0 else MX.query(X)[0]<1.2,3); print(it,'split',ns,'flips',z,z2,'collapsed',c1,'of',t,'tris',len(T),flush=True)
for it in range(14):
    e,a,_=turn(X,T); q=qual(X[T]); b=a>(55 if it<9 else 65); bad=q<.25
    if not (b.any() or bad.any()): break
    mk=np.zeros(len(X),bool); mk[e[b]]=True; mk[T[bad]]=True; 
    for r in range(1 if it<6 else 2): mk[T[mk[T].any(1)]]=True
    tang(X,T,mk,3,lam=.5,nf=1.); X,T,c1,t=collapse3(X,T,.4); T,z=flip(X,T)
    if it%3==0: print('smooth',it,'sharp edges',b.sum(),'thin',bad.sum(),flush=True)
X0,T0=compact(XF,keepT); h,e=edges(T); u,c=np.unique(e,axis=0,return_counts=True); bv=np.unique(u[c==1]); d_,j_=cKDTree(X0).query(X[bv]); id_=len(X0)+np.arange(len(X)); ok=d_<1e-9; id_[bv[ok]]=j_[ok]; X=np.vstack([X0,X]); T=np.vstack([T0,id_[T]]); X,T=compact(X,T)
e,a,_=turn(X,T); rep(X,T); print('turns >60,>90,>120',[(a>v).sum() for v in (60,90,120)],'max',a.max().round()); T,comp=orient(X,T)
for k in range(comp.max()+1):
    w=comp==k; Q=X[T[w]]; c=Q.reshape(-1,3).mean(0)
    if np.einsum('ij,ij->i',Q[:,0]-c,np.cross(Q[:,1]-c,Q[:,2]-c)).sum()<0: T[w]=T[w][:,::-1]
P,_,_=find_intersections(X,T.astype(np.int64)); mid=X[T[P]].mean((1,2)) if len(P) else np.zeros((0,3)); print('self-intersecting pairs',len(P)); np.savez(out,X=X,T=T,comp=comp,bad=mid)
