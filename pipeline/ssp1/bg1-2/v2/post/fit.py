import sys,subprocess,time,csv,numpy as np; sys.path.insert(0,'..'); from surf import load; from scipy.spatial import cKDTree; import build as bb
X,T=load('../final/Hernandez_Fig1_v2_fine.surf')[:2]; X=X.astype(float); T=T.astype(int); B=bb.B; D=np.array([b['D'] for b in B]); n=len(B)
# read the delivered centerline back
txt=open('../../v2_geometry/BG1-2_CentMesh').read().split('*ELEMENT'); N=np.array([[float(v) for v in l.split(',')] for l in txt[0].split('*NODE')[1].split('\n') if l.count(',')==3]); E=[np.array([[int(v) for v in l.split(',')] for l in s.split('\n')[1:] if l.count(',')==2]) for s in txt[1:]]; NX=N[:,1:]; print('read back: nodes',len(N),'branches',len(E),'unique element ids',len(np.unique(np.concatenate(E)[:,0]))==sum(map(len,E)),'box',NX.min(0).round(3),NX.max(0).round(3))
el=np.concatenate(E); C=(NX[el[:,1]-1]+NX[el[:,2]-1])/2; own=np.repeat(np.arange(n),[len(e) for e in E]); tr=np.zeros(len(el),bool); s0=np.r_[0,np.cumsum([len(e) for e in E])]
for k,b in enumerate(B): a,e=bb.trimmed(b); tr[s0[k]+a:s0[k]+e]=True
kt=cKDTree(X); d,j=kt.query(C,workers=-1); f=X[T]; nrm=np.cross(f[:,1]-f[:,0],f[:,2]-f[:,0]); vn=np.zeros_like(X); [np.add.at(vn,T[:,q],nrm) for q in range(3)]
side=((C-X[j])*vn[j]).sum(1); sg=np.sign(np.median(side)); print('centerline points on the wrong side of the wall: %d of %d'%((side*sg<=0).sum(),len(C)),'| closest to the wall %.2f um'%d.min())
di=2*d; m=np.array([di[s0[k]:s0[k+1]][tr[s0[k]:s0[k+1]]].mean() for k in range(n)]); r=m/D; print('diameter the code will report / design: pct 1/5/50/95/99',np.percentile(r,[1,5,50,95,99]).round(3),'within 5%%: %d, within 10%%: %d of %d'%((abs(r-1)<.05).sum(),(abs(r-1)<.1).sum(),n)); np.save('code_diam.npy',di)
