"""narrow slits and pinholes on the tissue side: facing triangle pairs closer than LIM"""
import sys,json,numpy as np; from scipy.spatial import cKDTree; import scipy.sparse as sp; from scipy.sparse.csgraph import connected_components; sys.path.insert(0,'../verify_cfd'); from selfint import find_intersections
d=np.load(sys.argv[1]); LIM=float(sys.argv[2]) if len(sys.argv)>2 else 1.5; X,T=d['X'],d['T'].astype(np.int64); P,_,_=find_intersections(X,T); print('intersections',len(P),X[T[P]].mean((1,2)).round(1).tolist()[:5] if len(P) else '')
C=X[T].mean(1); N=np.cross(X[T[:,1]]-X[T[:,0]],X[T[:,2]]-X[T[:,0]]); N/=np.linalg.norm(N,axis=1,keepdims=True); pr=cKDTree(C).query_pairs(LIM,output_type='ndarray'); i,j=pr.T; k=(N[i]*N[j]).sum(1)<-.5; i,j=i[k],j[k]; v=C[j]-C[i]; L=np.linalg.norm(v,axis=1); k=((v*N[i]).sum(1)>.5*L)&((v*N[j]).sum(1)<-.5*L); i,j,L=i[k],j[k],L[k]; m=(C[i]+C[j])/2; print('facing pairs under',LIM,'um:',len(m))
if len(m):
    G=sp.csr_matrix(cKDTree(m).sparse_distance_matrix(cKDTree(m),3.)); G.setdiag(1); n,lab=connected_components(G,directed=False); R=[(m[lab==q].mean(0).round(1).tolist(),int((lab==q).sum()),float(L[lab==q].min().round(2))) for q in range(n)]; R.sort(key=lambda r:r[2]); print('spots',n); [print(r) for r in R[:30]]
    json.dump([r[0] for r in R],open(sys.argv[1][:-4]+'_slits.json','w'))
