import sys,subprocess,numpy as np; sys.path.insert(0,'..'); from surf import load; import build as bb
X,T=load('../final/Hernandez_Fig1_v2_fine.surf')[:2]; rng=np.random.default_rng(1); t=T[rng.choice(len(T),300000,False)].astype(int); e=X[t].astype(float); w=np.linalg.norm(np.cross(e[:,1]-e[:,0],e[:,2]-e[:,0]),axis=1); P=e[:,0]; P.tofile('codetest/pts.bin'); B=bb.B; D=np.array([b['D'] for b in B]); n=len(B)
k=bb.KD.query(P,k=60); d=P[:,None]-bb.C[k[1]]; s=(d*bb.T[k[1]]).sum(2); q=np.sqrt(np.maximum((d**2).sum(2)-s*s,0))/bb.R[k[1]]+10*(abs(s)>.8); true=bb.own[k[1][np.arange(len(P)),q.argmin(1)]]
deck='codetest/Branch_InputDeck.csv'; keep=open(deck).read()
try:
    for f in (0,.25,.5,.75,1):
        open(deck,'w').write('BranchID,trimStart,trimEnd,sign,flowFrac\n'+''.join('%d,%.3f,%.3f,0,%.4f\n'%(i+1,f*b['ta'],f*b['tb'],b['frac']) for i,b in enumerate(B)))
        r=subprocess.run([r'D:\Mithun_Files\Hernandez_Fig1_network\v2\post\codetest\test.exe','pts.bin','out.bin'],cwd='codetest',capture_output=True,text=True); assert r.returncode==0,r
        o=np.fromfile('codetest/out.bin').reshape(-1,2); b=o[:,0].astype(int)-1; far=o[:,1]>.75*D[b]; bad=b!=true; A=np.bincount(b,w,n); F=np.bincount(b,w*far,n)/np.maximum(A,1e-9)
        print('trim x%.2f: area on the wrong branch %.1f%%, far %.1f%%; per branch, far share of its area median %.2f p90 %.2f, branches over 20%%: %d, with no wall: %d'%(f,100*(w*bad).sum()/w.sum(),100*(w*far).sum()/w.sum(),np.median(F),np.percentile(F,90),(F>.2).sum(),(A==0).sum()))
finally: open(deck,'w',newline='').write(keep)
