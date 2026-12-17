"""Smooth all centerlines together with a limit on how tight a bend may be for its diameter. work/v2_model_a.npz -> work/v2_model.npz
One sparse least squares problem, solved again and again with updated weights:
  stay on the image axis (across the vessel only) + little bending, much stiffer where bend radius < LIMIT x vessel radius
  + walls apart + walls inside the box + open ends meet their face squarely, wherever on the face that is smoothest"""
import numpy as np,numba as nb,sys,time,scipy.sparse as sp; from scipy.sparse.linalg import splu; from scipy.spatial import cKDTree; from scipy.ndimage import maximum_filter1d,gaussian_filter1d
A=np.load('work/v2_model_a.npz'); P,P0,off,runs,D,J,oe,BOX=(A[k] for k in('P','P0','off','runs','D','J','open','box')); H=1.2; GAP=1.3; LIMIT=2.0; ANCHOR=float(sys.argv[2]) if len(sys.argv)>2 else 1.; ITER=int(sys.argv[1]) if len(sys.argv)>1 else 70
arc=lambda p: np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]
# even spacing between joints; one unknown per point, shared at joints
nc=len(off)-1; jn={(int(c),int(e)):int(j) for j,c,e,_ in J}; nj=J[:,0].max()+1; Q=[]; node=[]; n_=nj; noff=[0]; nruns=[]; nJ=[]; jpos=np.zeros((nj,3)); rad=[]
for c in range(nc):
    p=P[off[c]:off[c+1]]; s=arc(p); ids=[]; pts=[]; rr=[]
    for k,(cc,a,b,q) in enumerate(R:=[r for r in runs.tolist() if r[0]==c]):
        m=max(3,int(round((s[b]-s[a])/H))); t=np.linspace(s[a],s[b],m+1); z=np.c_[[np.interp(t,s,p[:,i]) for i in range(3)]].T; st=0 if k==0 else 1; i0=len(pts) if k==0 else len(pts)-1
        for l in range(st,m+1):
            e=a if l==0 else b if l==m else -1; j=jn.get((c,e),-1) if e>=0 else -1
            if j>=0: ids.append(j); jpos[j]=p[e]; nJ.append((j,c,len(pts),0))
            else: ids.append(n_); n_+=1
            pts.append(z[l]); rr.append(D[q]/2)
        nruns.append((c,i0,len(pts)-1,q))
    Q.append(np.array(pts)); node.append(np.array(ids)); rad.append(np.array(rr)); noff.append(noff[-1]+len(pts))
N=n_; X=np.zeros((N,3)); r=np.zeros(N)
for p,i,q in zip(Q,node,rad): X[i]=p; r[i]=np.maximum(r[i],q)
for k,(j,c,e,_) in enumerate(nJ): nJ[k]=(j,c,e,1 if e==0 else 2 if e==len(node[c])-1 else 0)
Xs=X.copy(); print('points',N,'was',len(P),flush=True)
# network neighbours, to tell real contacts from vessels that belong together
E=np.concatenate([np.c_[i[:-1],i[1:]] for i in node]); G=sp.coo_matrix((np.ones(2*len(E)),(np.r_[E[:,0],E[:,1]],np.r_[E[:,1],E[:,0]])),(N,N)).tocsr()
@nb.njit
def related(I,K,hops,ptr,idx,n):
    mark=np.full(n,-1); out=np.zeros(len(I),np.bool_); q=np.empty(n,np.int64); dep=np.empty(n,np.int64)
    for z in range(len(I)):
        i=I[z]; h=1; t=1; q[0]=i; dep[0]=0; mark[i]=z; h=0
        while h<t:
            v=q[h]; d=dep[h]; h+=1
            if v==K[z]: out[z]=True; break
            if d>=hops[z]: continue
            for e in range(ptr[v],ptr[v+1]):
                w=idx[e]
                if mark[w]!=z: mark[w]=z; q[t]=w; dep[t]=d+1; t+=1
    return out
def pairs(slack=1.):
    I,K=cKDTree(X).query_pairs(2*r.max()+GAP+slack,output_type='ndarray').T; d=np.linalg.norm(X[I]-X[K],axis=1); k=d<r[I]+r[K]+GAP+slack; I,K,d=I[k],K[k],d[k]; k=~related(I,K,np.ceil((3*(r[I]+r[K])+4)/H),G.indptr,G.indices,N); return I[k],K[k],d[k]
# distance from each point to the open end of its vessel
face={}; ends={}
for k,(c,e) in enumerate(oe):
    v=node[c][0 if e==0 else -1]; p=X[v]; ax=min(range(3),key=lambda a:min(abs(p[a]),abs(p[a]-BOX[a]))); face[v]=(ax,0. if abs(p[ax])<1 else BOX[ax]); ends.setdefault(int(c),[]).append(int(e))
def toEnd():
    d=np.full(N,1e9); ax=np.full(N,-1)
    for c,ee in ends.items():
        s=arc(X[node[c]])
        for e in ee: u=s if e==0 else s[-1]-s; k=u<d[node[c]]; d[node[c][k]]=u[k]; ax[node[c][k]]=face[node[c][0 if e==0 else -1]][0]
    return d,ax
REF=[(P0[off[c]:off[c+1]]) for c in range(nc)]; REF=[(lambda p:(lambda s:np.c_[[np.interp(np.arange(0,s[-1]+.3,.3),s,p[:,i]) for i in range(3)]].T)(arc(p)))(p) for p in REF]; WIN=np.arange(-15,16)
def place0():   # where each point starts out on the image axis, by its position along the vessel
    out=[]
    for c in range(nc):
        so=arc(P[off[c]:off[c+1]]); sr=arc(P0[off[c]:off[c+1]]); sn=np.zeros(len(node[c]))
        for (a,b,q),(_,a2,b2,_q) in zip([x[1:] for x in runs.tolist() if x[0]==c],[x for x in nruns if x[0]==c]): sn[a2:b2+1]=np.linspace(so[a],so[b],b2-a2+1)
        out.append(np.interp(sn,so,sr)/.3)
    return out
PL=place0(); JP=np.zeros((nj,3)); cn=np.zeros(nj)
for j,c,e,_ in J: JP[j]+=P0[off[c]+e]; cn[j]+=1
JP/=cn[:,None]; JW=np.full(nj,6.)
def match(c):   # closest place on the image axis near the last one, so the legs of a hairpin do not swap
    k=np.clip(np.round(PL[c]).astype(int)[:,None]+WIN,1,len(REF[c])-2); d=np.linalg.norm(REF[c][k]-X[node[c]][:,None],axis=2); j=d.argmin(1); z=np.arange(len(j)); PL[c]=k[z,j].astype(float); return d[z,j],k[z,j]
trip=[]; tc=[]
for c,i in enumerate(node): trip.append(np.c_[i[:-2],i[1:-1],i[2:]]); tc+= [c]*(len(i)-2)
trip=np.concatenate(trip); tc=np.array(tc); first=np.r_[0,np.cumsum([len(i)-2 for i in node])]
def fold():
    a,b,c=X[trip].transpose(1,0,2); A2=np.linalg.norm(np.cross(b-a,c-a),axis=1); k=2*A2/(np.linalg.norm(b-a,axis=1)*np.linalg.norm(c-b,axis=1)*np.linalg.norm(c-a,axis=1)); return k*r[trip[:,1]]
stiff=np.ones(len(trip)); t0=time.time(); gap={}
for it in range(ITER):
    dE,aE=toEnd(); ro=[];co=[];va=[]; rhs=np.zeros(3*N); row=lambda i,j,v:(ro.append(np.ravel(i)),co.append(np.ravel(j)),va.append(np.ravel(v)))
    # bending: natural length l = (a/w)^(1/4)
    rt=r[trip[:,1]]; al=np.maximum(2.,.9*rt)**4*stiff/H**4; c3=np.array([1.,-2.,1.])
    for p in range(3):
        for q in range(3):
            for k in range(3): row(3*trip[:,p]+k,3*trip[:,q]+k,al*c3[p]*c3[q])
    for v,(ax,w) in face.items():
        nb_=G.indices[G.indptr[v]]; s=1e7
        for k in range(3):
            if k!=ax:
                for a,b,g in ((v,v,1),(nb_,nb_,1),(v,nb_,-1),(nb_,v,-1)): row(3*a+k,3*b+k,s*g)
        for k in range(3):
            if k!=ax: row(3*v+k,3*v+k,ANCHOR); rhs[3*v+k]+=ANCHOR*Xs[v,k]
        row(3*nb_+ax,3*nb_+ax,1e7); rhs[3*nb_+ax]+=1e7*abs(w-H)   # one step straight in from the face
        row(3*v+ax,3*v+ax,1e7); rhs[3*v+ax]+=1e7*w
    for c,i in enumerate(node):   # across the image axis only
        d,m=match(c); t=REF[c][np.minimum(m+7,len(REF[c])-1)]-REF[c][np.maximum(m-7,0)]; t/=np.maximum(np.linalg.norm(t,axis=1),1e-9)[:,None]; w=np.clip((dE[i]-2*r[i])/(5*r[i]+6),.03,1); w=w/np.sqrt(1+(d/8)**2)
        for a in range(3):
            for b in range(3): mm=w*((a==b)-.8*t[:,a]*t[:,b]); row(3*i+a,3*i+b,mm); np.add.at(rhs,3*i+a,mm*REF[c][m][:,b])
    z=np.arange(nj)   # junctions stay near their place in the image
    for k in range(3): row(3*z+k,3*z+k,JW); rhs[3*z+k]+=JW*JP[:,k]
    I,K,d=pairs(); u=(X[I]-X[K])/d[:,None]; need=r[I]+r[K]+GAP; vio=np.maximum(need-d,0)
    key=I.astype(np.int64)*N+K; old=np.array([gap.get(int(k),0.) for k in key]); lam=np.minimum(np.where(vio>0,np.maximum(old*1.5,3.)*(1+2*vio),old*.8),3000.); gap={int(k):l for k,l in zip(key,lam) if l>.5}; on=lam>.5; I,K,u,need,lam=I[on],K[on],u[on],need[on]+.03,lam[on]
    for a in range(3):
        for b in range(3):
            g=lam*u[:,a]*u[:,b]; row(3*I+a,3*I+b,g); row(3*K+a,3*K+b,g); row(3*I+a,3*K+b,-g); row(3*K+a,3*I+b,-g)
        np.add.at(rhs,3*I+a,lam*u[:,a]*need); np.add.at(rhs,3*K+a,-lam*u[:,a]*need)
    for k in range(3):   # walls inside the box
        fr=(dE>4*r)|(aE!=k); lo=r+1.; hi=BOX[k]-r-1.
        for m,w in ((fr&(dE>0)&(X[:,k]<lo),lo),(fr&(dE>0)&(X[:,k]>hi),hi)): z=np.where(m)[0]; row(3*z+k,3*z+k,np.full(len(z),40.)); rhs[3*z+k]+=40*w[z]
    z=np.arange(3*N); row(z,z,np.full(3*N,.02)); rhs+=.02*X.ravel()
    S=sp.csc_matrix((np.concatenate(va),(np.concatenate(ro),np.concatenate(co))),(3*N,3*N)); Y=splu(S,permc_spec='MMD_AT_PLUS_A',options=dict(SymmetricMode=True),diag_pivot_thresh=0.).solve(rhs).reshape(-1,3); mv=np.linalg.norm(Y-X,axis=1); X=X+(Y-X)*np.minimum(1,(1.5 if it<ITER-15 else .5)/np.maximum(mv,1e-9))[:,None]
    if it%8==7 and it<ITER-20:   # even spacing again
        for (c,a,b,q) in nruns:
            i=node[c][a:b+1]; s=arc(X[i]); u_=np.linspace(0,s[-1],len(i)); X[i]=np.c_[[np.interp(u_,s,X[i][:,k]) for k in range(3)]].T; PL[c][a:b+1]=np.interp(u_,s,PL[c][a:b+1])
    f=fold(); LM=np.where((dE[trip[:,1]]<9*rt)&(rt>5),1.55,LIMIT); fl=f*LM; hot=max(.3,1-it/(.7*ITER)); g=np.clip(fl,.5,2)**(1.5*hot); g=np.where(fl>1,g,np.where(stiff>1,np.maximum(fl,.5)**(.5*hot),1)); stiff=np.clip(stiff*g,1,400)
    for c in range(nc):
        a,b=first[c],first[c+1]; w=max(1,int(np.median(rad[c])*.5/H))
        if stiff[a:b].max()>1.01: stiff[a:b]=np.exp(gaussian_filter1d(maximum_filter1d(np.log(stiff[a:b]),2*w+1),w))
    if it%10==9 or it==ITER-1: b_=int(mv.argmax()); print('   largest move at',X[b_].round(),'curve',[c+1 for c in range(nc) if b_ in node[c]][:3],'exit',round(dE[b_]),end=' '); print('%3d %4.0fs moved %.3f | fold max %.2f over limit/.6/.8: %d %d %d | contacts %d worst %.2f'%(it+1,time.time()-t0,mv.max(),f.max(),(fl>1).sum(),(f>.6).sum(),(f>.8).sum(),(vio>.02).sum(),vio.max() if len(vio) else 0),flush=True)
for v,(ax,w) in face.items(): X[v,ax]=w
PN=np.concatenate([X[i] for i in node]); noff=np.array(noff,np.int32); out={k:A[k] for k in A.files if k not in('P','P0','off','runs','J')}
at=np.array([X[node[c][0 if e==0 else -1]] for c,e in oe]); sh=np.linalg.norm(at-A['open_xyz'],axis=1); print('largest opening moves',[(k+1,round(2*r[node[oe[k][0]][0 if oe[k][1]==0 else -1]],1),sh[k].round(1)) for k in np.argsort(-sh)[:12]]); print('openings moved: median %.2f p95 %.2f max %.2f um'%tuple(np.percentile(np.linalg.norm(at-A['open_xyz'],axis=1),[50,95,100])),'| same face',all(abs(a[face[node[c][0 if e==0 else -1]][0]]-face[node[c][0 if e==0 else -1]][1])<1e-9 for a,(c,e) in zip(at,oe)))
dv=np.concatenate([match(c)[0] for c,i in enumerate(node)]); dm=sorted(((match(c)[0].max(),c+1,X[node[c][match(c)[0].argmax()]].round().tolist()) for c in range(nc)),reverse=True)[:10]; print('farthest',[(round(float(a),1),b,p) for a,b,p in dm]); far=np.concatenate([toEnd()[0][i]>40 for i in node]) if False else None; print('distance from the image axis: median %.2f p95 %.2f p99 %.2f max %.2f'%tuple(np.percentile(dv,[50,95,99,100])))
jm=np.linalg.norm(X[:nj]-JP,axis=1); print('junctions from the image: median %.2f p95 %.2f max %.2f'%tuple(np.percentile(jm,[50,95,100])))
out['open_xyz']=at; np.savez('work/v2_model.npz',P=PN,off=noff,runs=np.array(nruns),J=np.array(nJ,np.int32),**out)
