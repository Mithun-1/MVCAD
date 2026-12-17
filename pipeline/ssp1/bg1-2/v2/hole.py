"""is the hole of each small loop open? signed distance of the surface along the loop's middle, old mesh against new"""
import numpy as np; from surf import load; from scipy.spatial import cKDTree
A=np.load('work/v2_model_a.npz'); B=np.load('work/v2_model.npz')
L=[(1873,1109,1584),(84,518,83),(1960,1621,1926),(1793,1675,1234),(1612,1726,1727,1913,1914),(1975,1993,1879,972)]
def seg(M,q): r=next(x for x in M['runs'].tolist() if x[3]==q); return M['P'][M['off'][r[0]]+r[1]:M['off'][r[0]]+r[2]+1]
for n,M,f in (('old',A,'final/Hernandez_Fig1_v2_fine.surf'),('new',B,'final2/Hernandez_Fig1_v2_fine.surf')):
    X,T,*_=load(f); t=cKDTree(X); N=np.zeros_like(X); F=np.cross(X[T[:,1]]-X[T[:,0]],X[T[:,2]]-X[T[:,0]]); [np.add.at(N,T[:,k],F) for k in range(3)]
    for l in L:
        P=np.concatenate([seg(M,q) for q in l]); c=P.mean(0); u=np.linalg.svd(P-c)[2]; g=np.array([c+a*u[0]+b*u[1] for a in np.arange(-5,5.1,.4) for b in np.arange(-5,5.1,.4)]); d,i=t.query(g); s=np.sign(((g-X[i])*N[i]).sum(1))*d; loc=cKDTree(P).query(g)[0]; j=s.argmax() if True else 0
        # clearance: largest distance outside the wall among points within the loop's plane and enclosed by it
        th=np.arctan2((P-c)@u[1],(P-c)@u[0]); rr=np.hypot((P-c)@u[0],(P-c)@u[1]); o=np.argsort(th); ga=(g-c)@u[0]; gb=(g-c)@u[1]; inside=np.hypot(ga,gb)<np.interp(np.arctan2(gb,ga),th[o],rr[o],period=2*np.pi); print(n,[q+1 for q in l],'middle',c.round(1),'widest clearance to the walls inside the loop %.2f'%(s[inside].max() if inside.any() else 0))
