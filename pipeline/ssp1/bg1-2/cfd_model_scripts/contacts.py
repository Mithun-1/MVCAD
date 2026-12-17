import pickle,sys,numpy as np; import s4_geometry as s
g=s.Geo(); g.__dict__.update(pickle.load(open(sys.argv[1],'rb'))); I,J=g.pairs(.3); C={}
cid=np.full(len(g.X),-1)
for k,c in enumerate(g.C): cid[c]=k
for i,j in zip(I,J): 
    k=tuple(sorted((int(cid[i]),int(cid[j])))); d=g.R[i]+g.R[j]-np.linalg.norm(g.X[i]-g.X[j]); 
    if k not in C or C[k][0]<d: C[k]=(round(float(d),2),g.X[i].round().tolist(),g.X[j].round().tolist(),round(float(g.R[i]),1),round(float(g.R[j]),1))
for k,v in C.items(): print(k,v)
