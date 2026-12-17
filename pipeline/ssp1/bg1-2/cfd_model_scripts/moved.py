import sys; from s5_export import *; from scipy.spatial import cKDTree
g=load(sys.argv[1]); d=np.linalg.norm(g.X-g.X0,axis=1); d[g.own==-2]=0
# distance to the nearest point of the same curve's measured path, so sliding along the vessel does not count
m=np.zeros(len(g.X))
for c in g.C: 
    q=c[g.own[c]!=-2]; 
    if len(q): m[q]=cKDTree(g.X0[q]).query(g.X[q])[0]
E_=np.array([g.C[x['curve']][x['end']] for x in g.exits]); de=cKDTree(g.X[E_]).query(g.X)[0]; k=g.own!=-2
print('off-path p50 p95 p99 max',np.percentile(m[k],[50,95,99,100]).round(2)); 
for a,b in ((0,25),(25,50),(50,999)): q=k&(de>=a)&(de<b); print('dist to exit',a,b,q.sum(),np.percentile(m[q],[50,95,99,100]).round(2),'R of worst',np.median(g.R[q&(m>5)]).round(1) if (q&(m>5)).any() else '-')
i=np.argsort(-m*k); seen=[]
for j in i:
    if all(np.linalg.norm(g.X[j]-g.X[s])>30 for s in seen): seen.append(j); print(m[j].round(1),'R',g.R[j].round(1),'at',g.X0[j].round(),'to exit',de[j].round())
    if len(seen)>14: break
