from loops import *
J=M['J']; st={}
for c in range(len(off)-1):
    R=runs[runs[:,0]==c]
    for i,r in enumerate(R): st[int(r[3])]='whole' if len(R)==1 else ('end' if i in(0,len(R)-1) else 'middle')
import pickle as pk; m=pk.load(open('work/meas.pkl','rb')); print(type(m), list(m.keys())[:12] if isinstance(m,dict) else '')
DM=pk.load(open('work/diam.pkl','rb'))
for s,t in sorted(out.items(),key=lambda z:z[1]):
    h=hole(s)
    if h<4.3: print('%.0f um hole %.1f'%(t,h),[(q,st[q],'D%.1f img%.1f L%.0f %s'%(D[q],DM['Dm'][q],ln(q),DM['cls'][q])) for q in sorted(s,key=lambda q:D[q])])
