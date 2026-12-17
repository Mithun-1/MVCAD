import sys,numpy as np,json; from fillet import *
g,V=load_tubes(); over={int(k):v for k,v in json.load(open('../build/fl_over.json')).items()}; PA=pairs(g,V,3.); D=build(g,V,PA,3.,over); PP,PR,PS,A0,A1,B0,B1,sc,Lz,rho=D
AP=np.vstack([v[0] for v in V]); AR=np.concatenate([v[1] for v in V]); tr=cKDTree(AP)
cp=np.array([D[0][B0[p]:B1[p]][min(np.searchsorted(PS[B0[p]:B1[p]],sc[p]),B1[p]-B0[p]-1)] for p in range(len(PA))])
def vol(X,T): return np.einsum('ij,ij->i',X[T[:,0]],np.cross(X[T[:,1]],X[T[:,2]])).sum()/6
for f in sys.argv[1:]:
    d=np.load(f); X,T=d['X'],d['T']; dq,iq=tr.query(X,k=40); sd=(dq-AR[iq]).min(1); dj=cKDTree(cp).query(X)[0]; a=np.linalg.norm(np.cross(X[T[:,1]]-X[T[:,0]],X[T[:,2]]-X[T[:,0]]),axis=1)/2; w=np.zeros(len(X)); [np.add.at(w,T[:,k],a/3) for k in range(3)]
    print(f,'open-mesh volume',vol(X,T).round(),'area',a.sum().round())
    for lo,hi in ((0,3),(3,6),(6,10),(10,20),(20,99)): m=(dj>=lo)&(dj<hi); print('  %d-%d um from crotch: vertices %d, offset from tube pct 5/25/50/75/95'%(lo,hi,m.sum()),np.percentile(sd[m],[5,25,50,75,95]).round(3),'area-weighted sum um3',(sd[m]*w[m]).sum().round())
