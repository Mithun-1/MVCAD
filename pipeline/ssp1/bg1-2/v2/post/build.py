"""centerline mesh + Branch_InputDeck.csv + post_input3d.dat11 + Branch_Map.csv for NetworkCode_Cuda from the v2 model and its 1D flow"""
import pickle,sys,numpy as np,numba as nb
from scipy.spatial import cKDTree
H=1.0; DX=580/1440; LS=5.2; MMHG=133.322
N=pickle.load(open('../flow/work/net_lab.pkl','rb')); Z=pickle.load(open('../flow/work/new.pkl','rb')); S=N['S']; nS=len(S); Q=np.array(Z['Q'],float); M=np.load('../work/v2_model.npz'); cls=np.array(Z['cls']).astype('<U1'); op=N['open']; PN=np.array(Z['P'],float)   # mmHg at nodes
STEP=[8,12,17,24]; D=np.array([s['D'] for s in S]); lab=np.array(['C' if c=='-' else c+str(1+int(np.searchsorted(STEP,d,side='right'))) for c,d in zip(cls,D)])
rank={**{'A%d'%k:5-k for k in range(1,6)},'C':5,**{'V%d'%k:5+k for k in range(1,6)}}; order=sorted(range(nS),key=lambda i:(rank[lab[i]],S[i]['old']))   # A5..A1, capillaries, V1..V5
deg={}; 
for i,s in enumerate(S): deg.setdefault(s['a'],[]).append(i); deg.setdefault(s['b'],[]).append(i)
B=[]   # per branch, along the flow
for i in order:
    s=S[i]; p=s['P']; u,v=s['a'],s['b']
    if Q[i]<0: p=p[::-1]; u,v=v,u
    t=np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]; n=max(10,int(round(t[-1]/H))); g=np.linspace(0,t[-1],n+1); x=np.c_[[np.interp(g,t,p[:,k]) for k in range(3)]].T
    def trim(nd):
        if nd in op: return 0.
        return max(D[j] for j in deg[nd] if j!=i)/2+1.5 if len(deg[nd])>1 else 0.   # past the wall of the widest vessel it meets, plus half the rounding
    a,b=trim(u),trim(v); L=t[-1]; k=min(1.,.6*L/max(a+b,1e-9)); B.append(dict(i=i,x=x,n=n,u=u,v=v,ta=round(a*k/L,3),tb=round(b*k/L,3),L=L,D=D[i],Q=abs(Q[i])*1e18))
B[977]['ta']=B[977]['tb']=.1   # 5.8 um capillary between two junctions: longer trims leave it no wall
def trimmed(b): n=b['n']; a=int(np.floor(b['ta']*n+.5)); e=int(np.floor(b['tb']*n+.5)); return a,n-e
# what the code's flow-rate face would collect at each element: Poiseuille flow in every vessel, sampled the way Post_FlowRate.cu does it
C=np.concatenate([.5*(b['x'][1:]+b['x'][:-1]) for b in B]); T=np.concatenate([np.diff(b['x'],axis=0) for b in B]); T/=np.linalg.norm(T,axis=1)[:,None]; R=np.concatenate([np.full(b['n'],b['D']/2) for b in B]); own=np.concatenate([np.full(b['n'],k) for k,b in enumerate(B)]); VM=np.array([2*b['Q']/(np.pi*(b['D']/2)**2) for b in B]); st=np.r_[0,np.cumsum([b['n'] for b in B])]; KD=cKDTree(C)
@nb.njit(cache=True)
def vel(x,y,z,c,t,r,o,vm):   # velocity at a point: the vessel it lies deepest in, or none
    b=1.; k=-1
    for j in range(len(c)):
        ax=x-c[j,0]; ay=y-c[j,1]; az=z-c[j,2]; s=ax*t[j,0]+ay*t[j,1]+az*t[j,2]
        if abs(s)>.75: continue
        q=(ax*ax+ay*ay+az*az-s*s)/(r[j]*r[j])
        if q<b: b=q; k=j
    if k<0: return False,0.,0.
    w=vm[o[k]]*(1-b); return True,w*t[k,0],w*t[k,2]
@nb.njit(cache=True)
def face(p,tx,tz,d,c,t,r,o,vm,h,nym):
    n=np.sqrt(tx*tx+tz*tz)
    if n<=0: tx,tz=1.,0.
    else: tx/=n; tz/=n
    nx,nz=tz,-tx; w=vel(p[0],p[1],p[2],c,t,r,o,vm); tot=w[1]*tx+w[2]*tz; ny=int(d/h)+5; im=int(np.floor(p[1]/h+.5)); lo=max(1,int(im-.5*ny)); hi=min(nym,int(im+.5*ny))
    for i2 in range(lo,hi+1):
        w=vel(p[0],(i2-.5)*h,p[2],c,t,r,o,vm); tot+=w[1]*tx+w[2]*tz
    for sg in (-1.,1.):
        for i1 in range(1,int(d/h)+11):
            x=p[0]+i1*sg*nx*h; z=p[2]+i1*sg*nz*h
            if not vel(x,p[1],z,c,t,r,o,vm)[0]: break
            for i2 in range(lo,hi+1):
                w=vel(x,(i2-.5)*h,z,c,t,r,o,vm); tot+=w[1]*tx+w[2]*tz
    return tot*h*h
for k,b in enumerate(B):
    a,e=trimmed(b); n=e-a; assert n>=1; m=np.arange(n); m=m if n<=24 else np.unique(np.linspace(0,n-1,24).round().astype(int)); best=None
    for j in m:
        if n>4 and (j<1 or j>n-2): continue
        g=st[k]+a+j; l=max(a,a+j-1)+st[k]; h=min(e-1,a+j+1)+st[k]; tt=C[h]-C[l]
        if h==l: tt=T[g]
        q=np.array(KD.query_ball_point(C[g],1.5*b['D']+12.)); f=face(C[g],tt[0],tt[2],b['D'],C[q],T[q],R[q],own[q],VM,DX,936)/b['Q']; tilt=abs(tt[1])/np.linalg.norm(tt); s=abs(f-1)+.02*abs((j+1)/n-.5)+(.05*tilt)
        if best is None or s<best[0]: best=(s,j,f,tilt)
    s,j,f,tilt=best; fr=(j+1)/n; fr=round(fr,4); assert max(0,min(n-1,int(np.floor(fr*n+.5))-1))==j; b.update(frac=fr,face=f,tilt=tilt,jface=a+j)
pickle.dump(dict(B=B,lab=lab,order=order),open('branches.pkl','wb')); F=np.array([b['face'] for b in B]); TL=np.array([b['tilt'] for b in B])
print('branches',len(B),'elements',st[-1],'length mm %.2f'%(sum(b['L'] for b in B)/1e3),'| trimmed part of the length %.2f'%(sum((trimmed(b)[1]-trimmed(b)[0])/b['n']*b['L'] for b in B)/sum(b['L'] for b in B)),'| fewest elements left',min(trimmed(b)[1]-trimmed(b)[0] for b in B))
for lo,hi in ((.95,1.05),(.9,1.1),(.8,1.2),(.5,1.5)): print('flow face within %.0f%%: %d of %d'%(100*(hi-1),((F>lo)&(F<hi)).sum(),len(F)))
print('face value, 1/5/25/50/75/95/99%%',np.percentile(F,[1,5,25,50,75,95,99]).round(2),'| steeper than 45 deg at the face',(TL>.707).sum()); w=np.array([l[0]!='C' for l in lab[order]]); print('arterioles and venules within 10%%: %d of %d'%((abs(F[w]-1)<.1).sum(),w.sum()))
