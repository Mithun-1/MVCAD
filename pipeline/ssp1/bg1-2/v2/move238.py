"""opening 238 moved away from opening 23 on the x = 580 face, after smooth.py. Smallest-bending displacement of the vessel end and its two branches; every other vessel stays exactly as it was.
work/v2_model_before238.npz (the smooth.py output) -> work/v2_model.npz"""
import sys,numpy as np; from scipy.spatial import cKDTree
DZ=float(sys.argv[1]); LEN=float(sys.argv[2]); KEEP=float(sys.argv[3]); M=dict(np.load('work/v2_model_before238.npz')); P=M['P'].copy(); P1=M['P'].copy(); off,runs,J,D=M['off'],M['runs'],M['J'],M['D']
pr=np.zeros(len(P)); cu=np.repeat(np.arange(len(off)-1),np.diff(off))
for c,a,b,q in runs: pr[off[c]+a:off[c]+b+1]=np.maximum(pr[off[c]+a:off[c]+b+1],D[q]/2)
c,e=M['open'][237]; j=[int(x[0]) for x in J if x[1]==c and x[2]==115][0]; mem=[(int(x[1]),int(x[2])) for x in J if x[0]==j]; print('junction',j,'vessels',[(a+1,s,off[a+1]-off[a]-1) for a,s in mem])
arms=[np.arange(off[c]+115,off[c+1])]   # stub, junction first
for a,s in mem:
    i=np.arange(off[a],off[a+1]); arms.append(i[:s+1][::-1] if s>0 else i)
arms=[arms[0]]+[(lambda i,l:i[:np.searchsorted(l,LEN)+1])(i,np.r_[0,np.cumsum(np.linalg.norm(np.diff(P[i],axis=0),axis=1))]) for i in arms[1:]]; print('arms',[len(a) for a in arms])
# unknown dz: one per point, junction shared
n=1+sum(len(a)-1 for a in arms); idx=[]; k=1
for a in arms: idx.append(np.r_[0,np.arange(k,k+len(a)-1)]); k+=len(a)-1
A=np.zeros((n,n)); g=np.zeros(n)
def q(ids,co,w,t=0.): co=np.array(co,float); A[np.ix_(ids,ids)]+=w*np.outer(co,co); g[ids]+=w*t*co
for a,i in zip(arms,idx):
    h=np.linalg.norm(np.diff(P[a],axis=0),axis=1).mean()
    for m in range(1,len(i)-1): q([i[m-1],i[m],i[m+1]],[1,-2,1],1/h**3)
    for m in range(len(i)): q([i[m]],[1],KEEP*h)
t=np.r_[idx[0],idx[0]]; s0,s1=idx[0],idx[2 if mem[1][0]==c else 1]; q([s0[1],0,s1[1]],[1,-2,1],1/1.2**3)   # stub runs on smoothly into vessel 20
q([idx[0][-1]],[1],1e6,DZ); q([idx[0][-2]],[1],1e6,DZ)
for i in idx[1:]: q([i[-1]],[1],1e6); q([i[-2]],[1],1e6)
z=np.linalg.solve(A,g)
for a,i in zip(arms,idx): P[a,2]=P1[a,2]+z[i]
for a,s in mem: P[off[a]+s]=P[arms[0][0]]
print('junction moved %.2f, opening moved %.2f'%(z[0],z[idx[0][-1]])); ch=np.unique(np.concatenate(arms)); T=cKDTree(P)
w=[]
for v in ch:
    for u in T.query_ball_point(P[v],40):
        if cu[u] not in [a for a,_ in mem]: w.append((np.linalg.norm(P[u]-P[v])-pr[u]-pr[v],np.linalg.norm(P1[u]-P1[v])-pr[u]-pr[v],cu[u]+1,cu[v]+1,P[v].round().tolist()))
w.sort(key=lambda r:r[0]); seen=[]; 
for r in w:
    if (r[2],r[3]) not in seen: seen.append((r[2],r[3])); print('wall gap %.1f (was there %.1f) vessel %d to %d at %s'%r)
    if len(seen)==5: break
d=np.linalg.norm(P-P1,axis=1); print('points moved',int((d>1e-6).sum()),'of',len(P)); O=P[off[c+1]-1]; print('opening now at',O.round(3)); r1,r2=D[318]/2,10.226; print('space between the rims in z %.2f um'%((O[2]-r1)-(410.495+r2)))
def perp(i): 
    t=np.gradient(P1[i],axis=0); t/=np.linalg.norm(t,axis=1)[:,None]; v=P[i]-P1[i]; return np.linalg.norm(v-(v*t).sum(1)[:,None]*t,axis=1)
for a in arms: p=perp(a); x=P[a][:,0]<570.5; print('sideways shift inside the image, max %.1f'%p[x].max(),'over 2 um for %.0f um'%((p>2)&x).sum())
M['P']=P; M['open_xyz']=M['open_xyz'].copy(); M['open_xyz'][237]=O; np.savez('work/v2_model.npz',**M)
