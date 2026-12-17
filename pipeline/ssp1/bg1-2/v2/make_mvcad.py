"""v2_model.npz -> Hernandez_Fig1_v2.mvcad: one curve per vessel run, one diameter per segment, shared points at junctions"""
import sys,pickle,numpy as np; sys.path.insert(0,'D:/Mithun_Files/MVCAD/scripts'); import mvcad_file as mv
W='D:/Mithun_Files/Hernandez_Fig1_network/v2/work/'; M=np.load(W+'v2_model.npz'); P,off,runs,D,J,cls,Dm=(M[k] for k in ('P','off','runs','D','J','cls','Dm')); OUT=sys.argv[1]; ROUND=6.; SMALL={1332:2.,1333:2.,1440:2.}   # junctions round a hole of about 1.3 um, which a 3 um ball would fill
rnd=lambda j: SMALL.get(int(M['jnode'][j]),ROUND)
# vessel orders by diameter, the same steps for arteries and veins; diameters never rise along an artery or fall along a vein, so neither do the orders
STEP=[8,12,17,24]; label=['C' if c=='-' else c+str(1+int(np.searchsorted(STEP,d,side='right'))) for c,d in zip(cls,D)]
jat={}
for j,c,s,k in J: jat[(int(c),int(s))]=int(j)
num={(int(c),int(e)):i+1 for i,(c,e) in enumerate(M['open'])}; xyz=[]; name=[]; jp={}; node=dict(id=[],point=[],diameter=[],roundingDiameter=[],measuredDiameter=[],vessel=[]); start=[0]; curves=[]; dev=0
for c in range(len(off)-1):
    p=P[off[c]:off[c+1]]; n=len(p); R=runs[runs[:,0]==c]; keep={0,n-1}|{s for (a,s) in jat if a==c}
    for _,a,b,q in R: keep|={int(round(z)) for z in np.linspace(a,b,max(2,int(np.ceil((b-a)/2.5))+1))}
    keep=sorted(keep); seg=np.empty(n,int)
    for _,a,b,q in R: seg[a+1:b+1]=q
    for i,s in enumerate(keep):
        j=jat.get((c,s),-1)
        if j>=0 and j in jp: k=jp[j]
        else:
            k=len(xyz); xyz.append(np.round(p[s],4)); e=num.get((c,0 if s==0 else 1)) if s in (0,n-1) else None; name.append('Opening %d'%e if e and j<0 else 'P%d'%k)
            if j>=0: jp[j]=k
        node['id'].append('n%d'%len(node['id'])); node['point'].append(k); q=seg[s] if i else -1
        node['diameter'].append(round(float(D[q]),3) if i else np.nan); node['measuredDiameter'].append(round(float(Dm[q]),2) if i else np.nan); node['vessel'].append(label[q] if i else None); node['roundingDiameter'].append(rnd(j) if j>=0 else np.nan)
    start.append(len(node['id'])); big=R[np.argmax([D[r[3]] for r in R])][3]; curves.append(dict(id='c%d'%c,name='Vessel %d %s'%(c+1,label[big]),visible=True,count=len(keep)))
xyz=np.array(xyz); box=M['box']
doc=dict(version=1,name='Hernandez Fig 1 network v2',planes=[dict(id='box%d'%k,name='Domain %s = %g'%('XYZ'[k],box[k]),parentId=['right','top','front'][k],offset=float(box[k]),visible=True) for k in range(3)],baseVisibility=dict(front=True,top=True,right=True),baseNames=dict(front='Front Plane',top='Top Plane',right='Right Plane'),boundingBox=dict(planeIds=['box0','box1','box2']),pointSets=[dict(id='cl',name='Centerline points',visible=False,sourceFiles=[],count=len(xyz))],curves=curves)
mv.write(OUT,dict(document=doc,point_id=['p%d'%i for i in range(len(xyz))],point_name=name,xyz=xyz,node=node)); from collections import Counter
used=[q for q in range(len(D)) if q not in set(M['drop'].tolist())]; print(len(xyz),'points',len(curves),'curves',len(node['id']),'nodes; openings named',sum(n.startswith('Opening') for n in name),'| segments by order',sorted(Counter(label[q] for q in used).items()))
for o in sorted(set(label)): d=[D[q] for q in used if label[q]==o]; print(o,'n',len(d),'diameter median %.1f range %.1f-%.1f'%(np.median(d),min(d),max(d)))
