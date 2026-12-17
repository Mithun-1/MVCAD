"""collapse tiny edges, flip caps, orient outward: python clean.py ../build/t6 -> _final.npz"""
import sys,numpy as np; import scipy.sparse as sp; from scipy.sparse.csgraph import connected_components
pre=sys.argv[1]; d=np.load(pre+'_closed.npz'); X,T=d['X'].copy(),d['T'].copy(); BOX=np.array([579,579,381.])
def edges(T): h=np.vstack([T[:,[0,1]],T[:,[1,2]],T[:,[2,0]]]); return h,np.sort(h,1)
def compact(X,T): u,i=np.unique(T,return_inverse=True); return X[u],i.reshape(-1,3)
def csr(T,n): o=np.argsort(T.ravel(),kind='stable'); s=np.searchsorted(T.ravel()[o],np.arange(n+1)); return s,o//3
def nrm(p): c=np.cross(p[:,1]-p[:,0],p[:,2]-p[:,0]); return c/np.maximum(np.linalg.norm(c,axis=1,keepdims=True),1e-30),np.linalg.norm(c,axis=1)/2
def qual(p): a=np.linalg.norm(p-np.roll(p,-1,1),axis=2); return 4*np.sqrt(3)*nrm(p)[1]/np.maximum((a**2).sum(1),1e-30)
def collapse(X,T,lim):
    X,T=compact(X,T); n=len(X); s,st=csr(T,n); h,e=edges(T); u,c=np.unique(e,axis=0,return_counts=True); L=np.linalg.norm(X[u[:,0]]-X[u[:,1]],axis=1); bd=np.zeros(n,bool); bd[u[c==1].ravel()]=True
    I=np.where(L<lim)[0]; I=I[np.argsort(L[I])]; lock=np.zeros(n,bool); dead=np.zeros(len(T),bool); cnt=0
    isb=set(map(tuple,u[c==1].tolist()))
    for k in I:
        a,b=u[k]
        if lock[a] or lock[b]: continue
        ta,tb=st[s[a]:s[a+1]],st[s[b]:s[b+1]]; com=np.intersect1d(ta,tb); Na=np.unique(T[ta]); Nb=np.unique(T[tb]); shared=np.setdiff1d(np.intersect1d(Na,Nb),[a,b]); be=(a,b) in isb
        if len(shared)!=len(com) or len(com)!=(1 if be else 2) or (bd[a] and bd[b] and not be): continue
        if bd[a] and not bd[b]: q=X[a]
        elif bd[b] and not bd[a]: q=X[b]
        else: q=(X[a]+X[b])/2
        oth=np.setdiff1d(np.r_[ta,tb],com); P=X[T[oth]]; n0,A0=nrm(P); Q=P.copy(); Q[(T[oth]==a)|(T[oth]==b)]=q; n1,A1=nrm(Q)
        ok=((n0*n1).sum(1)>.5)|(A0<1e-4); 
        if not ok.all() or np.linalg.norm(Q-np.roll(Q,-1,1),axis=2).max()>3.6 or (A1<1e-7).any(): continue
        X[a]=q; T[oth]=np.where(T[oth]==b,a,T[oth]); dead[com]=True; cnt+=1; lock[Na]=lock[Nb]=True; lock[[a,b]]=True
    return (*compact(X,T[~dead]),cnt,len(I))
def flip(X,T):
    n=len(X); h,e=edges(T); key=e[:,0]*n+e[:,1]; o=np.argsort(key); k=key[o]; i=np.where(k[:-1]==k[1:])[0]; e1,e2=o[i],o[i+1]; m=len(T); t1,t2=e1%m,e2%m; a,b=e[e1,0],e[e1,1]; c=T[t1].sum(1)-a-b; dd=T[t2].sum(1)-a-b
    q0=np.minimum(qual(X[T[t1]]),qual(X[T[t2]])); p1=X[np.c_[a,dd,c]]; p2=X[np.c_[dd,b,c]]; q1=np.minimum(qual(p1),qual(p2)); n1,n2=nrm(p1)[0],nrm(p2)[0]
    o1=X[T[t1]]; m1=nrm(X[np.c_[a,b,c]])[0]; m2=nrm(X[np.c_[b,a,dd]])[0]    # consistent pair around the old edge
    ok=(q0<.45)&(q1>q0*1.25+.01)&(((n1*n2).sum(1))>np.minimum((m1*m2).sum(1),.9)-.15)&(c!=dd)
    ne=set((np.minimum(x,y)*n+np.maximum(x,y)) for x,y in zip(c[ok],dd[ok])); ex=np.isin(np.minimum(c,dd)*n+np.maximum(c,dd),key); ok&=~ex
    J=np.where(ok)[0]; J=J[np.argsort(q0[J]-q1[J])]; used=np.zeros(m,bool); z=0; nk=set()
    for j in J:
        kk=(min(c[j],dd[j]),max(c[j],dd[j]))
        if used[t1[j]] or used[t2[j]] or kk in nk: continue
        nk.add(kk); used[[t1[j],t2[j]]]=True; tri=T[t1[j]].tolist(); r=tri.index(a[j]); fw=tri[(r+1)%3]==b[j]
        A,B,C,D=a[j],b[j],c[j],dd[j]
        if fw: T[t1[j]]=[A,D,C]; T[t2[j]]=[D,B,C]
        else: T[t1[j]]=[D,A,C]; T[t2[j]]=[B,D,C]
        z+=1
    return T,z
def orient(X,T):
    n=len(X); h,e=edges(T); m=len(T); key=e[:,0]*n+e[:,1]; o=np.argsort(key,kind='stable'); k=key[o]; i=np.where(k[:-1]==k[1:])[0]; t1,t2=o[i]%m,o[i+1]%m; same=(h[o[i],0]==h[o[i+1],0])
    # two-colouring: node pairs (t,0),(t,1)
    r=np.r_[t1,t1+m]; c=np.r_[np.where(same,t2+m,t2),np.where(same,t2,t2+m)]; _,lab=connected_components(sp.coo_matrix((np.ones(len(r)),(r,c)),shape=(2*m,2*m)),directed=False); assert (lab[:m]!=lab[m:]).all(),'not orientable'
    fl=lab[:m]>lab[m:]; T=T.copy(); T[fl]=T[fl][:,::-1]; _,comp=connected_components(sp.coo_matrix((np.ones(len(t1)),(t1,t2)),shape=(m,m)),directed=False)
    return T,comp
for r in range(8):
    X,T,c,t=collapse(X,T,.28); T,z=flip(X,T); print('collapsed',c,'of',t,'flipped',z,'tris',len(T))
    if c<20: break
for r in range(4): T,z=flip(X,T)
T,comp=orient(X,T)
h,e=edges(T); u,i,c=np.unique(e,axis=0,return_index=True,return_counts=True); b=h[i[c==1]]
for k in range(comp.max()+1):      # outward: signed volume closed over the flat openings (centroid fan)
    s=comp==k; Y=X-X[T[s]].reshape(-1,3).mean(0); vol=np.einsum('ij,ij->i',Y[T[s][:,0]],np.cross(Y[T[s][:,1]],Y[T[s][:,2]])).sum()/6; inb=np.isin(b[:,0],T[s]); bb=b[inb]
    g=connected_components(sp.coo_matrix((np.ones(len(bb)),(bb[:,0],bb[:,1])),shape=(len(X),len(X))),directed=False)[1]
    for l in np.unique(g[bb[:,0]]): q=bb[g[bb[:,0]]==l]; cen=Y[q[:,0]].mean(0); vol+=np.einsum('ij,ij->i',np.cross(Y[q[:,1]],Y[q[:,0]]),np.broadcast_to(cen,(len(q),3))).sum()/6
    if vol<0: T[s]=T[s][:,::-1]
    print('piece',k,'triangles',s.sum(),'volume um3',abs(vol).round())
L=np.linalg.norm(X[u[:,0]]-X[u[:,1]],axis=1); q=qual(X[T]); print('nodes',len(X),'tris',len(T),'edge use',np.bincount(c),'edge pct 0/1/50/99/100',np.percentile(L,[0,1,50,99,100]).round(3),'mean',L.mean().round(3),'quality pct 0/.1/1/50',np.percentile(q,[0,.1,1,50]).round(3),'q<.1',(q<.1).sum())
np.savez(pre+'_final.npz',X=X,T=T,comp=comp)
