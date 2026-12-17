"""one diameter per segment: closest to the image readings while obeying the flow tree.
 - along the flow a vessel never gets wider when it splits and never narrower when vessels join it
 - parent^3 ~ sum of children^3 at every split and join (soft)
 -> work/diam.pkl"""
import pickle,numpy as np,scipy.sparse as sp; from scipy.optimize import minimize; from collections import Counter
net=pickle.load(open('../flow_1d/work/net_lab.pkl','rb')); S=net['S']; at=net['at']; M=pickle.load(open('work/meas.pkl','rb')); F=pickle.load(open('../flow_1d/work/new.pkl','rb')); n=len(S); a=np.array([s['a'] for s in S]); b=np.array([s['b'] for s in S]); L=np.array([s['L'] for s in S]); D1=np.array([s['D'] for s in S]); Dm=2*np.array([m['r'] for m in M]); cls=F['cls']; P=F['P']
nN=len(P); Q=F['Q']; up=np.where(Q>=0,a,b); dn=np.where(Q>=0,b,a); assert (np.isclose(P[up],P[dn])|(P[up]>P[dn])).mean()>.99,(P[up]>P[dn]).mean()
in_=[[] for _ in range(nN)]; ou=[[] for _ in range(nN)]
for s in range(n): in_[dn[s]].append(s); ou[up[s]].append(s)
deg=np.array([len(i)+len(o) for i,o in zip(in_,ou)]); print('nodes by (in,out)',Counter((len(i),len(o)) for i,o in zip(in_,ou)))
# image reading: geometric mean of the two estimates; trust falls with disagreement, spread, short length and poor signal
x0=.5*(np.log(D1)+np.log(np.clip(Dm,2.5,40))); dis=abs(np.log(D1)-np.log(np.clip(Dm,2.5,40))-.1); sp_=np.array([(m['st'][3]-m['st'][1])/max(m['st'][2],1) for m in M]); ln=np.array([m['n'] for m in M]); w=np.minimum(ln,60)/20./(1+(dis/.15)**2+(sp_/.3)**2); w[np.array([m['inside'] for m in M])<.3]*=.1; w=np.clip(w,.02,3)
lo=np.where(cls=='-',np.log(3.2),np.log(4.)); hi=np.full(n,np.log(32.)); x0=np.clip(x0,lo,hi)
def setup():
    global in_,ou,pairs,mur,pw,tree,T,mm,k3,Pj,Pc,wm
    in_=[[] for _ in range(nN)]; ou=[[] for _ in range(nN)]
    for s in range(n): in_[dn[s]].append(s); ou[up[s]].append(s)
    pairs=[]; mur=[]                                          # (wide, narrow), (trunk, parts)
    for v in range(nN):
        i,o=in_[v],ou[v]
        if len(i)==1 and len(o)>=2: pairs+=[(i[0],c) for c in o]; mur.append((i[0],o))
        elif len(o)==1 and len(i)>=2: pairs+=[(o[0],c) for c in i]; mur.append((o[0],i))
        elif len(i)==2 and len(o)==2: mur.append((None,(i,o)))
    pw=np.array(pairs); tree=(cls[pw]!='-').any(1); T=np.array([m[0] for m in mur if m[0] is not None]); mm=[m[1] for m in mur if m[0] is not None]; k3=3.
    Pj=np.concatenate([np.full(len(c),j) for j,c in enumerate(mm)]); Pc=np.concatenate(mm).astype(int); wm=.6
setup()
def obj(x,mu):
    d=x-x0; h=.25; q=np.where(abs(d)<h,d*d,2*h*abs(d)-h*h); g=np.where(abs(d)<h,2*d,2*h*np.sign(d)); f=(w*q).sum(); g=w*g
    e=np.exp(k3*x[Pc]); s=np.bincount(Pj,e,len(T)); r=x[T]-np.log(s)/k3; h=.2; q=np.where(abs(r)<h,r*r,2*h*abs(r)-h*h); z=np.where(abs(r)<h,2*r,2*h*np.sign(r))*wm; f+=wm*q.sum(); np.add.at(g,T,z); np.add.at(g,Pc,-z[Pj]*e/s[Pj])
    v=np.maximum(x[pw[:,1]]-x[pw[:,0]]+.02,0); m_=np.where(tree,mu,np.minimum(mu,CAP)); f+=(m_*v*v).sum(); np.add.at(g,pw[:,1],2*m_*v); np.add.at(g,pw[:,0],-2*m_*v); return f,g
import sys; CAP=float(sys.argv[1]) if len(sys.argv)>1 else 6.
def fit(x,mus=(1,10,100,1000),it=3000):
    for mu in mus: q=minimize(obj,x,args=(mu,),jac=True,method='L-BFGS-B',bounds=list(zip(lo,hi)),options=dict(maxiter=it,maxcor=30)); x=q.x
    return x,q.fun
x,f=fit(x0.copy()); print('objective',round(f,2)); FIT=pickle.load(open('../flow_1d/work/fits4.pkl','rb'))[0]; import itertools
# a capillary whose flow direction forces a diameter the image clearly contradicts: try it the other way round
flipped=[]
for rnd in range(4):
    z=abs(x-x0)*np.sqrt(w); cand=set()
    for q in np.argsort(-z)[:70]: cand|={int(q)}|{int(c) for v in (a[q],b[q]) for c in at[v]}
    ch=0
    for q in sorted(cand,key=lambda q:-z[q]):
        if cls[q]!='-' or q in flipped: continue
        u,v=up[q],dn[q]
        if (len(ou[u])==1 and len(in_[u])>0) or (len(in_[v])==1 and len(ou[v])>0): continue      # would leave a junction without an inlet or an outlet
        up[q],dn[q]=v,u; setup(); y,fy=fit(x,(30,1000),300)
        if fy<f-.35: flipped.append(q); x,f=y,fy; ch+=1
        else: up[q],dn[q]=u,v; setup()
    print('round',rnd,'flow directions changed',ch,'objective',round(f,2),flush=True)
    if not ch: break
x,f=fit(x); print('changed',flipped)
D=np.exp(x); v=x[pw[:,1]]-x[pw[:,0]]; print('rule broken by more than 1%:',(v>.01).sum(),'>10%',(v>.1).sum(),'>25%',(v>.22).sum(),'max',np.exp(v.max()).round(3)); r=x[T]-np.log(np.bincount(Pj,np.exp(k3*x[Pc]),len(T)))/k3; print('junction law ratio pct 5/50/95',np.exp(np.percentile(r,[5,50,95])).round(2))
ch=np.exp(x-x0); print('v2/reading pct 1/5/25/50/75/95/99',np.percentile(ch,[1,5,25,50,75,95,99]).round(2)); 
for c in 'AV-': k=cls==c; print(c,k.sum(),'D v1 median %.1f v2 %.1f'%(np.median(D1[k]),np.median(D[k])),'v2 pct 5/95',np.percentile(D[k],[5,95]).round(1))
print('step ratio across junction through-vessel: v1',np.percentile([D1[p]/max(D1[c] for c in cc) for p,cc in zip(T,mm)],[1,5,50,95,99]).round(2),'v2',np.percentile([D[p]/max(D[c] for c in cc) for p,cc in zip(T,mm)],[1,5,50,95,99]).round(2))
pickle.dump(dict(D=D,ref=np.exp(x0),w=w,D1=D1,Dm=Dm,up=up,dn=dn,cls=cls,L=L,a=a,b=b,flipped=flipped,in_=in_,ou=ou),open('work/diam.pkl','wb'))
o=np.argsort(-abs(np.log(ch))*np.sqrt(w*L))[:25]
for q in o: print(q,cls[q],'L %.0f'%L[q],'v1 %.1f img %.1f spread %s -> %.1f'%(D1[q],Dm[q],(2*M[q]['st']).round(1).tolist(),D[q]),'w %.2f'%w[q],'up',[round(float(D[z]),1) for z in in_[up[q]]],'dn',[round(float(D[z]),1) for z in ou[dn[q]]],S[q]['P'][len(S[q]['P'])//2].round().astype(int).tolist())
