"""do the triangles of the v2 INP turn the same way as those of the lab's working mesh Geom2? also the number of cells that fill the network"""
import sys,numpy as np
def rd(p):
    X={};T=[];s=0
    for l in open(p,errors='ignore'):
        l=l.strip()
        if not l: continue
        if l[0]=='*': q=l.lower(); s=1 if q.startswith('*node') else 2 if q.startswith('*element') and 'type=cps3' in q else 0; continue
        a=l.split(',')
        if s==1 and len(a)>3: X[int(a[0])]=[float(z) for z in a[1:4]]
        elif s==2 and len(a)>3: T.append([int(z) for z in a[1:4]])
    k=np.array(list(X)); v=np.array(list(X.values())); m=np.zeros(k.max()+1,int); m[k]=np.arange(len(k)); return v,m[np.array(T)]
def sign(X,T):   # share of triangles whose code normal (v3-v1)x(v2-v1) points to the lumen: the wall on the other side is met by a ray along it
    from scipy.spatial import cKDTree
    P=X[T]; c=P.mean(1); n=np.cross(P[:,2]-P[:,0],P[:,1]-P[:,0]); n/=np.linalg.norm(n,axis=1)[:,None]; t=cKDTree(c); i=np.random.default_rng(0).choice(len(c),4000,False); inn=0;tot=0
    for k in i:
        j=t.query_ball_point(c[k],14.); d=c[j]-c[k]; a=d@n[k]; r=np.linalg.norm(d-np.outer(a,n[k]),axis=1); h=(r<.6)&(abs(a)>1.5)
        if h.any(): a=a[h]; m=abs(a).argmin(); o=n[np.array(j)[h][m]]@n[k]; tot+=o<-.7; inn+=(o<-.7)&(a[m]>0)
    return inn/tot,tot
for p in sys.argv[1:]: X,T=rd(p); print(p.split('/')[-1],len(X),len(T),'code normal points into the lumen: %.3f of %d'%sign(X,T))
M=np.load('D:/Mithun_Files/Hernandez_Fig1_network/v2/work/v2_model.npz'); V=sum(np.pi/4*M['D'][q]**2*np.linalg.norm(np.diff(M['P'][M['off'][c]+a:M['off'][c]+b+1],axis=0),axis=1).sum() for c,a,b,q in M['runs'].tolist()); print('lumen volume %.3g um3, cells at 35%% by volume and 46 um3 each: %.0f; at 20%%: %.0f'%(V,V*.35/46,V*.2/46)); print('grid cells %d, one double field %.1f GB'%(1440*937*1440,1440*937*1440*8/1e9))
