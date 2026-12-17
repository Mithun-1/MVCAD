"""wide vessels meeting a face at an angle: short square section, then the gentlest arc that stays on the image. python s4b_exits.py IN OUT"""
import sys,pickle,numpy as np; from s4_geometry import SHAPE,PAD
g=pickle.load(open(sys.argv[1],'rb')); X,R=g['X'],g['R']; X0=X.copy()
LO=-PAD*np.ones(3); HI=np.array(SHAPE)-1.+PAD
def arc(P): return np.r_[0,np.cumsum(np.linalg.norm(np.diff(P,axis=0),axis=1))]
def kap(P): 
    s=arc(P); u=np.arange(0,s[-1],.5); Q=np.c_[tuple(np.interp(u,s,P[:,k]) for k in range(3))]; t=np.gradient(Q,u,axis=0); t/=np.linalg.norm(t,axis=1)[:,None]; return np.linalg.norm(np.gradient(t,u,axis=0),axis=1)
def bez(A,ta,B,tb,ha,hb,n=60): w=np.linspace(0,1,n)[:,None]; return (1-w)**3*A+3*(1-w)**2*w*(A+ta*ha)+3*(1-w)*w*w*(B-tb*hb)+w**3*B
g['short']={}
x=min(g['exits'],key=lambda x:np.linalg.norm(X[x['idx'][0]]-[15,279,-10])); c=g['C'][x['curve']]; c=c if x['end']!=-1 else c[::-1]; q=arc(X[c])<55; R[c[q]]=np.minimum(R[c[q]],15.5)   # reading at the cut face is inflated by the oblique cut
for x in g['exits']:
    c=g['C'][x['curve']]; c=c if x['end']!=-1 else c[::-1]; r=float(R[c[0]])
    if r<6: continue
    ax=x['axis']; inw=np.zeros(3); inw[ax]=-x['sign']; P=X[c]; s=arc(P); st=max(5.,min(r+2,8-.25*(r-6))); k0=kap(P[s<4.5*r]); T=np.gradient(P,s,axis=0)
    from numpy.linalg import norm
    I0=g['X0'][c]; best=None; o=[k for k in range(3) if k!=ax]; inner=s<min(5*r,s[-1]*.8)
    for s1 in np.arange(1.2*r,min(4.5*r,.8*s[-1]),.35*r):
        j=int(np.searchsorted(s,st+s1)); j0=max(0,j-3); tb=P[min(j+3,len(P)-1)]-P[j0]; tb/=norm(tb); B=P[j]
        for du in np.arange(-6,6.1,1.5):
            for dv in np.arange(-3,3.1,1.5):
                A=P[0]+inw*st; lat=B-A; lat[ax]=0; n1=lat/max(norm(lat),1e-9) if norm(lat)>.5 else np.eye(3)[o[0]]; n2=np.cross(inw,n1); A=A+du*n1+dv*n2
                if (A[o]<LO[o]+r+1).any() or (A[o]>HI[o]-r-1).any(): continue
                for f in (.35,.45,.55,.7):
                    L=norm(B-A); Q=np.vstack([A-inw*st,A,bez(A,inw,B,tb,f*L,f*L)[1:],P[j+1:j+12]]); km=kap(Q)*r; km=km[3:].max() if len(km)>3 else 9
                    if km>.95: continue
                    dev=np.mean([norm(I0[inner]-q,axis=1).min() for q in Q[1:40:4] if 0<=q[ax]-LO[ax]-10<=HI[ax]-LO[ax]-20] or [0]); cost=dev+25*max(0,km-.6)**1.5
                    if best is None or cost<best[0]: best=(cost,dev,km,j,Q[:-11] if len(P)>j+12 else Q[:61],A)
    line='V%04d'%(x['curve']+1),P[0].round().astype(int).tolist(),'R %.1f max kR before %.2f'%(r,(k0*r).max())
    if best is None: print(*line,'NO SOLUTION'); continue
    cost,dev,km,j,Q,A=best; q=arc(Q); m=j+1; ks=int(np.ceil(m*st/q[-1])); u=np.r_[np.linspace(0,st,max(4,ks)),np.linspace(st,q[-1],m-max(4,ks)+1)[1:]]; new=np.c_[tuple(np.interp(u,q,Q[:,k]) for k in range(3))]
    new[:max(4,ks),o]=A[o]; X[c[:m]]=new; R[c[:max(4,ks)]]=r; g['short'][int(c[0])]=st; print(*line,'after %.2f dev %.1f moved %.1f'%(km,dev,norm(new-P[:m],axis=1).max()))
# side branches follow the moved points
for ci,c in enumerate(g['C']):
    for e in (c,c[::-1]):
        i=e[0]; d=X[i]-X0[i]
        if np.linalg.norm(d)>.05 and not any(x['curve']==ci and (x['end']!=-1)==(e is c) for x in g['exits']):
            s=arc(X0[e]); w=np.clip(1-s/max(15.,4*np.linalg.norm(d)),0,1)[1:,None]; X[e[1:]]+=w*d; print('branch V%04d follows by %.1f'%(ci+1,np.linalg.norm(d)))
pickle.dump(g,open(sys.argv[2],'wb'))
