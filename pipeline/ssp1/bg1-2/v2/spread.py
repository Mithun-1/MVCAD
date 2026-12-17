"""after move238.py: every other pair of openings whose pressure patches (rim + 2 um) would meet. The smaller vessel end moves along one face axis, eased out along its own vessel, before its first junction.
work/v2_model_after238.npz -> work/v2_model.npz"""
import numpy as np; from surf import load; from scipy.spatial import cKDTree
NEED=4.1; LEN=45.; M=dict(np.load('work/v2_model_after238.npz')); P=M['P'].copy(); P1=P.copy(); off,runs,J,D,op=M['off'],M['runs'],M['J'],M['D'],M['open']; X,T,od,oi,ring=load('final/Hernandez_Fig1_v2_fine.surf'); rm={}; fa=(oi[:,0]-1)//2
for k in range(242): rm[k]=np.array([X[ring[k]].min(0),X[ring[k]].max(0)])
pr=np.zeros(len(P)); cu=np.repeat(np.arange(len(off)-1),np.diff(off))
for c,a,b,q in runs: pr[off[c]+a:off[c]+b+1]=np.maximum(pr[off[c]+a:off[c]+b+1],D[q]/2)
def arm(k):
    c,e=op[k]; i=np.arange(off[c],off[c+1]); s=sorted(int(x[2]) if e==0 else len(i)-1-int(x[2]) for x in J if x[1]==c); i=i if e==0 else i[::-1]; s=[z for z in s if z>0]; i=i[:s[0]+1] if s else i; l=np.r_[0,np.cumsum(np.linalg.norm(np.diff(P1[i],axis=0),axis=1))]; n=min(len(i)-1,int(np.searchsorted(l,LEN))); return i[:n+1],l[:n+1]
def gap(i,j):
    o=[q for q in range(3) if q!=fa[i]]; g=[max(rm[i][0][q]-rm[j][1][q],rm[j][0][q]-rm[i][1][q]) for q in o]; z=int(np.argmax(g)); return g[z],o[z]
tot=np.zeros((242,3))
for it in range(10):
    w=sorted((gap(i,j)[0],i,j) for i in range(242) for j in range(i+1,242) if oi[i,0]==oi[j,0] and gap(i,j)[0]<NEED-.02)
    if not w: break
    g,i,j=w[0]; ax=gap(i,j)[1]; k,m=(i,j) if od[i,3]<od[j,3] else (j,i); d=(NEED-g)*np.sign(rm[k][:,ax].mean()-rm[m][:,ax].mean()); rm[k][:,ax]+=d; tot[k,ax]+=d; print('box gap %.2f between %d and %d: opening %d moves %.2f along %s'%(g,i+1,j+1,k+1,d,'xyz'[ax]))
print('pairs still close',w if it==9 else 0)
for k in np.where(abs(tot).any(1))[0]:
    i,l=arm(k); L=l[-1]; t=np.clip((l-l[1])/(L-l[1]),0,1); f=1-(10*t**3-15*t**4+6*t**5); P[i]+=f[:,None]*tot[k]; inside=(P[i]>10.5).all(1)&(P[i][:,0]<570.5)&(P[i][:,2]<569.5); n=np.linalg.norm(f[:,None]*tot[k],axis=1)
    print('opening',k+1,'diameter %.1f'%(2*pr[i[0]]),'moved',tot[k].round(2).tolist(),'eased over %.0f um'%L,'| shift 10/20 um from the face %.1f/%.1f'%(np.interp(10,l,n),np.interp(20,l,n)))
T_=cKDTree(P); mv=np.where(np.linalg.norm(P-P1,axis=1)>1e-9)[0]; jn={int(c):{int(x[0]) for x in J if x[1]==c} for c in range(len(off)-1)}; w=[]
for v in mv:
    for u in T_.query_ball_point(P[v],25):
        if cu[u]!=cu[v] and not jn[cu[u]]&jn[cu[v]]: w.append((np.linalg.norm(P[u]-P[v])-pr[u]-pr[v],np.linalg.norm(P1[u]-P1[v])-pr[u]-pr[v],cu[u]+1,cu[v]+1,P[v].round().tolist()))
w.sort(key=lambda r:r[0]); s=set()
for r in w:
    if (r[2],r[3]) not in s: s.add((r[2],r[3])); print('wall gap %.1f (was there %.1f) vessel %d to %d at %s'%r)
    if len(s)==8: break
at=np.array([P[off[c] if e==0 else off[c+1]-1] for c,e in op]); print('openings moved',(np.linalg.norm(at-M['open_xyz'],axis=1)>1e-6).sum(),'inside the box',all(((at[k][q]-pr[off[op[k][0]] if op[k][1]==0 else off[op[k][0]+1]-1]>2)&(at[k][q]+pr[off[op[k][0]] if op[k][1]==0 else off[op[k][0]+1]-1]<M['box'][q]-2)) for k in np.where(abs(tot).any(1))[0] for q in range(3) if q!=fa[k]))
M['P']=P; M['open_xyz']=at; np.savez('work/v2_model.npz',**M)
