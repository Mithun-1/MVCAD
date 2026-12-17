import sys; from s5_export import *; from s4_geometry import bend
g=load(sys.argv[1]); ex={(x['curve'],x['end']):x['face'] for x in g.exits}; rows=[]
for ci,c in enumerate(g.C):
    if len(c)<6: rows.append((9,ci,len(c),0,0,0,0,'short')) if 0 else None; continue
    k=bend(g.X[c],g.R[c]); i=int(k.argmax())
    if k[i]>.8: 
        s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(g.X[c],axis=0),axis=1))]; rows.append((round(k[i],2),ci,len(c),round(g.R[c[i]],1),round(s[i]),round(s[-1]-s[i]),g.X[c[i]].round().tolist(),ex.get((ci,0)),ex.get((ci,-1))))
rows.sort(key=lambda r:-r[0]); print(len(rows)); [print(*r) for r in rows[:30]]
