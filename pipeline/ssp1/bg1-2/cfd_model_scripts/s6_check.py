"""Fast geometric checks on geom.pkl before building"""
import sys; from s5_export import *; from scipy.spatial import cKDTree
def check(g):
    X,R=g.X,g.R; I,J=g.pairs(0.3); print('touching non-adjacent pairs (gap<0.3):',len(I))
    if len(I): print('  at (z,y,x)',X[I[:8]].round(0).tolist())
    from collections import defaultdict
    cnt=defaultdict(int); [cnt.__setitem__(int(i),cnt[int(i)]+1) for c in g.C for i in c]
    from s4_geometry import bend
    k=np.concatenate([bend(X[c],R[c]) for c in g.C if len(c)>5]); print('curvature*radius p95 %.2f p99 %.2f max %.2f, >0.8: %d pts'%(*np.percentile(k,[95,99,100]),(k>.8).sum()))
    e=[]
    for x in g.exits:
        c=g.C[x['curve']]; c=c if x['end']==-1 else c[::-1]; p,q=X[c[-1]],X[c[-2]]; t=(p-q)/np.linalg.norm(p-q); e.append((abs(p[x['axis']]-x['plane']),1-t[x['axis']]*x['sign']))
    e=np.array(e); print('exits',len(e),'max plane miss',e[:,0].max(),'max 1-cos',e[:,1].max())
    from collections import Counter; print(Counter(x['face'] for x in g.exits))
    print('length mm',sum(np.linalg.norm(np.diff(X[c],axis=0),axis=1).sum() for c in g.C)/1000,'D pct',np.percentile(2*R,[1,5,25,50,75,95,99,100]).round(2),'deg',Counter(cnt.values()))
if __name__=='__main__': check(load(*sys.argv[1:2]))
