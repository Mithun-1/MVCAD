"""round the creases where vessels join: rolling-ball fillet of nominal radius RHO between the analytic tubes, applied as a displacement of the mesh.
python fillet.py IN.npz OUT.npz [RHO] [rho_overrides.json]"""
import sys,json,pickle,numpy as np,numba as nb; from collections import defaultdict; from scipy.spatial import cKDTree; import scipy.sparse as sp; from scipy.sparse.csgraph import connected_components
BOX=np.array([579,579,381.])
def load_tubes():
    g=pickle.load(open('../work/geom10.pkl','rb')); cj=json.load(open('../work/curves.json')); PT=np.array(cj['points']); XM=g['X'][:,::-1]+10; V=[]
    for k,c in enumerate(g['C']):
        P=XM[c]; s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(P,axis=0),axis=1))]; n=cj['curves'][k]; Q=PT[n['nodes']]; i=cKDTree(P).query(Q)[1]; i=np.maximum.accumulate(i); sn=s[i]; d=np.array(n['d'],float); mid=(sn[1:]+sn[:-1])/2; r=np.interp(s,mid,d[1:]/2) if len(mid)>1 else np.full(len(s),d[-1]/2); V.append((P,r,s))
    return g,refine(V)
def refine(V,mesh='../build/t10_g.npz',cache='../build/profile.npz'):
    """radius along each vessel measured on the CAD mesh (clean wall only), smoothed over 1.5 um"""
    import os; from scipy.ndimage import gaussian_filter1d
    if not os.path.exists(cache):
        X=np.load(mesh)['X']; tr=cKDTree(X); n=len(X); D1=np.full(n,9e9); D2=np.full(n,9e9); O=np.full(n,-1); SS=np.zeros(n); DC=np.zeros(n)
        for k,(P,r,s) in enumerate(V):
            I=np.unique(np.concatenate(tr.query_ball_point(P,r*1.15+2.))).astype(int); o=np.empty((len(I),2)); dist2(X[I],P,r,s,o); d=o[:,0]; b=d<D1[I]; D2[I]=np.where(b,D1[I],np.minimum(D2[I],d)); D1[I]=np.where(b,d,D1[I]); O[I]=np.where(b,k,O[I]); SS[I]=np.where(b,o[:,1],SS[I])
        out=[]; W=[]
        for k,(P,r,s) in enumerate(V):
            m=(O==k)&(D2>1.)&(abs(D1)<1.6); q=np.round(SS[m]).astype(int); d=D1[m]; N=int(np.ceil(s[-1]))+1; off=np.full(N,np.nan)
            o=np.argsort(q); q=q[o]; d=d[o]; u,st=np.unique(q,return_index=True); 
            for a,b,z in zip(u,st,np.r_[st[1:],len(q)]): 
                if z-b>=5: off[min(a,N-1)]=np.median(d[b:z])
            ok=np.isfinite(off); off=np.interp(np.arange(N),np.where(ok)[0],off[ok]) if ok.any() else np.zeros(N); nr=np.interp(np.arange(N),s,r)+off; nr=gaussian_filter1d(nr,1.5,mode='nearest'); out.append(np.interp(s,np.arange(N),nr)); W.append(ok.mean())
        np.savez(cache,R=np.concatenate(out)); print('profile measured on the mesh; share of stations with clean wall, mean',np.mean(W).round(2),'change pct 1/50/99',np.percentile(np.concatenate(out)-np.concatenate([v[1] for v in V]),[1,50,99]).round(3))
    R=np.load(cache)['R']; o=0; Z=[]
    for P,r,s in V: Z.append((P,R[o:o+len(r)].copy(),s)); o+=len(r)
    return Z
@nb.njit(cache=True)
def near(x,P,R,S):
    """signed distance to a tube, arclength of the closest point, outward normal"""
    bd=1e18; bt=0.; bj=0
    for j in range(len(P)-1):
        ab0=P[j+1,0]-P[j,0]; ab1=P[j+1,1]-P[j,1]; ab2=P[j+1,2]-P[j,2]; L=ab0*ab0+ab1*ab1+ab2*ab2
        t=((x[0]-P[j,0])*ab0+(x[1]-P[j,1])*ab1+(x[2]-P[j,2])*ab2)/max(L,1e-12); t=min(1.,max(0.,t))
        d=(x[0]-P[j,0]-t*ab0)**2+(x[1]-P[j,1]-t*ab1)**2+(x[2]-P[j,2]-t*ab2)**2
        if d<bd: bd=d; bt=t; bj=j
    q=P[bj]+bt*(P[bj+1]-P[bj]); d=np.sqrt(bd); n=(x-q)/max(d,1e-9); return d-(R[bj]+bt*(R[bj+1]-R[bj])),S[bj]+bt*(S[bj+1]-S[bj]),n
@nb.njit(cache=True)
def blend(a,b,na,nb_,rho):
    if a<=b: f=a; n=na
    else: f=b; n=nb_
    if rho<.05 or a>=rho or b>=rho: return f,n,False
    c=na[0]*nb_[0]+na[1]*nb_[1]+na[2]*nb_[2]; c=min(.97,max(-.97,c)); A=rho-a; B=rho-b; la=(A-c*B)/(1-c*c); lb=(B-c*A)/(1-c*c)
    if la<=0 or lb<=0: return f,n,False
    v=la*na+lb*nb_; m=np.sqrt((v**2).sum()); return rho-m,v/max(m,1e-9),True
@nb.njit(cache=True)
def step1(t): t=min(1.,max(0.,t)); return t*t*(3-2*t)
@nb.njit(parallel=True,cache=True)
def evalf(X,off,ent,PP,PR,PS,A0,A1,B0,B1,sc,Lz,rho,f,G,act):
    """lowest blended distance over the pairs listed for each vertex"""
    for i in nb.prange(len(off)-1):
        best=1e9; bn=np.zeros(3); ac=False; x=X[i]
        w=1.
        for k in range(3): w=min(w,step1((min(x[k],(579.,579.,381.)[k]-x[k])-.6)/3.))
        for e in range(off[i],off[i+1]):
            p=ent[e]; a,sa,na=near(x,PP[A0[p]:A1[p]],PR[A0[p]:A1[p]],PS[A0[p]:A1[p]]); b,sb,nb_=near(x,PP[B0[p]:B1[p]],PR[B0[p]:B1[p]],PS[B0[p]:B1[p]])
            r=rho[p]*w*(1-step1((sb-sc[p])/Lz[p])); v,n,t=blend(a,b,na,nb_,r)
            if v<best: best=v; bn=n; ac=t
        f[i]=best; G[i]=bn; act[i]=ac
def pairs(g,V,RHO):
    C=g['C']; inn=defaultdict(list); end=defaultdict(list); ex={int(x['idx'][0]) for x in g['exits']}
    for k,c in enumerate(C):
        for j in (0,len(c)-1):
            if int(c[j]) not in ex: end[int(c[j])].append((k,j))
        for q,i in enumerate(c[1:-1],1): inn[int(i)].append((k,q))
    out=[]; at=defaultdict(list)
    for i,E in end.items():
        o=[(k,q,0) for k,q in inn[i]]; 
        for u,(k,j) in enumerate(E):
            for (k2,q2,_) in o: out.append((i,k,j,k2,q2)); at[k2].append((q2,k,j,i))
            for (k2,j2) in E[u+1:]:
                if k2!=k: out.append((i,k,j,k2,j2))
    for t,L in at.items():      # branches that leave the same trunk close together
        s=V[t][2]
        for u in range(len(L)):
            for v in range(u+1,len(L)):
                (q,k,j,i),(q2,k2,j2,i2)=L[u],L[v]; 
                if k!=k2 and i!=i2 and abs(s[q]-s[q2])<V[k][1][j]+V[k2][1][j2]+RHO: out.append((i,k,j,k2,j2))
    return out
def build(g,V,PA,RHO,over):
    PP=[];PR=[];PS=[];A0=[];A1=[];B0=[];B1=[];sc=[];Lz=[];rho=[]; n=0
    def put(P,R,S):
        nonlocal n; PP.append(P);PR.append(R);PS.append(S); a=n; n+=len(P); return a,n
    for q,(i,kb,jb,ka,ja) in enumerate(PA):
        P,R,S=V[kb]; P,R,S=(P,R,S) if jb==0 else (P[::-1],R[::-1],S[-1]-S[::-1]); Pa,Ra,Sa=V[ka]; w=abs(Sa-Sa[ja])<70; Pa,Ra,Sa=Pa[w],Ra[w],Sa[w]
        gap=np.array([near(p,Pa.copy(),Ra.copy(),Sa.copy())[0] for p in P[S<60]])-R[S<60]; k=np.where(gap>0)[0]; s=S[k[0]] if len(k) else min(S[-1],60.); r=RHO*over.get(q,1.); L=R[0]+2.*r
        w=S<s+L+8; a,b=put(Pa.copy(),Ra.copy(),Sa.copy()); A0.append(a);A1.append(b); a,b=put(P[w].copy(),R[w].copy(),S[w].copy()); B0.append(a);B1.append(b); sc.append(s);Lz.append(L);rho.append(r)
    return [np.vstack(PP),np.concatenate(PR),np.concatenate(PS)]+[np.array(v,np.int64) for v in (A0,A1,B0,B1)]+[np.array(v,float) for v in (sc,Lz,rho)]
def main(inp,out,RHO=3.,over={},ref=None):
    g,V=load_tubes(); PA=pairs(g,V,RHO); D=build(g,V,PA,RHO,over); PP,PR,PS,A0,A1,B0,B1,sc,Lz,rho=D; print('junction pairs',len(PA),'crotch distance pct 50/95/max',np.percentile(sc,[50,95,100]).round(1))
    d=np.load(inp); X=d['X'].copy(); T=d['T']; n=len(X); tree=cKDTree(X); e=np.vstack([T[:,[0,1]],T[:,[1,2]],T[:,[2,0]]]); ent=[[] for _ in range(0)]; vi=[];pi=[]
    adj=sp.coo_matrix((np.ones(len(e),np.int8),(e[:,0],e[:,1])),shape=(n,n)).tocsr(); adj=(adj+adj.T).tocsr()
    for p in range(len(PA)):
        Q=PP[B0[p]:B1[p]]; R=PR[B0[p]:B1[p]]; S=PS[B0[p]:B1[p]]; w=S<=sc[p]+Lz[p]+1; I=np.unique(np.concatenate(tree.query_ball_point(Q[w][::2],R[w][::2]+rho[p]+1.2))).astype(int)
        if not len(I): continue
        a=np.empty(len(I)); b=np.empty(len(I)); dist(X[I],PP[A0[p]:A1[p]],PR[A0[p]:A1[p]],PS[A0[p]:A1[p]],a); dist(X[I],Q,R,S,b); k=(a<rho[p]+.8)&(b<rho[p]+.8)&(np.minimum(a,b)<1.6); I=I[k]
        if not len(I): continue
        m=abs(a[k]-b[k])<.5; _,lab=connected_components(adj[I][:,I],directed=False); keep=np.isin(lab,np.unique(lab[m&(np.minimum(a,b)[k]<.8)])); I=I[keep]; vi.append(I); pi.append(np.full(len(I),p))
    # spots where the CAD surface has a step, a notch or a crease: pull them onto the plain tubes as well
    key=np.sort(e,1); kk=key[:,0].astype(np.int64)*n+key[:,1]; o=np.argsort(kk,kind='stable'); i=np.where(kk[o][:-1]==kk[o][1:])[0]; N=np.cross(X[T[:,1]]-X[T[:,0]],X[T[:,2]]-X[T[:,0]]); N/=np.linalg.norm(N,axis=1,keepdims=True); c=(N[o[i]%len(T)]*N[o[i+1]%len(T)]).sum(1); dm=X[e[o[i[c<np.cos(np.radians(45))]]]].mean(1)
    dd=cKDTree(dm).query(X,distance_upper_bound=4.5)[0]; H=np.where(dd<4.5)[0]
    if ref is not None:       # put a remeshed surface back onto the rounded tubes
        zr=np.load(ref); mr=zr['moved']; rq,ri=cKDTree(zr['X']).query(X); H=np.where(cKDTree(zr['X'][mr]).query(X,distance_upper_bound=4.)[0]<4.)[0]
    np0=len(PA); AP=np.vstack([v[0] for v in V]); AR=np.concatenate([v[1] for v in V]); AC=np.concatenate([np.full(len(v[0]),k) for k,v in enumerate(V)]); off0=np.r_[0,np.cumsum([len(v[0]) for v in V])]; base=len(PP)
    iq0=cKDTree(AP).query(X)[1]; dq,iq=cKDTree(AP).query(X[H],k=60,distance_upper_bound=22); iq=np.where(np.isfinite(dq),iq,0); sd=np.where(np.isfinite(dq),dq-AR[iq],9e9); hv=[];hp=[]
    for j in range(60):
        k=sd[:,j]<3.; hv.append(H[k]); hp.append(np0+AC[iq[k,j]])
    hh=np.unique(np.c_[np.concatenate(hv),np.concatenate(hp)],axis=0); vi.append(hh[:,0]); pi.append(hh[:,1]); print('spots to heal: edges over 45 deg',len(dm),'vertices',len(H))
    PP=np.vstack([PP,AP]); PR=np.r_[PR,AR]; PS=np.r_[PS,np.concatenate([v[2] for v in V])]; z=np.zeros(len(V)); A0=np.r_[A0,base+off0[:-1]]; A1=np.r_[A1,base+off0[1:]]; B0=np.r_[B0,base+off0[:-1]]; B1=np.r_[B1,base+off0[1:]]; sc=np.r_[sc,z]; Lz=np.r_[Lz,z+1]; rho=np.r_[rho,z]
    vi=np.concatenate(vi); pi=np.concatenate(pi); o=np.argsort(vi,kind='stable'); vi=vi[o]; pi=pi[o]; U,st=np.unique(vi,return_index=True); off=np.r_[st,len(vi)].astype(np.int64); ent=pi.astype(np.int64); m=len(U); print('vertices near junctions',m,'entries',len(ent))
    Y=X[U].copy(); f=np.empty(m); G=np.empty((m,3)); act=np.empty(m,bool); ar=(off,ent,PP,PR,PS,A0,A1,B0,B1,sc,Lz)
    evalf(Y,*ar,np.zeros_like(rho),f,G,act); print('tube model against mesh: distance pct 1/5/50/95/99',np.percentile(f,[1,5,50,95,99]).round(3)); bw=(np.minimum(Y,BOX-Y).min(1)>1.5); om=(np.where(np.isfinite(dd[U]),dd[U],9)<4.5)&bw
    Y0=Y.copy(); onb=(np.minimum(abs(Y),abs(Y-BOX))<1e-3).any(1); loc=np.full(n,-1); loc[U]=np.arange(m); sub=adj[U][:,U].tocsr(); deg_in=np.asarray(sub.getnnz(1)); deg=np.asarray(adj[U].getnnz(1)); inner=(deg==deg_in)&~onb; mv=(om>0)&inner
    W=sp.diags(1/np.maximum(deg_in,1))@(sub>0).astype(float)
    if ref is not None: dl=zr['dl'][ri[U]]; dl=np.where(np.isfinite(dl),dl,0.); mv=inner&np.isin(U,H)
    if ref is not None:
        evalf(Y,*ar,rho,f,G,act); good=mv&(abs(dl-f)<.4); Z=Y.copy()
        for it in range(6): evalf(Z,*ar,rho,f,G,act); Z+=(np.where(good,np.clip(dl-f,-.2,.2),0))[:,None]*G
        dY=Z-Y; L=np.linalg.norm(dY,axis=1); good&=L<.5; dY[~good]=0; A=(sub>0).astype(float)
        for it in range(8):       # places without a clean reading take the mean move of their neighbours
            w=A@good.astype(float); q=(A@(dY*good[:,None]))/np.maximum(w,1)[:,None]; new=~good&mv&(w>1.5); dY[new]=q[new]; good=good|new
        for it in range(2): q=W@dY; dY[mv]=.5*dY[mv]+.5*q[mv]
        dY[~mv]=0; Y=Y+dY; print('put back: median %.3f max %.3f um'%(np.median(np.linalg.norm(dY[mv],axis=1)),np.linalg.norm(dY,axis=1).max()))
    if ref is None:            # offset between the CAD surface and the plain tubes, carried smoothly through creases and steps
        ddu=np.where(np.isfinite(dd[U]),dd[U],9); Rn=PR[:base+len(AP)][base+iq0[U]]; good=(ddu>2.2)&(abs(f)<.2+.06*Rn); dl=np.where(good,f,0.); A=(sub>0).astype(float)
        for it in range(40):
            w=A@good.astype(float); q=(A@(dl*good))/np.maximum(w,1); new=~good&(w>.5); dl[new]=q[new]; good=good|new
            if good.all(): break
        fr=(ddu<4.5)
        for it in range(25): q=W@dl; dl[fr]=q[fr]
        print('offset carried into creases: pct 1/50/99',np.percentile(dl[fr],[1,50,99]).round(3))
    for it in range(60 if ref is None else 0):
        evalf(Y,*ar,rho,f,G,act); gap=dl-f; mv|=(gap>.03)&act&inner&(ref is None); s=np.where(mv,np.clip(gap,-.5,.5),0); Y+=(s[:,None]*G)
        if it<(50 if ref is None else 18): t=W@Y-Y; t-=(t*G).sum(1)[:,None]*G; Y[mv]+=(.35 if ref is None else .15)*t[mv]
    evalf(Y,*ar,rho,f,G,act); print('moved',mv.sum(),'misfit of moved pct 50/95/99/max',np.percentile(abs(f-dl)[mv],[50,95,99,100]).round(3),'largest move',np.linalg.norm(Y-Y0,axis=1).max().round(2)); X[U]=Y; M=np.zeros(n,bool); M[U[mv]]=True
    q=np.full(n,np.nan); q[U]=dl; np.savez(out,X=X,T=T,moved=M,dl=q); return X,T,M
@nb.njit(parallel=True,cache=True)
def dist(X,P,R,S,o):
    for i in nb.prange(len(X)): o[i]=near(X[i],P,R,S)[0]
@nb.njit(parallel=True,cache=True)
def dist2(X,P,R,S,o):
    for i in nb.prange(len(X)):
        a,b,_=near(X[i],P,R,S); o[i,0]=a; o[i,1]=b
if __name__=='__main__': main(sys.argv[1],sys.argv[2],float(sys.argv[3]) if len(sys.argv)>3 else 3.,{int(k):v for k,v in json.load(open(sys.argv[4])).items()} if len(sys.argv)>4 else {},sys.argv[5] if len(sys.argv)>5 else None)
