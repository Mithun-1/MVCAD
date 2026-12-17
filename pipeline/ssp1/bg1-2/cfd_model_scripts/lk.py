import numpy as np,networkx as nx,sys
d=np.load('../build/t9_closed.npz'); X,T=d['X'],d['T']; BOX=np.array([579,579,381.])
h=np.vstack([T[:,[0,1]],T[:,[1,2]],T[:,[2,0]]]); s=np.sort(h,1); u,c=np.unique(s,axis=0,return_counts=True); b=u[c==1]; g=nx.Graph(b.tolist())
for q in ([8,295.2,26.2],[7.3,393.3,36.3],[0,196.9,19.2],[174.6,0,21.6],[252,108.3,381],[245.8,123.8,381]):
    print('==',q)
    for C in nx.connected_components(g):
        P=X[list(C)]
        if np.linalg.norm(P-q,axis=1).min()<25 and (np.linalg.norm(P.mean(0)-q)<8 or np.linalg.norm(P-q,axis=1).min()<3):
            S=g.subgraph(C); L=[np.linalg.norm(X[a]-X[b_]) for a,b_ in S.edges]; print(len(C),S.number_of_edges(),'mean',P.mean(0).round(2),'lo',P.min(0).round(3),'hi',P.max(0).round(3),'deg',sorted(set(k for _,k in S.degree())),'edge',np.min(L).round(3),np.max(L).round(2))
