import numpy as np,matplotlib.pyplot as plt; from surf import load; import look as L
A=load('work/before_fix.surf')[:2]; B=load('final/Hernandez_Fig1_v2_fine.surf')[:2]; f,a=plt.subplots(2,3,figsize=(17,11.6))
V=[('your spot, seen along Z',[95,36,560],110,[0,0,1],[0,-1.,0]),('your spot, seen along Y',[95,36,560],110,[0,-1,0],[0,0,1.]),('same vein, X 508  Y 36  Z 489',[508,36,489],100,[-1,-1,-1],None)]
for j,(n,c,s,d,u) in enumerate(V):
    for i,(X,T) in enumerate((A,B)): L.look(X,T,np.array(c,float),s,d,a[i,j],760,up=None if u is None else np.array(u)); a[i,j].set_title(('before: ' if i==0 else 'after: ')+n,fontsize=14)
plt.tight_layout(pad=1); plt.savefig('work/vein_fix.png',dpi=90)
