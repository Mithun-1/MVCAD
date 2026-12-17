"""cut out the last pinched spots and refill: python pocket.py IN OUT"""
import sys,numpy as np,networkx as nx; a_,b_=sys.argv[1:3]
sys.argv=['x','']; s=open('folds.py').read(); src2=open('clean.py').read(); src2=src2[:src2.index("for r in range(8):")].replace("np.load(pre+'_closed.npz')","np.load(a_)"); exec(src2); exec(s[s.index("def turn"):s.index("def lsmooth")]); exec(s[s.index("def lsmooth"):s.index("exec(src2[s0")])
def euler(X,T): h,e=edges(T); return len(np.unique(T))-len(np.unique(e,axis=0))+len(T)
print('euler',euler(X,T)); e,a,_=turn(X,T); q=qual(X[T]); seed=np.unique(np.r_[e[a>115].ravel(),T[q<.12].ravel()]); P=X[seed]; G=nx.Graph(); G.add_nodes_from(range(len(seed)))
for i in range(len(seed)):
    for j in np.where(np.linalg.norm(P-P[i],axis=1)<3)[0]: G.add_edge(i,int(j))
for C in list(nx.connected_components(G)):
    I=seed[list(C)]; c=X[I].mean(0); near=np.linalg.norm(X-c,axis=1)<15; print('spot',c.round(1),'verts',len(I),'max turn',a[np.isin(e,I).any(1)].max().round())
    for ring in range(1,9):
        mk=np.zeros(len(X),bool); mk[I]=True
        for r in range(ring-1): mk[T[mk[T].any(1)]]=True
        sel=mk[T].any(1); sub=T[sel]; h,es=edges(sub); u,i,n=np.unique(es,axis=0,return_index=True,return_counts=True); bd=h[i[n==1]]; g=nx.Graph(bd.tolist()); chi=len(np.unique(sub))-len(u)+len(sub)
        loops=list(nx.connected_components(g)); simple=all(k==2 for _,k in g.degree()); print('  ring',ring,'tris',sel.sum(),'loops',[len(l) for l in loops],'chi',chi,'simple',simple)
    ring=3; mk=np.zeros(len(X),bool); mk[I]=True
    for r in range(ring-1): mk[T[mk[T].any(1)]]=True
    sel=mk[T].any(1); N,_=nrm(X[T[sel]]); Cn=X[T[sel]].mean(1); print('normals point away from the neck axis' if ((Cn-c)*N).sum(1).mean()>0 else 'normals point to the axis (needle-thin hole)', ((Cn-c)*N).sum(1).mean().round(2))
    h,es=edges(T[sel]); u,i,n=np.unique(es,axis=0,return_index=True,return_counts=True); bd=h[i[n==1]]; nxt=dict(zip(bd[:,0].tolist(),bd[:,1].tolist())); T=T[~sel]; add=[]; left=set(nxt)
    while left:
        l=[left.pop()]
        while nxt[l[-1]]!=l[0]: l.append(nxt[l[-1]]); left.discard(l[-1])
        k=len(l); cen=X[l].mean(0); D=np.linalg.norm(X[l]-cen,axis=1).mean(); print('   cap',k,'verts, radius',D.round(2)); nr=max(1,int(round(D/.6))-1); prev=l
        for r in range(1,nr+1):
            f=1-r/(nr+1); ids=list(range(len(X),len(X)+k)); X=np.vstack([X,cen+f*(X[l]-cen)])
            for j in range(k): p,q_=prev[j],prev[(j+1)%k]; s_,t_=ids[j],ids[(j+1)%k]; add+=[[p,q_,t_],[p,t_,s_]]
            prev=ids
        o=len(X); X=np.vstack([X,cen]); add+=[[prev[j],prev[(j+1)%k],o] for j in range(k)]
    T=np.vstack([T,np.array(add)]); lsmooth(X,T,np.unique(np.array(add)),2,12)
X,T=compact(X,T); print('euler',euler(X,T)); np.savez(b_,X=X,T=T)
