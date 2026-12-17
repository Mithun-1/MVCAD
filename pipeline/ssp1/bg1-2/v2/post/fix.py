import sys,subprocess,time,numpy as np; sys.path.insert(0,'..'); from surf import load; import build as bb
X,T=load('../final/Hernandez_Fig1_v2_fine.surf')[:2]; rng=np.random.default_rng(1); t=T[rng.choice(len(T),300000,False)].astype(int); e=X[t].astype(float); w=np.linalg.norm(np.cross(e[:,1]-e[:,0],e[:,2]-e[:,0]),axis=1); P=e[:,0]; P.tofile('codetest/pts.bin'); B=bb.B; D=np.array([b['D'] for b in B]); n=len(B)
k=bb.KD.query(P,k=60); d=P[:,None]-bb.C[k[1]]; s=(d*bb.T[k[1]]).sum(2); q=np.sqrt(np.maximum((d**2).sum(2)-s*s,0))/bb.R[k[1]]+10*(abs(s)>.8); true=bb.own[k[1][np.arange(len(P)),q.argmin(1)]]
for v in ('now','fix'):
    t0=time.time(); r=subprocess.run([r'D:\Mithun_Files\Hernandez_Fig1_network\v2\post\codetest\test_%s.exe'%v,'pts.bin','out.bin'],cwd='codetest',capture_output=True,text=True); assert r.returncode==0,r
    o=np.fromfile('codetest/out.bin').reshape(-1,2); b=o[:,0].astype(int)-1; on=b>=0; bad=on&(b!=true); A=np.bincount(b[on],w[on],n); F=np.bincount(b[bad],w[bad],n)/np.maximum(A,1e-9)
    print(v,'%.0f s'%(time.time()-t0),'| wall area given to a branch %.1f%%, to the wrong one %.2f%%'%(100*w[on].sum()/w.sum(),100*w[bad].sum()/w.sum()),'| branches with over 10%% / 20%% of their area from elsewhere: %d / %d'%((F>.1).sum(),(F>.2).sum()),'| branches with no wall',(A==0).sum())
z=np.where(A==0)[0]; print([(i+1,round(B[i]['L'],1),round(D[i],1),B[i]['ta'],B[i]['tb'],bb.trimmed(B[i])) for i in z],'mean share of own wall kept',(1-F).mean().round(3))
L=np.array([b['L'] for b in B]); print('branches shorter than 8 um',(L<8).sum(),'trims cut to 60%',sum(b['ta']+b['tb']>.595 for b in B))
