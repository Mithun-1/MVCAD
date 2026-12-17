"""openings table, opening planarity/roundness, INP in the lab's gmsh/Abaqus layout"""
import sys,csv,numpy as np; import scipy.sparse as sp; from scipy.sparse.csgraph import connected_components
src,out=sys.argv[1:3]; d=np.load(src); X,T,comp=d['X'],d['T'],d['comp']; BOX=np.array([579,579,381.]); n=len(X)
h=np.vstack([T[:,[0,1]],T[:,[1,2]],T[:,[2,0]]]); s=np.sort(h,1); u,i,c=np.unique(s,axis=0,return_index=True,return_counts=True); assert c.max()==2; b=h[i[c==1]]; own=comp[i[c==1]%len(T)]
print('consistent orientation',len(np.unique(h[:,0].astype(np.int64)*n+h[:,1]))==len(h))
g=connected_components(sp.coo_matrix((np.ones(len(b)),(b[:,0],b[:,1])),shape=(n,n)),directed=False)[1]; rows=[]; nxt=dict(zip(b[:,0].tolist(),b[:,1].tolist()))
for l in np.unique(g[b[:,0]]):
    m=g[b[:,0]]==l; v=[int(b[m][0,0])]
    while nxt[v[-1]]!=v[0]: v.append(nxt[v[-1]])
    assert len(v)==m.sum(); P=X[v]; gap=[(abs(P[:,k]-w).max(),k,j) for k in range(3) for j,w in enumerate((0,BOX[k]))]; e,k,j=min(gap); P=P.copy(); P[:,k]=BOX[k]*j; X[v]=P; cen=P.mean(0); Q=np.roll(P,-1,0); ar=np.linalg.norm(np.cross(P-cen,Q-cen).sum(0))/2; r=np.linalg.norm(P-cen,axis=1); rows.append(dict(v=v,face='XYZ'[k]+('max' if j else 'min'),x=cen[0],y=cen[1],z=cen[2],area=ar,d=2*np.sqrt(ar/np.pi),rmin=r.min(),rmax=r.max(),off=e,piece=int(own[m][0])+1,n=len(v)))
rows.sort(key=lambda r:(r['piece'],['Xmin','Xmax','Ymin','Ymax','Zmin','Zmax'].index(r['face']),-r['d']))
rr=np.array([r['rmax']/r['rmin'] for r in rows]); D=np.array([r['d'] for r in rows]); print('openings',len(rows),'max distance from face plane',max(r['off'] for r in rows),'rmax/rmin pct50/95/max',np.percentile(rr,[50,95,100]).round(3),'D min/med/max',D.min().round(2),np.median(D).round(2),D.max().round(2),'nodes/ring',min(r['n'] for r in rows),max(r['n'] for r in rows))
from collections import Counter; print(Counter(r['face'] for r in rows),Counter(r['piece'] for r in rows))
# wall perpendicular to face at the openings: normals of the triangles touching the ring
N=np.cross(X[T[:,1]]-X[T[:,0]],X[T[:,2]]-X[T[:,0]]); N/=np.linalg.norm(N,axis=1,keepdims=True); tr=i[c==1]%len(T); ax=np.array([ 'XYZ'.index(next(r for r in rows if False)['face'][0]) for _ in []]) 
fk={v:'XYZ'.index(r['face'][0]) for r in rows for v in r['v']}; a=np.array([abs(N[t,fk[int(v)]]) for t,v in zip(tr,b[:,0])]); print('tilt of wall at openings, deg: median',np.degrees(np.arcsin(np.median(a))).round(2),'p99',np.degrees(np.arcsin(np.percentile(a,99))).round(2),'max',np.degrees(np.arcsin(a.max())).round(1))
with open(out+'_openings.csv','w',newline='') as f:
    w=csv.writer(f); w.writerow(['opening','face','x_um','y_um','z_um','diameter_um','area_um2','piece','ring_nodes'])
    for k,r in enumerate(rows): w.writerow([k+1,r['face'],*(round(float(r[q]),3) for q in ('x','y','z','d','area')),r['piece'],r['n']])
with open(out+'.inp','w',newline='\n') as f:
    f.write('*Heading\n Hernandez Fig 1 network, surface mesh, units um\n*NODE\n'); np.savetxt(f,np.c_[np.arange(1,n+1),X],fmt=['%d']+['%.10g']*3,delimiter=', ')
    f.write('******* E L E M E N T S *************\n'); k=1
    for p in range(comp.max()+1):
        Q=T[comp==p]+1; f.write(f'*ELEMENT, type=CPS3, ELSET=Surface{p+1}\n'); np.savetxt(f,np.c_[np.arange(k,k+len(Q)),Q],fmt='%d',delimiter=', '); k+=len(Q)
    for q,r in enumerate(rows):
        f.write(f'*NSET,NSET=Opening{q+1}_{r["face"]}\n'); v=[x+1 for x in r['v']]; f.write('\n'.join(', '.join(map(str,v[a:a+10]))+', ' for a in range(0,len(v),10))+'\n')
np.savez(out+'.npz',X=X,T=T,comp=comp)
