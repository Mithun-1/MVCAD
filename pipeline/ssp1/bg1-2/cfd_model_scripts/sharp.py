import sys,numpy as np; f=sys.argv[1]; s=open('folds.py').read(); src2=open('clean.py').read(); src2=src2[:src2.index("for r in range(8):")].replace("np.load(pre+'_closed.npz')","np.load(f)"); sys.argv=['x','']; exec(src2); exec(s[s.index("def turn"):s.index("def lsmooth")]); from scipy.spatial import cKDTree
from fillet import *
g,V=load_tubes(); PA=pairs(g,V,3.); D=build(g,V,PA,3.,{}); cp=np.array([V[p[1]][0][p[2]] for p in PA])
e,a,ss=turn(X,T); w=a>60; m=X[e[w]].mean(1); L=np.linalg.norm(X[e[w][:,0]]-X[e[w][:,1]],axis=1); dj=cKDTree(cp).query(m)[0]; bx=np.minimum(m,BOX-m).min(1); print('n',w.sum(),'edge length',np.percentile(L,[5,50,95]).round(2),'distance to junction centre',np.percentile(dj,[5,25,50,75,95]).round(1),'near box',(bx<4).sum(),'concave',(ss[w]>0).sum())
G=sp.csr_matrix(cKDTree(m).sparse_distance_matrix(cKDTree(m),2.5)); nc,lab=connected_components(G,directed=False); n=np.bincount(lab); o=np.argsort(-n); print('spots',nc)
for k in o[:14]: q=lab==k; print(n[k],m[q].mean(0).round(1).tolist(),'max',a[w][q].max().round(),'len',L[q].sum().round(1),'dj',dj[q].mean().round(1),'box',bx[q].min().round(1))
