"""round knife-edge crotches and folds: python folds.py IN.npz OUT.npz"""
import sys; inp,out=sys.argv[1:3]; src2=open('clean.py').read(); src2=src2[:src2.index("for r in range(8):")].replace("np.load(pre+'_closed.npz')","np.load(inp)"); exec(src2)
c2=open('clean2.py').read(); exec(c2[c2.index("def rep"):c2.index("u,c,L,q=rep")]); s0=src2.index('def collapse'); s1=src2.index('def flip')
def turn(X,T):
    n=len(X); h,e=edges(T); m=len(T); key=e[:,0]*n+e[:,1]; o=np.argsort(key,kind='stable'); k=key[o]; i=np.where(k[:-1]==k[1:])[0]; N,_=nrm(X[T]); t1,t2=o[i]%m,o[i+1]%m; c=np.clip((N[t1]*N[t2]).sum(1),-1,1); w=T[t2].sum(1)-e[o[i+1]].sum(1); s=((X[w]-X[e[o[i],0]])*N[t1]).sum(1); return e[o[i]],np.degrees(np.arccos(c)),s
def lsmooth(X,T,seed,ring,it,lam=.5):
    n=len(X); mk=np.zeros(n,bool); mk[seed]=True
    for r in range(ring): mk[T[mk[T].any(1)]]=True
    h,e=edges(T); u,c=np.unique(e,axis=0,return_counts=True); bd=np.zeros(n,bool); bd[u[c==1].ravel()]=True; mk&=~bd; uu=u[mk[u].any(1)]
    for r in range(it):
        S=np.zeros((n,3)); w=np.zeros(n); np.add.at(S,uu[:,0],X[uu[:,1]]); np.add.at(S,uu[:,1],X[uu[:,0]]); np.add.at(w,uu[:,0],1); np.add.at(w,uu[:,1],1); X[mk]=(1-lam)*X[mk]+lam*S[mk]/w[mk,None]
    return mk.sum()
exec(src2[s0:s1].replace("ok=((n0*n1).sum(1)>.5)|(A0<1e-4)","ok=((n0*n1).sum(1)>.0)|(A0<.02)").replace("(A1<1e-7).any()","(qual(Q)<.02).any()").replace("def collapse","def collapse3").replace("(bd[a] and bd[b] and not be)","(bd[a] and bd[b])"))
collapse2=collapse3
X=X.copy(); e,a,s=turn(X,T); print('start: turns >90,>120,>150:',[(a>v).sum() for v in (90,120,150)],'of >120, outward ridge (fluid side sharp)',((a>120)&(s<0)).sum(),'valley (tissue side sharp)',((a>120)&(s>0)).sum())
LIM=float(sys.argv[3]) if len(sys.argv)>3 else 100
XF,TF=X,T; LIM=float(sys.argv[3]) if len(sys.argv)>3 else 100
h_,e_=edges(T); L_=np.linalg.norm(X[h_[:,0]]-X[h_[:,1]],axis=1).reshape(3,-1); mk=np.zeros(len(X),bool); mk[e[a>LIM*.9]]=True; mk[T[(qual(X[T])<.25)|(L_.min(0)<.16)]]=True
for r in range(10): mk[T[mk[T].any(1)]]=True
sel=mk[T].all(1); keepT=T[~sel]; print('patch',sel.sum(),'triangles',flush=True); X,T=compact(X,T[sel])
for it in range(40):
    e,a,s=turn(X,T); b=a>LIM
    if not b.any(): break
    mv=lsmooth(X,T,np.unique(e[b]),1 if it<12 else 2,3); X,T,c1,t=collapse2(X,T,.3); T,z=flip(X,T)
    if it%4==0: print(it,'edges',b.sum(),'moved',mv,'collapsed',c1,'flips',z)
for it in range(10):
    q=qual(X[T]); bad=q<.2
    if not bad.any(): break
    lsmooth(X,T,np.unique(T[bad]),1,3); X,T,c1,t=collapse2(X,T,.25); T,z=flip(X,T)
from scipy.spatial import cKDTree
X0,T0=compact(XF,keepT); h,e=edges(T); u,c=np.unique(e,axis=0,return_counts=True); bv=np.unique(u[c==1]); d_,j_=cKDTree(X0).query(X[bv]); id_=len(X0)+np.arange(len(X)); ok=d_<1e-9; id_[bv[ok]]=j_[ok]; X=np.vstack([X0,X]); T=np.vstack([T0,id_[T]]); X,T=compact(X,T)
e,a,s=turn(X,T); rep(X,T); print('end: turns >90,>120,>150',[(a>v).sum() for v in (90,120,150)],'max',a.max().round()); T,comp=orient(X,T)
h=np.vstack([T[:,[0,1]],T[:,[1,2]],T[:,[2,0]]]); 
for k in range(comp.max()+1):
    Q=X[T[comp==k]]; c=Q.reshape(-1,3).mean(0); v=np.einsum('ij,ij->i',Q[:,0]-c,np.cross(Q[:,1]-c,Q[:,2]-c)).sum()/6
    if v<0: T[comp==k]=T[comp==k][:,::-1]
    print('piece',k,(comp==k).sum(),'signed volume (open ends ignored)',v.round())
np.savez(out,X=X,T=T,comp=comp)
