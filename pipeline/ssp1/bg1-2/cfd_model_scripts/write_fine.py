"""export and check a very large wall mesh: python write_fine.py IN.npz OUTPREFIX REF_openings.csv"""
import sys,csv,gc,time,numpy as np; import scipy.sparse as sp; from scipy.sparse.csgraph import connected_components; from collections import Counter; from refine import edge_table
t0=time.time()
def log(*a): print('%5.0fs'%(time.time()-t0),*a,flush=True)
src,out,ref=sys.argv[1:4]; d=np.load(src); X,T=d['X'],d['T'].astype(np.int32); n=len(X); m=len(T); BOX=np.array([579,579,381.])
E,Ue,cnt,o,first=edge_table(T,n); log('triangles',m,'nodes',n,'edges',len(Ue),'sides used once/twice/more',(cnt==1).sum(),(cnt==2).sum(),(cnt>2).sum())
# orientation: the two uses of every inner side must run in opposite directions
s=o[first]; k=cnt==2; s2=o[first[k]+1]; a1=T[s[k]%m,s[k]//m]; a2=T[s2%m,s2//m]; log('sides used twice in the same direction',(a1==a2).sum()); del a1,a2,s2
L=np.empty(len(Ue)); 
for q in range(0,len(Ue),5000000): L[q:q+5000000]=np.linalg.norm(X[Ue[q:q+5000000,0]]-X[Ue[q:q+5000000,1]],axis=1)
log('edge length pct 0/1/5/50/95/99/99.9/100',np.percentile(L,[0,1,5,50,95,99,99.9,100]).round(3),'mean',L.mean().round(3),'share above 0.4056',(L>.4056).mean().round(3),'above 0.54',(L>.54).mean().round(4)); del L
g=sp.coo_matrix((np.ones(len(Ue),np.int8),(Ue[:,0],Ue[:,1])),shape=(n,n)).tocsr(); nc,lab=connected_components(g,directed=False); comp=lab[T[:,0]]; size=np.bincount(comp); order=np.argsort(-size); rk=np.empty(nc,int); rk[order]=np.arange(nc); comp=rk[comp]; log('pieces',nc,size[order],'Euler',[int((rk[lab]==p).sum()-(rk[lab[Ue[:,0]]]==p).sum()+(comp==p).sum()) for p in range(nc)]); del g
used=np.zeros(n,bool); used[T.ravel()]=True; log('unused nodes',(~used).sum(),'outside box',((X<-1e-6)|(X>BOX+1e-6)).any(1).sum())
# quality and folds
mn=180.; mx=0.; nb10=0; nb150=0; qs=[]; N=np.empty((m,3),np.float32)
for q in range(0,m,2000000):
    P=X[T[q:q+2000000]]; e=np.roll(P,-1,1)-P; l=np.linalg.norm(e,axis=2); c=-(e*np.roll(e,1,1)).sum(2)/(l*np.roll(l,1,1)); A=np.degrees(np.arccos(np.clip(c,-1,1))); lo=A.min(1); hi=A.max(1); mn=min(mn,lo.min()); mx=max(mx,hi.max()); nb10+=(lo<10).sum(); nb150+=(hi>150).sum(); c=np.cross(e[:,0],e[:,1]); ar=np.linalg.norm(c,axis=1); N[q:q+2000000]=c/ar[:,None]; qs.append(2*np.sqrt(3)*ar/(l**2).sum(1))
qs=np.concatenate(qs); log('min angle',round(float(mn),2),'max angle',round(float(mx),1),'under 10 deg',nb10,'over 150 deg',nb150,'quality pct 0/.1/1/50',np.percentile(qs,[0,.1,1,50]).round(3))
tr1=o[first[k]]%m; tr2=o[first[k]+1]%m; turn=np.empty(len(tr1),np.float32)
for q in range(0,len(tr1),5000000): turn[q:q+5000000]=np.degrees(np.arccos(np.clip((N[tr1[q:q+5000000]]*N[tr2[q:q+5000000]]).sum(1),-1,1)))
log('edges turning more than 30/60/90/120 deg',[(turn>z).sum() for z in (30,60,90,120)],'max',turn.max().round(1)); del turn,tr1,tr2
vol=0.
for q in range(0,m,2000000): P=X[T[q:q+2000000]]; vol+=np.einsum('ij,ij->i',P[:,0],np.cross(P[:,1],P[:,2])).sum()/6
log('open-mesh volume',round(vol,1))
# openings
w=o[first[cnt==1]]; t=w%m; c=w//m; b=np.c_[T[t,c],T[t,(c+1)%3]]; own=comp[t]; nxt=dict(zip(b[:,0].tolist(),b[:,1].tolist())); assert len(nxt)==len(b); left=set(nxt); rows=[]; po={int(u):int(v) for u,v in zip(b[:,0],own)}
while left:
    v=[next(iter(left))]; left.discard(v[0])
    while nxt[v[-1]]!=v[0]: v.append(nxt[v[-1]]); left.discard(v[-1])
    P=X[v]; e,kx,j=min((abs(P[:,kk]-ww).max(),kk,jj) for kk in range(3) for jj,ww in enumerate((0,BOX[kk]))); P=P.copy(); P[:,kx]=BOX[kx]*j; X[v]=P; cen=P.mean(0); Q=np.roll(P,-1,0); ar=np.linalg.norm(np.cross(P-cen,Q-cen).sum(0))/2; r=np.linalg.norm(P-cen,axis=1); rows.append(dict(v=v,face='XYZ'[kx]+('max' if j else 'min'),cen=cen,area=ar,d=2*np.sqrt(ar/np.pi),rmin=r.min(),rmax=r.max(),off=e,piece=po[v[0]]+1,n=len(v)))
R=list(csv.DictReader(open(ref))); from scipy.spatial import cKDTree; dd,ii=cKDTree(np.array([r['cen'] for r in rows])).query(np.array([[float(r[z]) for z in ('x_um','y_um','z_um')] for r in R])); assert len(set(ii))==len(rows)==len(R); rows=[rows[z] for z in ii]   # same numbering as the R3 file
log('openings',len(rows),'max distance from face',max(r['off'] for r in rows),'roundness pct 50/95/max',np.percentile([r['rmax']/r['rmin'] for r in rows],[50,95,100]).round(4),'nodes per ring',min(r['n'] for r in rows),max(r['n'] for r in rows)); log('against the R3 openings: centre shift max',dd.max().round(3),'diameter change max',max(abs(r['d']-float(q['diameter_um'])) for r,q in zip(rows,R)).round(3),'face or piece changed',sum(r['face']!=q['face'] or r['piece']!=int(q['piece']) for r,q in zip(rows,R))); print(Counter(r['face'] for r in rows))
fk={u:'XYZ'.index(r['face'][0]) for r in rows for u in r['v']}; a=np.array([abs(N[tt,fk[int(u)]]) for tt,u in zip(t,b[:,0])]); log('wall tilt at openings, deg: median/p99/max',np.degrees(np.arcsin(np.percentile(a,[50,99,100]))).round(2)); del E,Ue,cnt,o,first,N; gc.collect()
np.savez(out+'.npz',X=X,T=T,comp=comp.astype(np.int8))
with open(out+'_openings.csv','w',newline='') as f:
    w=csv.writer(f); w.writerow(['opening','face','x_um','y_um','z_um','diameter_um','area_um2','piece','ring_nodes'])
    for kk,r in enumerate(rows): w.writerow([kk+1,r['face'],*(round(float(z),3) for z in r['cen']),round(float(r['d']),3),round(float(r['area']),3),r['piece'],r['n']])
def block(f,first,A,fmt):
    for q in range(0,len(A),200000): B=A[q:q+200000].tolist(); f.write(''.join([fmt%(first+q+i,*z) for i,z in enumerate(B)]))
with open(out+'.inp','w',newline='\n',buffering=1<<24) as f:
    f.write('*Heading\n Hernandez Fig 1 network, surface mesh, units um\n*NODE\n'); block(f,1,X,'%d, %.8g, %.8g, %.8g\n'); f.write('******* E L E M E N T S *************\n'); kk=1
    for p in range(nc): Q=T[comp==p]+1; f.write(f'*ELEMENT, type=CPS3, ELSET=Surface{p+1}\n'); block(f,kk,Q,'%d, %d, %d, %d\n'); kk+=len(Q)
    for q,r in enumerate(rows): f.write(f'*NSET,NSET=Opening{q+1}_{r["face"]}\n'); v=[x+1 for x in r['v']]; f.write('\n'.join(', '.join(map(str,v[a:a+10]))+', ' for a in range(0,len(v),10))+'\n')
log('written')
