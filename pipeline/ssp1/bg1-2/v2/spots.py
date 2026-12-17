import sys,re,numpy as np; from surf import load; import look as L; import matplotlib.pyplot as plt
X,T,*_=load(__import__('os').environ.get('SURF','work/coarse.surf')); pts=[np.array([float(z) for z in a.split(',')]) for a in sys.argv[3:]]; size=float(sys.argv[2])
f,ax=plt.subplots(len(pts),4,figsize=(16,4*len(pts)),squeeze=False)
for a,p in zip(ax,pts):
    for q,d in zip(a,([1,0,0],[0,1,0],[0,0,1],[-1,-1,-1.])): L.look(X,T,p,size,d,q,500); q.plot(250,250,'c+')
    a[0].set_title(str(p))
plt.tight_layout(pad=.3); plt.savefig(sys.argv[1],dpi=60)
