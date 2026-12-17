import sys,numpy as np,re
from collections import Counter,defaultdict
for f in sys.argv[1:]:
    nodes={};els=[];mode=None;heads=[]
    for l in open(f,errors='ignore'):
        if l.startswith('*'):
            heads.append(l.strip()[:80]); u=l.upper()
            mode='n' if u.startswith('*NODE') and 'OUTPUT' not in u else 'e' if u.startswith('*ELEMENT') else None
            et=l.strip() if mode=='e' else None; continue
        if mode=='n':
            p=l.split(',')
            if len(p)>=4: nodes[int(p[0])]=[float(x) for x in p[1:4]]
        elif mode=='e':
            p=[int(x) for x in l.replace(',',' ').split()]
            els.append((et,p[1:]))
    print('\n##',f,len(nodes),'nodes',len(els),'els'); print(Counter(e[0] for e in els)); print(heads[:12])
    tri=np.array([e[1][:3] for e in els if len(e[1]) in(3,6)])
    if not len(tri): continue
    ids=np.array(sorted(nodes));X=np.array([nodes[i] for i in ids]);m=np.zeros(ids.max()+1,int);m[ids]=np.arange(len(ids));tri=m[tri]
    print('bbox',X.min(0),X.max(0))
    e=np.sort(np.vstack([tri[:,[0,1]],tri[:,[1,2]],tri[:,[2,0]]]),axis=1);u,c=np.unique(e,axis=0,return_counts=True)
    L=np.linalg.norm(X[u[:,0]]-X[u[:,1]],axis=1);print('edge mean/min/max',L.mean(),L.min(),L.max(),'counts',Counter(c.tolist()))
    b=u[c==1]
    if len(b):
        adj=defaultdict(list)
        for p,q in b: adj[p].append(q);adj[q].append(p)
        seen=set()
        for s in adj:
            if s in seen: continue
            st=[s];comp=[]
            seen.add(s)
            while st:
                k=st.pop();comp.append(k)
                for q in adj[k]:
                    if q not in seen: seen.add(q);st.append(q)
            Y=X[comp];sp=np.ptp(Y,axis=0);print(' loop',len(comp),'ctr',Y.mean(0).round(2),'span',sp.round(3))
