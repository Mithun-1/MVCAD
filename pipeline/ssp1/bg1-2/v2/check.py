"""independent checks of the v2 mesh, from the INP file itself"""
import sys,time,numpy as np; sys.path.insert(0,'../cfd_model/verify_cfd'); from selfint import find_intersections; from surf import load
t0=time.time(); log=lambda *a: print('%5.0fs'%(time.time()-t0),*a,flush=True)
p=sys.argv[1]; b=open(p+'.inp','rb').read(); i=b.index(b'*NODE\n')+6; j=b.index(b'******* E'); X=np.array(b[i:j].replace(b',',b' ').split(),float).reshape(-1,4); assert (X[:,0]==np.arange(1,len(X)+1)).all(); X=X[:,1:]
T=[]; k=j
while True:
    k=b.find(b'*ELEMENT',k)
    if k<0: break
    s=b.index(b'\n',k)+1; e=min(z for z in (b.find(b'*ELEMENT',s),b.find(b'*NSET',s)) if z>0); A=np.array(b[s:e].replace(b',',b' ').split(),np.int64).reshape(-1,4); T.append(A); k=e
E=np.concatenate(T); assert (E[:,0]==np.arange(1,len(E)+1)).all(); T=E[:,1:]-1; pieces=len(T); sets=[z.split(b'\n',1) for z in b[b.index(b'*NSET'):].split(b'*NSET,NSET=')[1:]]; op=[(z[0].decode().strip(),np.array(z[1].replace(b',',b' ').split(),int)-1) for z in sets]; del b,E
log('nodes',len(X),'triangles',len(T),'openings',len(op),'all nodes used',len(np.unique(T))==len(X),'range',X.min(0),X.max(0))
S=load(p+'.surf'); log('largest difference from the kernel output',abs(S[0]-X).max()); del S
n=len(X); a=T.ravel(); c=np.roll(T,-1,1).ravel(); key=np.minimum(a,c)*n+np.maximum(a,c); sg=np.where(a<c,1,-1); o=np.argsort(key); key=key[o]; sg=sg[o]; u,s,cnt=np.unique(key,return_index=True,return_counts=True); su=np.add.reduceat(sg,s); log('sides used once/twice/more',(cnt==1).sum(),(cnt==2).sum(),(cnt>2).sum(),'sides with wrong orientation',((cnt==2)&(su!=0)).sum())
bd=np.c_[u[cnt==1]//n,u[cnt==1]%n]; rim=np.unique(bd); R=np.concatenate([v for _,v in op]); log('open sides',len(bd),'rim nodes',len(rim),'same nodes as the opening sets',np.array_equal(np.sort(R),rim)); le=np.linalg.norm(X[u//n]-X[u%n],axis=1); log('triangle side mean %.3f, 1/50/99/100%% %s, share over 0.4056: %.3f'%(le.mean(),np.percentile(le,[1,50,99,100]).round(3),(le>.4056).mean())); del key,sg,o,u,s,cnt,su,le
BOX=[580,377,580]; off=0; rd=[]
for nm,v in op:
    f=nm.split('_')[1]; k='XYZ'.index(f[0]); w=BOX[k] if 'max' in f else 0; off=max(off,abs(X[v,k]-w).max()); P=np.delete(X[v],k,1); q=P-P.mean(0); r=np.linalg.norm(q,axis=1); rd.append(r.max()/r.min())
log('rim distance from its face, max',off,'| roundness max/min radius: median %.4f worst %.4f'%(np.median(rd),max(rd)))
N=np.cross(X[T[:,1]]-X[T[:,0]],X[T[:,2]]-X[T[:,0]]); rimT=np.isin(T,rim).any(1); tilt=[]
P,tested,_=find_intersections(X,T); log('self-intersecting triangle pairs',len(P),'tested',tested)
if len(P): print(X[T[P]].mean((1,2)).round(1).tolist()[:20])
