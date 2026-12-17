import numpy as np,itertools; from scipy.spatial import cKDTree
d=np.load('../cfd_model/box580/Hernandez_Fig1_box580_R3.npz'); t=cKDTree(d['X']); q=np.array([20.2216,135.533,161.598]); R=[]
R.append((t.query([q[0],q[2]-2,580-q[1]])[0],'old 579x579x381 frame (x, z-2, 580-y)'))
for s in (1,5.2):
    for p in itertools.permutations(range(3)):
        for f in itertools.product((0,1),repeat=3):
            for off in (0,2,-2):
                z=q[list(p)]*s; B=[580,377,580]; z=np.array([B[i]-z[i] if f[i] else z[i] for i in range(3)]); z[1]+=off; R.append((t.query(z)[0],(s,p,f,off)))
for r in sorted(R,key=lambda r:r[0])[:8]: print(r)
print(R[0])
