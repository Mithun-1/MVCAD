"""Local-contrast search for vessels the network misses in dim parts of the image. Writes work/z.npy (local z-score) and work/missed_local.pkl"""
from s3_graph import *; from skimage.morphology import skeletonize,remove_small_objects; from skimage.filters import apply_hysteresis_threshold
from s2_rebuild import skel_graph; import pickle,sys
net=sys.argv[1] if len(sys.argv)>1 else O+r'\net.pkl'
raw=np.load(O+r'\raw_fixed.npy').astype(np.float32); G=lambda a,s:ndi.gaussian_filter(a,s)
S=G(raw,1.3); del raw; sg=(12,18,18); w=np.ones_like(S)
for it in range(4):
    W=G(w,sg)+1e-3; mu=G(S*w,sg)/W; sd=np.sqrt(np.maximum(G((S-mu)**2*w,sg)/W,1e-6)); Z=(S-mu)/sd; w=(Z<2.2).astype(np.float32)
np.save(O+r'\z.npy',Z.astype(np.float32)); del S,W,mu,sd,w
N,E,ex,cuts=pickle.load(open(net,'rb')); edt=np.load(O+r'\edt.npy',mmap_mode='r')
far=np.ones(SHAPE,bool)
for *_,p in E.values(): far[tuple(np.clip(np.round(p).astype(int),0,SHAPE-1).T)]=False
D,idx=ndi.distance_transform_edt(far,return_indices=True); loc=np.asarray(edt)[tuple(idx)]; cov=D<np.maximum(1.5*loc+3,7); del idx,loc
m=apply_hysteresis_threshold(Z,3.2,5.5); m&=Z>.42*ndi.maximum_filter(Z,(11,15,15)); m=ndi.binary_closing(ndi.median_filter(m,3),iterations=2); m=remove_small_objects(m,300); print('mask fraction',m.mean(),'covered part',(m&cov).sum()/m.sum())
m&=~cov; m=remove_small_objects(m,200); nodes,edges=skel_graph(skeletonize(m)); out=[]; H=nx.Graph(); [H.add_edge(a,b) for a,b,_ in edges]
for c in nx.connected_components(H):
    es=[p for a,b,p in edges if a in c]; L=sum(plen(p) for p in es)
    if L<20: continue
    q=np.vstack(es); iq=tuple(np.clip(np.round(q).astype(int),0,SHAPE-1).T); out.append(dict(L=L,z=float(np.median(Z[iq])),c=q.mean(0),es=es))
out.sort(key=lambda o:-o['L']); pickle.dump(out,open(O+r'\missed_local.pkl','wb')); print(len(out),'pieces',sum(o['L'] for o in out)/1000,'mm')
h=np.zeros((4,6)); 
for o in out: h[min(int(o['c'][0]//91),3),min(int(o['c'][2]//94),5)]+=o['L']/1000
print('mm by depth quarter (rows) and x sixth (cols)\n',h.round(2)); [print(round(o['L']),round(o['z'],1),o['c'].round().astype(int)) for o in out[:40]]
