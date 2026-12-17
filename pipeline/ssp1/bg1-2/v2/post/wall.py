import sys,subprocess,numpy as np; sys.path.insert(0,'..'); from surf import load; import build as bb
X,T=load('../final/Hernandez_Fig1_v2_fine.surf')[:2]; rng=np.random.default_rng(0); P=X[rng.choice(len(X),300000,False)].astype(float); P.tofile('codetest/pts.bin'); B=bb.B; D=np.array([b['D'] for b in B]); k=bb.KD.query(P,k=60)
t=P[:,None]-bb.C[k[1]]; s=(t*bb.T[k[1]]).sum(2); q=np.sqrt(np.maximum((t**2).sum(2)-s*s,0))/bb.R[k[1]]+10*(abs(s)>.8); true=bb.own[k[1][np.arange(len(P)),q.argmin(1)]]
for a in ([],['1']):
    r=subprocess.run([r'D:\Mithun_Files\Hernandez_Fig1_network\v2\post\codetest\test.exe','pts.bin','out.bin',*a],cwd='codetest',capture_output=True,text=True); print(r.stdout,r.stderr)
    o=np.fromfile('codetest/out.bin').reshape(-1,2); b=o[:,0].astype(int)-1; as_=b>=0; far=as_&(o[:,1]>.75*D[b]); wrong=as_&(b!=true); print('trims as in the deck' if not a else 'no trims','| wall points with a branch %.1f%%'%(100*as_.mean()),'| far from it (over 1.5 radii) %.1f%%'%(100*far.mean()),'median distance of those %.1f um'%(np.median(o[far,1]) if far.any() else 0),'| not the branch they lie on %.1f%%'%(100*wrong.mean()),'of which not far %.1f%%'%(100*(wrong&~far).mean()))
