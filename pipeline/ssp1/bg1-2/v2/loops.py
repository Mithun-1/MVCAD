"""small closed loops of the network: total length, hole size, members"""
import pickle,numpy as np,networkx as nx
M=np.load('work/v2_model.npz'); P,off,runs,D=M['P'],M['off'],M['runs'],M['D']; G=pickle.load(open('work/geom_a.pkl','rb')); S=G['S_']
g=nx.Graph(); pts={}; par=[]
for c,a,b,q in runs:
    p=P[off[c]+a:off[c]+b+1]; pts[int(q)]=p; L=np.linalg.norm(np.diff(p,axis=0),axis=1).sum(); u,v=S[q]['a'],S[q]['b']
    if g.has_edge(u,v): par.append((int(q),g[u][v]['q'])); L=min(L,g[u][v]['L'])
    if not g.has_edge(u,v) or L<g[u][v]['L']: g.add_edge(u,v,L=L,q=int(q))
def ln(q): return np.linalg.norm(np.diff(pts[q],axis=0),axis=1).sum()
out={}
for u,v,d in list(g.edges(data=True)):
    g.remove_edge(u,v)
    try:
        w=nx.shortest_path(g,u,v,'L'); t=nx.path_weight(g,w,'L')+d['L']
        if t<70: s=frozenset([d['q']]+[g[a][b]['q'] for a,b in zip(w[:-1],w[1:])]); out[s]=t
    except nx.NetworkXNoPath: pass
    g.add_edge(u,v,**d)
for a,b in par: out[frozenset((a,b))]=ln(a)+ln(b)
def hole(s):
    s=list(s); C=np.concatenate([pts[q] for q in s]); R=np.concatenate([np.full(len(pts[q]),D[q]/2) for q in s]); c=C.mean(0); best=0
    u,_,vt=np.linalg.svd(C-c); n=vt[2]; r=np.linspace(-15,15,61)
    for x in r:
        for y in r[:]:
            o=c+vt[0]*x+vt[1]*y; e=C-o; e2=e-(e@n)[:,None]*n; best_=(np.linalg.norm(e2,axis=1)-R).min()
            w=0; a=np.arctan2(e@vt[1],e@vt[0]); h=np.histogram(a,16,(-np.pi,np.pi))[0]
            if (h>0).sum()>=13: best=max(best,best_)
    return 2*best
if __name__=='__main__':
    for s,t in sorted(out.items(),key=lambda z:z[1]): print('loop %.0f um, hole %.1f um'%(t,hole(s)),[(q,round(float(D[q]),1),round(ln(q),1)) for q in s],np.concatenate([pts[q] for q in s]).mean(0).round(0))
