"""SSp1 copy of BG1-2 s3_graph.py. Topology clean-up: contract, de-duplicate, prune; assign exits to the faces.
Coordinates (s,r,c) = (y, 1000-z, x) voxel index. The top face s=0 lies above the pia, so nothing exits there."""
import numpy as np, pickle, itertools
from collections import defaultdict
import networkx as nx
from scipy import ndimage as ndi
from scipy.spatial import cKDTree
import os; O=os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','work')); SHAPE=np.array((1000,1000,1000))
def plen(P): return float(np.linalg.norm(np.diff(P,axis=0),axis=1).sum())
def resample(P,h=1.0,n=None):
    d=np.r_[0,np.cumsum(np.linalg.norm(np.diff(P,axis=0),axis=1))]; n=n or max(2,int(round(d[-1]/h))+1); s=np.linspace(0,d[-1],n)
    return np.c_[tuple(np.interp(s,d,P[:,k]) for k in range(3))]
class Net:
    def __init__(s,nodes,edges):
        s.N={k:np.array(v,float) for k,v in nodes.items()}; s.E={i:[a,b,np.array(P,float)] for i,(a,b,P) in enumerate(edges)}; s.reindex()
    def reindex(s):
        s.adj=defaultdict(list)
        for e,(a,b,_) in s.E.items(): s.adj[a].append(e); s.adj[b].append(e)
        s.N={n:p for n,p in s.N.items() if s.adj.get(n)}
    def deg(s,n): return len(s.adj.get(n,()))
    def drop(s,es):
        for e in set(es): s.E.pop(e,None)
        s.reindex()
    def merge2(s):
        for n in list(s.N):
            if s.deg(n)!=2: continue
            e,f=s.adj[n]
            if e==f: continue
            a,b,P=s.E[e]; c,d,Q=s.E[f]
            if b!=n: a,b,P=b,a,P[::-1]
            if c!=n: c,d,Q=d,c,Q[::-1]
            s.E[e]=[a,d,np.vstack([P,Q[1:]])]; del s.E[f]
            s.adj[n]=[]; s.adj[d]=[e if x==f else x for x in s.adj[d]]
        s.reindex()
    def contract(s,e):
        a,b,P=s.E.pop(e); s.reindex()
        if a==b or a not in s.N or b not in s.N: return
        m=(s.N[a]*s.deg(a)+s.N[b]*s.deg(b))/(s.deg(a)+s.deg(b))
        for n in (a,b):
            for f in set(s.adj[n]):
                x,y,Q=s.E[f]; Q=Q.copy(); L=max(plen(Q),1e-6); d=np.r_[0,np.cumsum(np.linalg.norm(np.diff(Q,axis=0),axis=1))]
                w=min(L,max(4,2*np.linalg.norm(m-s.N[n])))
                if x==n: Q+=np.clip(1-d/w,0,1)[:,None]*(m-s.N[n])
                if y==n: Q+=np.clip(1-(L-d)/w,0,1)[:,None]*(m-s.N[n])
                s.E[f]=[a if x in(a,b) else x, a if y in(a,b) else y,Q]
        s.N[a]=m; s.reindex()

# --- SSp1: incremental adjacency updates (the BG1-2 versions rebuild all adjacency on every call, too slow for ~50k edges)
def _unlink(s,e):
    a,b,P=s.E.pop(e)
    for n in (a,b):
        L=s.adj.get(n)
        if L is not None:
            while e in L: L.remove(e)
    return a,b,P
def _tidy(s,ns):
    for n in set(ns):
        if not s.adj.get(n): s.adj.pop(n,None); s.N.pop(n,None)
def _drop(s,es):
    touched=[]
    for e in set(es):
        if e in s.E: a,b,_=_unlink(s,e); touched+=[a,b]
    _tidy(s,touched)
def _contract(s,e):
    a,b,P=_unlink(s,e)
    if a==b or a not in s.N or b not in s.N: _tidy(s,[a,b]); return
    if not s.adj.get(a) or not s.adj.get(b): _tidy(s,[a,b]); return
    m=(s.N[a]*s.deg(a)+s.N[b]*s.deg(b))/(s.deg(a)+s.deg(b))
    fs=set(s.adj[a])|set(s.adj[b])
    for n in (a,b):
        for f in set(s.adj[n]):
            x,y,Q=s.E[f]; Q=Q.copy(); L=max(plen(Q),1e-6); d=np.r_[0,np.cumsum(np.linalg.norm(np.diff(Q,axis=0),axis=1))]
            w=min(L,max(4,2*np.linalg.norm(m-s.N[n])))
            if x==n: Q+=np.clip(1-d/w,0,1)[:,None]*(m-s.N[n])
            if y==n: Q+=np.clip(1-(L-d)/w,0,1)[:,None]*(m-s.N[n])
            s.E[f]=[a if x in(a,b) else x, a if y in(a,b) else y,Q]
    s.adj[a]=[f for f in fs for k in (0,1) if s.E[f][k]==a]
    s.N[a]=m; s.N.pop(b,None); s.adj.pop(b,None)
    for f in fs:                                   # other ends: an edge between a and b's neighbour stays listed once per end
        for k in (0,1):
            x=s.E[f][k]
            if x!=a: s.adj[x]=[g for g in s.adj[x]]
    _tidy(s,[a])
Net.drop=_drop; Net.contract=_contract
def faces(p): z,y,x=p; return dict(z1=999-z,y0=y,y1=999-y,x0=x,x1=999-x)   # no z0: top face is above the pia
NORM=dict(z0=(-1,0,0),z1=(1,0,0),y0=(0,-1,0),y1=(0,1,0),x0=(0,0,-1),x1=(0,0,1))
def endtan(P,k=8): Q=P[:k+1]; t=Q[0]-Q[-1]; return t/max(np.linalg.norm(t),1e-6)
def exit_face(P,r,near=13,far=24):
    """P starts at the free end. Face the vessel leaves through, or None."""
    t=endtan(resample(P,1.0)); best=None
    for f,d in faces(P[0]).items():
        c=float(np.dot(t,NORM[f])); dd=d-r*(1-abs(c))
        s=None
        if d<=near and c>-0.35: s=d-6*c
        elif dd<=far and c>0.45: s=d-6*c
        if s is not None and (best is None or s<best[0]): best=(s,f)
    return best and best[1]
def simplify(G,edt,log=print):
    R=lambda p:float(edt[tuple(np.clip(np.round(p).astype(int),0,SHAPE-1))])
    Re=lambda P:float(np.median([R(q) for q in P[::2]]))
    for rnd in range(12):
        n0=(len(G.N),len(G.E)); G.merge2()
        G.drop([e for e,(a,b,P) in G.E.items() if a==b and plen(P)<40])
        for e in sorted(G.E,key=lambda e:plen(G.E[e][2])):
            if e not in G.E: continue
            a,b,P=G.E[e]
            if a!=b and G.deg(a)>1 and G.deg(b)>1 and np.linalg.norm(G.N[a]-G.N[b])<max(3.0,.7*max(R(G.N[a]),R(G.N[b]))) and plen(P)<max(5.0,1.2*max(R(G.N[a]),R(G.N[b]))): G.contract(e)
        G.merge2(); pairs=defaultdict(list)
        for e,(a,b,P) in G.E.items(): pairs[(min(a,b),max(a,b))].append(e)
        kill=[]
        for k,es in pairs.items():
            for e,f in itertools.combinations(es,2):
                if e in kill or f in kill or k[0]==k[1]: continue
                P,Q=resample(G.E[e][2]),resample(G.E[f][2]); m=max(cKDTree(Q).query(P)[0].max(),cKDTree(P).query(Q)[0].max())
                if m<Re(P)+Re(Q)+2 or (plen(P)+plen(Q)<24): kill.append(e if plen(P)>plen(Q) else f)
        G.drop(kill); G.merge2()
        # small triangles
        H=nx.Graph((a,b,dict(e=e,L=plen(P))) for e,(a,b,P) in G.E.items() if a!=b); kill=set()
        for a,b in list(H.edges):
            for c in nx.common_neighbors(H,a,b):
                es=[H[a][b]['e'],H[b][c]['e'],H[a][c]['e']]; Ls=[H[a][b]['L'],H[b][c]['L'],H[a][c]['L']]
                if not kill&set(es) and sum(Ls)<max(24,6*max(R(G.N[a]),R(G.N[b]),R(G.N[c]))): kill.add(es[int(np.argmax(Ls))])
        G.drop(kill); G.merge2()
        # spurs
        kill=[]
        for e,(a,b,P) in G.E.items():
            for n,m in ((a,b),(b,a)):
                if G.deg(n)==1 and G.deg(m)>2 and plen(P)<1.4*R(G.N[m])+5:
                    Q=P if a==n else P[::-1]
                    if not(exit_face(Q,R(Q[len(Q)//2])) and plen(P)>R(G.N[m])+4): kill.append(e)
        G.drop(kill); G.merge2()
        if (len(G.N),len(G.E))==n0: break
    log('after simplification',len(G.N),len(G.E),round(sum(plen(P) for *_,P in G.E.values())/1000,1),'mm')
    return G
def prune(G,edt,log=print):
    R=lambda p:float(edt[tuple(np.clip(np.round(p).astype(int),0,SHAPE-1))])
    ex={}; cut=0.; cuts=[]
    while True:
        kill=[]; ex={}
        for n in G.N:
            if G.deg(n)!=1: continue
            e=G.adj[n][0]; a,b,P=G.E[e]; Q=P if a==n else P[::-1]; f=exit_face(Q,R(Q[len(Q)//2]))
            if f: ex[n]=f
            else: kill.append(e)
        if not kill: break
        for e in set(kill): cut+=plen(G.E[e][2]); cuts.append(G.E[e][2])
        G.drop(kill); G.merge2()
    log('dead-end vessels removed: %.1f mm in %d pieces'%(cut/1000,len(cuts)))
    H=nx.Graph((a,b) for a,b,_ in G.E.values()); small=[]
    for c in nx.connected_components(H):
        L=sum(plen(G.E[e][2]) for e in {e for n in c for e in G.adj[n]}); k=sum(n in ex for n in c)
        if k<2 or L<60: small+= [e for n in c for e in G.adj[n]]
    log('isolated bits removed',round(sum(plen(G.E[e][2]) for e in set(small))/1000,2),'mm'); G.drop(small); ex={n:f for n,f in ex.items() if n in G.N}
    return G,ex,cuts
if __name__=='__main__':
    from collections import Counter
    import sys,glob; a=sys.argv; files=a[a.index('--edits')+1].split(',') if '--edits' in a else sorted(glob.glob(O+r'\..\edits\*.json')); dst=a[a.index('--out')+1] if '--out' in a else O+r'\net.pkl'
    nodes,edges=pickle.load(open(a[a.index('--in')+1] if '--in' in a else O+r'\skel_raw.pkl','rb')); edt=np.load(O+r'\edt.npy',mmap_mode='r')
    G=Net(nodes,edges); G=simplify(G,edt)
    import glob,edits; G=edits.apply(G,files,edt); G=simplify(G,edt)
    if '--nobridge' not in a:  # join interior dead ends where the image supports it
        import bridge; G=bridge.bridge(G,edt); G=simplify(G,edt)
    G,ex,cuts=prune(G,edt)
    H=nx.Graph((a,b) for a,b,_ in G.E.values())
    print('nodes',len(G.N),'edges',len(G.E),'mm',round(sum(plen(P) for *_,P in G.E.values())/1000,1),'deg',Counter(G.deg(n) for n in G.N)); print('exits',Counter(ex.values()),'components',[len(c) for c in nx.connected_components(H)])
    print('short <6um',sum(plen(P)<6 for *_,P in G.E.values()))
    pickle.dump((G.N,G.E,ex,cuts),open(dst,'wb'))
