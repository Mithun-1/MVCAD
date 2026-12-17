"""geometry of s4b_exits.py -> net_lab.pkl, the segment graph that measure.py, diam.py, geom.py and flow/solve.py read. For a network that has no earlier mesh.
   python graph_from_geom.py GEOM.pkl OUT/net_lab.pkl
Points are image (column, row, slice) + 10 um, as geom.py expects, and segments follow the curve order. Every label starts empty: fill S[i]['lab'] and cls with 'A' or 'V' afterwards.
Openings are numbered from 0, face by face (column low/high, row low/high, slice low/high), then by position."""
import sys,pickle,numpy as np; from collections import Counter
g=pickle.load(open(sys.argv[1],'rb')); X=g['X'][:,::-1]+10; R=g['R']; deg=Counter()
for c in g['C']:
    for a,b in zip(c[:-1],c[1:]): deg[int(a)]+=1; deg[int(b)]+=1
key={i for i in deg if deg[i]!=2}; S=[]
for k,c in enumerate(g['C']):
    cut=[0]+[q for q in range(1,len(c)-1) if int(c[q]) in key]+[len(c)-1]
    for a,b in zip(cut[:-1],cut[1:]):
        I=np.array(c[a:b+1]); P=X[I]; m=np.linalg.norm(np.diff(P,axis=0),axis=1); s=np.r_[0,np.cumsum(m)]; r=R[I]; w=(r[1:]+r[:-1])/2
        S.append(dict(curve=k,a=int(I[0]),b=int(I[-1]),P=P,s=s,r=r,L=s[-1],D=2*(w*m).sum()/m.sum(),Dh=2*(m.sum()/(m/w**4).sum())**.25,lab=''))
N=sorted({s[e] for s in S for e in 'ab'}); num={v:i for i,v in enumerate(N)}; at={}
for q,s in enumerate(S):
    for e in 'ab': s[e]=num[s[e]]; at.setdefault(s[e],[]).append(q)
ends=[]
for x in g['exits']: c=g['C'][x['curve']]; i=int(c[0] if x['end']==0 else c[-1]); ends.append((2-x['axis'],x['sign'],*X[i].round(3),num[i]))
openings={e[-1]:k for k,e in enumerate(sorted(ends))}; free=[n for n in at if len(at[n])==1]
assert set(free)==set(openings),'%d free ends, %d exits: every free end must leave through a face'%(len(free),len(openings))
pickle.dump(dict(S=S,X=X[N],at=at,open=openings,cls=np.array(['-']*len(S))),open(sys.argv[2],'wb'))
print(len(S),'segments',len(N),'nodes',len(openings),'openings',round(sum(s['L'] for s in S)/1e3,2),'mm, diameter 5/50/95%',np.percentile([s['D'] for s in S],[5,50,95]).round(1))
