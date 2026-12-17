"""Recentre the existing centreline on the image, drop what the image does not support, and re-skeletonise the union of
the surviving tubes + the large-vessel mask, so tangles and duplicate paths inside one lumen collapse to one path."""
from s1_evidence import *
from skimage.morphology import skeletonize, ball
import networkx as nx, sys as _s
SNR_MIN=2.0; SNR_DEEP=2.6
def resample(P,h=1.0):
    d=np.r_[0,np.cumsum(np.linalg.norm(np.diff(P,axis=0),axis=1))]; n=max(2,int(round(d[-1]/h))+1); s=np.linspace(0,d[-1],n)
    return np.c_[tuple(np.interp(s,d,P[:,k]) for k in range(3))]
DISC=[(a*q,b*q) for q in (0.34,0.67,1.0) for a,b in zip(np.cos(A),np.sin(A))]+[(0,0)]
DISC=np.array(DISC)
def recentre(G,iters=14):
    P={e:resample(d['P']) for e,d in G.edges.items()}
    own=np.concatenate([np.full(len(P[e]),k) for k,e in enumerate(P)]); ids=list(P); off=np.r_[0,np.cumsum([len(P[e]) for e in ids])]
    R=np.array([np.clip(G.edges[e]['diam']/2,2,16) for e in ids])[own]; X=np.vstack([P[e] for e in ids]); X0=X.copy()
    na=np.array([G.edges[e]['a'] for e in ids]); nb=np.array([G.edges[e]['b'] for e in ids]); N={n:i for i,n in enumerate(sorted(set(na)|set(nb)))}
    na=np.array([N[n] for n in na]); nb=np.array([N[n] for n in nb])
    LIM=np.where(X0[:,0]>350,6.0,np.maximum(3.0,R))   # a path may not jump to a neighbouring vessel
    for it in range(iters):
        T=np.zeros_like(X); T[1:-1]=X[2:]-X[:-2]
        for k in range(len(ids)):
            a,b=off[k],off[k+1]; T[a]=X[min(a+2,b-1)]-X[a]; T[b-1]=X[b-1]-X[max(b-3,a)]
        T/=np.maximum(np.linalg.norm(T,axis=1,keepdims=True),1e-6); T[np.linalg.norm(T,axis=1)<.5]=[1,0,0]
        u,v=frame(T); rs=(1.15*R+1.0)[:,None,None]
        D=(DISC[None,:,:1]*u[:,None]+DISC[None,:,1:]*v[:,None])*rs
        w=ndi.map_coordinates(S,(X[:,None]+D).reshape(-1,3).T,order=1,mode='reflect').reshape(len(X),-1)
        w=np.maximum(w-np.percentile(w,25,axis=1,keepdims=True),0)**1.5
        area=np.r_[np.full(16,.34),np.full(16,.67),np.full(16,1.),.1][None]
        w=w*area; m=(w[:,:,None]*D).sum(1)/np.maximum(w.sum(1)[:,None],1e-6)
        m*=np.minimum(1,0.7/np.maximum(np.linalg.norm(m,axis=1,keepdims=True),1e-6))
        Y=X+m
        for k in range(len(ids)):
            a,b=off[k],off[k+1]
            if b-a>4:
                Y[a:b]=.5*Y[a:b]+.5*ndi.gaussian_filter1d(Y[a:b],2.0,axis=0,mode='nearest')
        acc=np.zeros((len(N),3)); cnt=np.zeros(len(N))
        np.add.at(acc,na,Y[off[:-1]]); np.add.at(acc,nb,Y[off[1:]-1]); np.add.at(cnt,na,1); np.add.at(cnt,nb,1)
        C=acc/cnt[:,None]; Y[off[:-1]]=C[na]; Y[off[1:]-1]=C[nb]
        mv=Y-X0; q=np.linalg.norm(mv,axis=1); Y=X0+mv*np.minimum(1,LIM/np.maximum(q,1e-6))[:,None]
        X=np.clip(Y,0,np.array(SHAPE)-1.0)
    print('moved median/p90/max',np.percentile(np.linalg.norm(X-X0,axis=1),[50,90,99,100]).round(2))
    return {e:resample(X[off[k]:off[k+1]]) if np.linalg.norm(np.diff(X[off[k]:off[k+1]],axis=0),axis=1).sum()>1 else X[off[k]:off[k+1]] for k,e in enumerate(ids)}
def skel_graph(sk):
    """voxel skeleton -> (nodes, edges): junction voxel clusters become one node"""
    V=np.argwhere(sk); idx=-np.ones(sk.shape,int); idx[tuple(V.T)]=np.arange(len(V))
    off=[(a,b,c) for a in(-1,0,1) for b in(-1,0,1) for c in(-1,0,1) if (a,b,c)>(0,0,0)]
    G=nx.Graph(); G.add_nodes_from(range(len(V)))
    for o in off:
        W=V+o; ok=((W>=0)&(W<np.array(sk.shape))).all(1); j=np.full(len(V),-1); j[ok]=idx[tuple(W[ok].T)]
        G.add_weighted_edges_from((i,int(q),float(np.linalg.norm(o))) for i,q in enumerate(j) if q>=0)
    # drop diagonal shortcuts in triangles
    for i,j,d in sorted(G.edges(data='weight'),key=lambda t:-t[2]):
        if d>1.01 and any(G[i][k]['weight']<d and G[j][k]['weight']<d for k in nx.common_neighbors(G,i,j)): G.remove_edge(i,j)
    J=[n for n in G if G.degree(n)!=2]; jc=[c for c in nx.connected_components(G.subgraph([n for n in J if G.degree(n)>2]))]
    lab={}; nodes={}
    for c in jc:
        k=len(nodes); nodes[k]=V[list(c)].mean(0)
        for n in c: lab[n]=k
    for n in J:
        if n not in lab: k=len(nodes); nodes[k]=V[n].astype(float); lab[n]=k
    edges=[]; seen=set()
    for n in lab:
        for q in G[n]:
            if q in lab:
                if lab[q]!=lab[n] and (q,n) not in seen: seen.add((n,q)); edges.append((lab[n],lab[q],np.array([nodes[lab[n]],nodes[lab[q]]])))
                continue
            if (n,q) in seen: continue
            path=[n,q]; seen.add((n,q))
            while path[-1] not in lab:
                nb=[x for x in G[path[-1]] if x!=path[-2]]
                if not nb: break
                path.append(nb[0])
            seen.add((path[-1],path[-2]))
            if path[-1] in lab: edges.append((lab[n],lab[path[-1]],np.vstack([nodes[lab[n]],V[path[1:-1]],nodes[lab[path[-1]]]])))
    return nodes,edges
if __name__=='__main__':
    G=Graph.load(CLEAN/'final2/graph_v1.pkl'); ev=pickle.load(open(O+r'\ev.pkl','rb'))
    for e in [e for e in G.edges if ev[e]['strip']>.5 and ev[e]['snr']<8]: 
        d=G.edges.pop(e); G.adj[d['a']].discard(e); G.adj[d['b']].discard(e)
    print('edges after strip removal',len(G.edges))
    P=recentre(G); acc={}; lost=0
    for e,p in P.items():
        c=contrast(p,min(G.edges[e]['diam'],30)/2) if len(p)>2 else np.array([0.])
        deep=p[:,0].mean()>338; big=edt[tuple(np.round(p).astype(int).T)].max()>=6
        acc[e]=(float(np.median(c)), bool(big or np.median(c)>=(SNR_DEEP if deep else SNR_MIN) or (len(p)<8 and not deep)))
        lost+=0 if acc[e][1] else plen(p)
    print('dropped edges',sum(not a[1] for a in acc.values()),'length',lost)
    pickle.dump((P,acc,{e:G.edges[e]['diam'] for e in P}),open(O+r'\recentred.pkl','wb'))
    mask=np.load(O+r'\mask.npy'); 
    big=ndi.binary_dilation(ndi.distance_transform_edt(mask)>=6.5,ball(1)); 
    big=ndi.distance_transform_edt(~(ndi.distance_transform_edt(mask)>=6.0))<=5.0; big&=mask
    lab,n=ndi.label(big); k=np.bincount(lab.ravel())>=2500; k[0]=False; big=k[lab]; print('large-vessel voxels',big.sum(),'parts',k.sum())
    np.save(O+r'\big.npy',big)
    U=2; tube=np.zeros([s*U for s in SHAPE],bool)      # 0.5 um raster
    for e,p in P.items():
        if not acc[e][1]: continue
        r=np.clip(.6*G.edges[e]['diam']/2,1.3,3.0); q=resample(p,.5)*U; rr=int(np.ceil(r*U)); B=np.argwhere(ball(rr))-rr; B=B[(B**2).sum(1)<=(r*U)**2]
        I=(np.round(q).astype(int)[:,None]+B[None]).reshape(-1,3); I=I[((I>=0)&(I<np.array(tube.shape))).all(1)]; tube[tuple(I.T)]=True
    tube|=big.repeat(U,0).repeat(U,1).repeat(U,2)
    tube=ndi.binary_fill_holes(tube); tube=ndi.binary_closing(tube,ball(2))|tube
    print('skeletonising'); sk=skeletonize(tube); nodes,edges=skel_graph(sk)
    nodes={k:(v+.5)/U-.5 for k,v in nodes.items()}; edges=[(a,b,(p+.5)/U-.5) for a,b,p in edges]
    print('raw skeleton graph',len(nodes),len(edges),sum(plen(p) for *_,p in edges)/1000)
    pickle.dump((nodes,edges),open(O+r'\skel_raw.pkl','wb'))
