import sys; PRE=sys.argv[1]
src=open('clean2.py').read(); a=src.index("for r in range(6): X,T,c1"); exec(src[:a].replace("_final.npz')\ndef rep","_final.npz')\ndef rep").replace('exec(src[:a].replace("_closed.npz","_final.npz"))','exec(src[:a].replace("_closed.npz","_final2.npz"))'))
for it in range(10):
    q=qual(X[T]); h,e=edges(T); n=len(X); L=np.linalg.norm(X[h[:,0]]-X[h[:,1]],axis=1).reshape(3,-1); bad=(q<.2)|(L.min(0)<.12)
    if not bad.any(): break
    mk=np.zeros(n,bool); mk[T[bad]]=True
    for r in range(2): mk[T[mk[T].any(1)]]=True
    u,c=np.unique(e,axis=0,return_counts=True); bd=np.zeros(n,bool); bd[u[c==1].ravel()]=True; mk&=~bd; s=mk[u].any(1); uu=u[s]
    for r in range(4):
        S=np.zeros((n,3)); w=np.zeros(n); np.add.at(S,uu[:,0],X[uu[:,1]]); np.add.at(S,uu[:,1],X[uu[:,0]]); np.add.at(w,uu[:,0],1); np.add.at(w,uu[:,1],1); X[mk]=.5*X[mk]+.5*S[mk]/w[mk,None]
    X,T,c1,t=collapse2(X,T,.25); T,z=flip(X,T); print('bad',bad.sum(),'moved',mk.sum(),'collapsed',c1,t,'flip',z)
u,c,L,q=rep(X,T); T,comp=orient(X,T)
np.savez(PRE+'_final3.npz',X=X,T=T,comp=comp); k=np.argsort(q)[:8]; print([(round(q[i],3),X[T[i]].mean(0).round(1).tolist()) for i in k],'min edge',L.min())
