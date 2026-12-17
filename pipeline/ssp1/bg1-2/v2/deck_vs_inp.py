"""the decks in the hand-over folder against the INP next to them, read straight from both files"""
import csv,numpy as np
G='../v2_geometry/'; b=open(G+'BG1-2_Mesh','rb').read(); i=b.index(b'*NODE\n')+6; j=b.index(b'******* E'); X=np.array(b[i:j].replace(b',',b' ').split(),float).reshape(-1,4)[:,1:]
op=[z.split(b'\n',1) for z in b[b.index(b'*NSET'):].split(b'*NSET,NSET=')[1:]]; del b; LS=5.2; FC={'Xmin':1,'Ymin':2,'Xmax':3,'Ymax':4,'Zmin':5,'Zmax':6}; PL={1:'yz',3:'yz',2:'xz',4:'xz',5:'xy',6:'xy'}; D={'yz':(1,2),'xz':(0,2),'xy':(0,1)}
P=list(csv.DictReader(open(G+'pressureBC_InputDeck.csv'))); J={int(r['ID']):r for r in csv.DictReader(open(G+'Injection_InputDeck.csv'))}; F=[l for l in open(G+'Injection_FreqDeck.csv').read().split('\n') if l]; O=list(csv.DictReader(open(G+'openings_1d_flow.csv')))
print('openings in INP',len(op),'pressure rows',len(P),'injection rows',len(J),'frequency rows',len(F),'inflows in the 1D table',sum(r['direction']=='in' for r in O)); bad=[];dd=[];dc=[]
for k,((nm,v),r,o) in enumerate(zip(op,P,O),1):
    f=FC[nm.decode().strip().split('_')[1]]; q=X[np.array(v.replace(b',',b' ').split(),int)-1]; d=D[PL[f]]; a=[float(r[z])*LS for z in ('dim1_min','dim1_max','dim2_min','dim2_max')]; lo=q[:,d].min(0); hi=q[:,d].max(0)
    ok=int(r['ID'])==k and int(r['Face'])==f and r['Plane']==PL[f] and a[0]<=lo[0] and a[1]>=hi[0] and a[2]<=lo[1] and a[3]>=hi[1] and abs(float(r['Pr'])*.9615385/133.322-float(o['pressure_mmHg']))<.01
    if not ok: bad.append((k,nm.decode(),r,lo,hi))
    if (o['direction']=='in')!=(k in J): bad.append((k,'injection'))
    if k in J: c=np.array([float(J[k][z])*LS for z in ('delX','delY','delZ')]); dc.append(np.abs(c[list(d)]-(lo+hi)/2).max()); dd.append(abs(float(J[k]['dia'])*LS-(hi-lo).mean())); bad+=[(k,'face')] if int(J[k]['face'])!=f else []
print('rows that do not fit the INP',len(bad),bad[:3]); print('injection centre off the rim centre, max %.3f um | diameter against the rim, max %.3f um'%(max(dc),max(dd))); pr=[float(r['Pr']) for r in P]; print('Pr range',min(pr),max(pr),'flow in/out',*[round(sum(float(o['flow_um3_per_s']) for o in O if o['direction']==z)/1e6,3) for z in ('in','out')]); fr=[int(l.split(',')[1]) for l in F]; print('steps between cells',min(fr),np.median(fr),max(fr),'cells per 1000 steps %.0f'%sum(1000/z for z in fr))
