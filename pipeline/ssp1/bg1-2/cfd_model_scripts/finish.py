"""close the last gaps, remove tiny edges, orient: python finish.py ../build/t6  -> _final.npz"""
import sys,numpy as np,networkx as nx; from collections import defaultdict; from scipy.spatial import cKDTree; import scipy.sparse as sp; from scipy.sparse.csgraph import connected_components,breadth_first_order
pre=sys.argv[1]; d=np.load(pre+'_weld.npz'); X,T=d['X'].copy(),d['T'].astype(np.int64); BOX=np.array([579,579,381.])
T=T[(T[:,0]!=T[:,1])&(T[:,1]!=T[:,2])&(T[:,0]!=T[:,2])]; T=T[np.unique(np.sort(T,1),axis=0,return_index=True)[1]]
def edges(T): h=np.vstack([T[:,[0,1]],T[:,[1,2]],T[:,[2,0]]]); return h,np.sort(h,1)
def openedges(T):
    h,s=edges(T); u,i,c=np.unique(s,axis=0,return_index=True,return_counts=True); return h[i[c==1]],i[c==1]%len(T),np.bincount(c)
def onbox(P): return (np.minimum(abs(P),abs(P-BOX))<1e-3)
def off(T):
    b,t,c=openedges(T); m=(onbox(X[b[:,0]])&onbox(X[b[:,1]])).any(1); return b[~m],t[~m],c
b,t,c=off(T); g=nx.Graph(); [g.add_edge(int(u),int(v),t=int(k)) for (u,v),k in zip(b,t)]
kill=[];new=[]
for comp in list(nx.connected_components(g)):
    S=g.subgraph(comp).copy()
    if max(k for _,k in S.degree())<3: continue
    done=0
    for u,v in list(S.edges):
        tt=S[u][v]['t']; H=S.copy(); H.remove_edge(u,v)
        try: p=nx.shortest_path(H,u,v)
        except nx.NetworkXNoPath: continue
        L0=np.linalg.norm(X[u]-X[v]); Lp=sum(np.linalg.norm(X[a]-X[b_]) for a,b_ in zip(p,p[1:]))
        if len(p)>6 or len(p)<3 or Lp>1.35*L0 or any(S.degree(x)!=2 for x in p[1:-1]): continue
        w=[x for x in T[tt] if x not in (u,v)][0]; kill.append(tt); new+=[[p[k],p[k+1],w] for k in range(len(p)-1)]; done+=1
    print('split rows at',X[list(comp)].mean(0).round(1),done)
T=np.vstack([np.delete(T,kill,0),np.array(new,int).reshape(-1,3)])
b,t,c=off(T); g=nx.Graph(b.tolist()); loops=[]
for comp in nx.connected_components(g):
    S=g.subgraph(comp)
    if any(k!=2 for _,k in S.degree()): print('odd loop',len(comp),X[list(comp)].mean(0).round(1)); continue
    loops.append([a for a,_ in nx.find_cycle(S)])
print('loops to bridge',len(loops))
def zipper(a,b_):
    A,B=X[a],X[b_]; D=np.linalg.norm(A[:,None]-B[None],axis=2); i0,j0=np.unravel_index(D.argmin(),D.shape); a=np.roll(a,-i0);b_=np.roll(b_,-j0); A,B=X[a],X[b_]
    na=np.cross(A-A.mean(0),np.roll(A,-1,0)-A.mean(0)).sum(0); nb_=np.cross(B-B.mean(0),np.roll(B,-1,0)-B.mean(0)).sum(0)
    if na@nb_<0: b_=np.r_[b_[0],b_[1:][::-1]]; B=X[b_]
    sa=np.r_[0,np.cumsum(np.linalg.norm(np.diff(np.vstack([A,A[:1]]),axis=0),axis=1))]; sb=np.r_[0,np.cumsum(np.linalg.norm(np.diff(np.vstack([B,B[:1]]),axis=0),axis=1))]; sa/=sa[-1]; sb/=sb[-1]; i=j=0; out=[]
    while i<len(a) or j<len(b_):
        if j>=len(b_) or (i<len(a) and np.linalg.norm(X[a[(i+1)%len(a)]]-X[b_[j%len(b_)]])-9*(sb[j]-sa[i+1])*0<=np.linalg.norm(X[a[i%len(a)]]-X[b_[(j+1)%len(b_)]]) and sa[i+1]<sb[min(j+1,len(b_))]+.12) : out.append([a[i%len(a)],a[(i+1)%len(a)],b_[j%len(b_)]]); i+=1
        else: out.append([a[i%len(a)],b_[(j+1)%len(b_)],b_[j%len(b_)]]); j+=1
    return out
C=[X[l].mean(0) for l in loops]; per=[np.linalg.norm(X[l]-np.roll(X[l],1,0),axis=1).sum() for l in loops]; left=set(range(len(loops))); add=[]
import itertools
def gap(i,j): return cKDTree(X[loops[i]]).query(X[loops[j]])[0]
for i,j in sorted(((i,j) for i,j in itertools.combinations(range(len(loops)),2) if np.linalg.norm(C[i]-C[j])<9),key=lambda p:gap(*p).max()):
    if i in left and j in left and gap(i,j).max()>.2:
        left-={i,j}; m=int(gap(i,j).mean()//1.5); a=np.array(loops[i]); b1=np.array(loops[j])
        if m:     # long band: rows between the two rings
            if len(a)<len(b1): a,b1=b1,a
            q=zipper(a,b1); pr={}
            for tr_ in q:
                for x in tr_:
                    for y in tr_:
                        if x in set(a.tolist()) and y in set(b1.tolist()): pr.setdefault(int(x),[]).append(X[y])
            prev=a
            for r in range(1,m+1):
                P=np.array([(1-r/(m+1))*X[x]+r/(m+1)*np.mean(pr[int(x)],0) for x in a]); ids=np.arange(len(X),len(X)+len(P)); X=np.vstack([X,P]); add+=zipper(prev,ids); prev=ids
            a=prev
        z=zipper(a,b1); add+=z; print('bridged',len(loops[i]),len(loops[j]),C[i].round(1),'gap max',gap(i,j).max().round(2),'rows',m); continue
    if False: z=zipper(np.array(loops[i]),np.array(loops[j])); add+=z; print('bridged',len(loops[i]),len(loops[j]),C[i].round(1),'gap max',gap(i,j).max().round(2))
print('loops left',[ (len(loops[i]),C[i].round(1)) for i in left])
if add: T=np.vstack([T,np.array(add,int)])
print('edge use after closing',openedges(T)[2],'off-box open',len(off(T)[0]))
np.savez(pre+'_closed.npz',X=X,T=T)
