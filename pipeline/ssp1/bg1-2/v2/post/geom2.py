import re,subprocess,os,shutil,numpy as np
S='D:/Mithun_Files/CudaDevelopment/NetworkCode_Cuda/'; os.makedirs('codetest/g2',exist_ok=True); [shutil.copy(S+f,'codetest/g2/') for f in ('Geom2_Centmesh','Branch_InputDeck.csv','post_input3d.dat11')]
X=[];T=[];m=0
for l in open(S+'Geom2'):
    if l[0]=='*': m=1 if l.upper().startswith('*NODE') else 2 if 'CPS3' in l.upper() else 0; continue
    if m==1 and l.count(',')==3: X.append([float(v) for v in l.split(',')])
    elif m==2 and l.count(',')==3: T.append([int(v) for v in l.split(',')])
X=np.array(X);T=np.array(T); P=X[np.argsort(X[:,0])][:,1:]; print('Geom2',len(P),'nodes',len(T),'triangles'); P=P[np.unique(T[:,1:])-1]; P.tofile('codetest/g2/pts.bin'); r=subprocess.run([os.path.abspath('codetest/test.exe'),'pts.bin','out.bin'],cwd='codetest/g2',capture_output=True,text=True); print(r.stdout,r.stderr)
o=np.fromfile('codetest/g2/out.bin').reshape(-1,2); b=o[:,0].astype(int); med=np.array([np.median(o[b==k,1]) if (b==k).any() else 0 for k in range(b.max()+1)]); far=o[:,1]>1.5*med[b]; print('wall points farther than 1.5 x the usual distance of their branch: %.1f%%'%(100*far.mean()),'median distance of those',np.median(o[far,1]).round(1))
