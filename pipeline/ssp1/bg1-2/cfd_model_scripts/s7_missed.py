"""Vessels clearly visible in the image that the network does not cover."""
from s3_graph import *; from skimage.morphology import skeletonize,remove_small_objects; import json
from s2_rebuild import skel_graph
from s1_evidence import contrast
norm=np.load(O+r'\norm.npy').astype(np.float32); edt=np.load(O+r'\edt.npy'); N,E,ex,cuts=pickle.load(open(O+r'\net.pkl','rb'))
P=np.vstack([p for *_,p in E.values()]); r=edt[tuple(np.clip(np.round(P).astype(int),0,SHAPE-1).T)]; cov=np.zeros(SHAPE,bool)
far=np.ones(SHAPE,bool); far[tuple(np.clip(np.round(P).astype(int),0,SHAPE-1).T)]=False; D,idx=ndi.distance_transform_edt(far,return_indices=True); loc=edt[tuple(idx)]; cov=D<1.5*loc+3
m=ndi.gaussian_filter(norm,.8)>.45; m&=~cov; m=remove_small_objects(m,250); nodes,edges=skel_graph(skeletonize(m)); out=[]
H=nx.Graph(); [H.add_edge(a,b) for a,b,_ in edges]
for c in nx.connected_components(H):
    es=[p for a,b,p in edges if a in c]; L=sum(plen(p) for p in es); 
    if L<25: continue
    q=np.vstack(es); s=float(np.median(np.concatenate([contrast(p,3.) for p in es if len(p)>3] or [[0]])))
    if s<4: continue
    ends=[nodes[n] for n in c if H.degree(n)==1]; ends=sorted(ends,key=lambda n:D[tuple(np.round(n).astype(int))])[:6]
    out.append(dict(length=round(L),snr=round(s,1),center=q.mean(0).round().tolist(),ends=[dict(at=e.round().tolist(),to_network=round(float(D[tuple(np.round(e).astype(int))]),1),to_face=round(float(min(faces(e).values())),1)) for e in ends]))
out.sort(key=lambda o:-o['length']*o['snr']); json.dump(out,open(O+r'\missed.json','w'),indent=0); print(len(out),'missed pieces, total mm',sum(o['length'] for o in out)/1000); [print(o['length'],o['snr'],o['center']) for o in out[:25]]
