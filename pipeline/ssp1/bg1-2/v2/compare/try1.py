import numpy as np,matplotlib.pyplot as plt; from cast import *; from surf import load
V=np.load('vivo.npy').astype(np.float32); X,T=load('../final/coarse.surf')[:2] if False else load('../final/Hernandez_Fig1_v2_fine.surf')[:2]
C=[290,188.5,290]; np.savez('look.npz',a=0)
cams={'top':Cam([0,1,0],[0,0,1],C,580,580,1.6),'obl':Cam([.62,.62,-.72],[0,-1,0],C,860,740,1.3)}
from matplotlib.colors import LinearSegmentedColormap as LC
f,a=plt.subplots(2,2,figsize=(20,19),facecolor='k')
for k,(n,c) in enumerate(cams.items()):
    v=c.vivo(V); Z,N=c.model(X,T); m=Z<1e8; z0,z1=Z[m].min(),np.percentile(Z[m],99); d=lambda z: np.clip(1-.72*(z-z0)/(z1-z0),.2,1)
    I=np.clip(v[...,0],0,1)*np.where(v[...,1]>0,d(v[...,1]),0); sh=np.where(m,(.3+.7*np.clip(-(N@np.array([.35,.45,0])*1)+(-N[...,2])*.8,0,1))*d(np.where(m,Z,z0)),0)
    cm=LC.from_list('r',['#000000','#7a0c0a','#e8352a','#ff9d84','#fff0ea']); a[k,0].imshow(cm(I*.85)); a[k,1].imshow(cm(sh*.72)); [x.axis('off') for x in a[k]]
plt.tight_layout(); plt.savefig('t1.png',dpi=62,facecolor='k')
