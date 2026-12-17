import sys; PRE=sys.argv[1]; sys.argv=['x',PRE]; src=open('clean.py').read(); a=src.index("for r in range(8):"); exec(src[:a].replace("_closed.npz","_final.npz")); d=np.load(PRE+'_final.npz')
def rep(X,T):
    h,e=edges(T); u,c=np.unique(e,axis=0,return_counts=True); L=np.linalg.norm(X[u[:,0]]-X[u[:,1]],axis=1); q=qual(X[T]); print('edges <.05,<.15,<.28',[(L<v).sum() for v in (.05,.15,.28)],'q<.1',(q<.1).sum(),'q<.3',(q<.3).sum(),'use',np.bincount(c),len(T)); return u,c,L,q
u,c,L,q=rep(X,T)
# relaxed: flat or tiny triangles do not veto
src2=src[:a]; s0=src2.index('def collapse'); s1=src2.index('def flip'); exec(src2[s0:s1].replace("ok=((n0*n1).sum(1)>.5)|(A0<1e-4)","ok=((n0*n1).sum(1)>.0)|(A0<.02)").replace("(A1<1e-7).any()","(qual(Q)<.02).any()").replace("def collapse","def collapse2"))
for r in range(6): X,T,c1,t=collapse2(X,T,.2); T,z=flip(X,T); print(c1,t,z)
# skinny triangles: collapse their shortest edge
for r in range(6):
    q=qual(X[T]); bad=q<.22
    if not bad.any(): break
    e_=[]; 
    n=len(X); lim=.75
    p=X[T[bad]]; l=np.stack([np.linalg.norm(p[:,0]-p[:,1],axis=1),np.linalg.norm(p[:,1]-p[:,2],axis=1),np.linalg.norm(p[:,2]-p[:,0],axis=1)],1); m=l.argmin(1); TT=T[bad]; pr=np.sort(np.stack([TT[np.arange(len(TT)),m],TT[np.arange(len(TT)),(m+1)%3]],1),1)
    key=set(map(tuple,pr.tolist())); break
u,c,L,q=rep(X,T); i=np.where(L<.15)[0]; print([(round(L[k],3),X[u[k,0]].round(2).tolist(),int(c[k])) for k in i[:15]]); print([(round(q[k],3),X[T[k]].mean(0).round(1).tolist()) for k in np.argsort(q)[:12]])
T,comp=orient(X,T)
np.savez(PRE+'_final2.npz',X=X,T=T,comp=comp)
