"""weld the meshed pieces into one surface: python mesh2.py ../build/t5"""
import sys,os,json,numpy as np; from scipy.spatial import cKDTree; import networkx as nx
pre=sys.argv[1]; import glob; meta=[dict(i=int(os.path.basename(f)[:-5])) for f in glob.glob(pre+'_reg/*.brep')]; Xs=[];Ts=[];own=[];ring=[];off=0;miss=[]
for m in meta:
    f=f"{pre}_regmsh/{m['i']}.msh"
    if not os.path.exists(f): miss.append(m['i']); continue
    L=open(f).read().split('\n'); a=L.index('$Nodes'); n=int(L[a+1]); N=np.array([l.split() for l in L[a+2:a+2+n]],float); b=L.index('$Elements'); k=int(L[b+1]); E=[l.split() for l in L[b+2:b+2+k]]
    mp=np.zeros(int(N[:,0].max())+1,int); mp[N[:,0].astype(int)]=np.arange(n)
    t=np.array([e[-3:] for e in E if e[1]=='2'],int); r=np.array([e[-2:] for e in E if e[1]=='1' and e[3]=='2'],int)
    Xs.append(N[:,1:]); Ts.append(mp[t]+off); ring.append(mp[r]+off); own+= [m['i']]*len(t); off+=n
X=np.vstack(Xs);T=np.vstack(Ts);Rg=np.vstack(ring);own=np.array(own); print('missing pieces',miss,'nodes',len(X),'tris',len(T))
np.savez(pre+'_pieces.npz',X=X,T=T,R=Rg,own=own)
rn=np.unique(Rg); t=cKDTree(X[rn]); p=t.query_pairs(2e-3,output_type='ndarray'); import scipy.sparse as sp; from scipy.sparse.csgraph import connected_components
_,lab=connected_components(sp.coo_matrix((np.ones(len(p)),(rn[p[:,0]],rn[p[:,1]])),shape=(len(X),len(X))),directed=False); _,first,inv=np.unique(lab,return_index=True,return_inverse=True); X2=X[first]; T2=inv[T]
bad=(T2[:,0]==T2[:,1])|(T2[:,1]==T2[:,2])|(T2[:,0]==T2[:,2]); T2=T2[~bad]; o2=own[~bad]
e=np.sort(np.vstack([T2[:,[0,1]],T2[:,[1,2]],T2[:,[2,0]]]),1); u,c=np.unique(e,axis=0,return_counts=True); print('edge use',np.bincount(c),'collapsed',bad.sum())
b=u[c==1]; box=np.array([579,579,381.]); on=np.zeros(len(b),bool)
for k in range(3):
    for v in (0,box[k]): on|=(abs(X2[b][:,:,k]-v)<1e-3).all(1)
print('open edges on box faces',on.sum(),'elsewhere',(~on).sum()); q=b[~on]
if len(q): g=nx.Graph(q.tolist()); cs=list(nx.connected_components(g)); print('open loops off the faces',len(cs)); [print(len(c),X2[list(c)].mean(0).round(1)) for c in cs[:25]]
np.savez(pre+'_weld.npz',X=X2,T=T2,own=o2)
