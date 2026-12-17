"""Smallest network: one parent and two daughters in a 120 x 60 x 120 um box. Writes y.mvcad in the current folder. Then:
   node D:/Mithun_Files/MVCAD/scripts/network.mjs build y.mvcad y --size 0.38 --surf --inp --dat --spots
Expected: 3 openings, 1 piece, Euler -1, about 88,500 triangles, 0.4 s."""
import sys,numpy as np
sys.path.insert(0,'D:/Mithun_Files/MVCAD/scripts'); import mvcad_file as mv
box=[120.,60.,120.]; nan=np.nan
def bez(a,ta,b,tb,n=25):
    w=np.linspace(0,1,n)[:,None]; a,ta,b,tb=(np.array(v,float) for v in(a,ta,b,tb))
    return (1-w)**3*a+3*(1-w)**2*w*(a+ta)+3*(1-w)*w*w*(b-tb)+w**3*b
joint=[50,30,60]
vessels=[(np.linspace([0,30,60],joint,20),12.0,'A1'),                          # parent
         (bez(joint,[20,0,0],[120,30,90],[25,0,0]),9.5,'A1'),                  # daughters start along the parent and end square to the face
         (bez(joint,[20,0,0],[120,30,35],[25,0,0]),8.0,'A1')]
xyz=[];name=[];node=dict(id=[],point=[],diameter=[],roundingDiameter=[],measuredDiameter=[],vessel=[]);curves=[];at={};op=0
for v,(P,D,lab) in enumerate(vessels):
    for i,p in enumerate(P):
        key=tuple(np.round(p,4)); end=any(abs(p[k])<1e-9 or abs(p[k]-box[k])<1e-9 for k in range(3))
        if key not in at:
            at[key]=len(xyz); xyz.append(key)
            if end: op+=1; name.append('Opening %d'%op)
            else: name.append('P%d'%at[key])
        node['id'].append('n%d'%len(node['id'])); node['point'].append(at[key]); node['diameter'].append(D if i else nan)   # diameter belongs to the span that ENDS at the node
        node['measuredDiameter'].append(nan); node['vessel'].append(lab if i else None); node['roundingDiameter'].append(6. if key==tuple(map(float,joint)) else nan)
    curves.append(dict(id='c%d'%v,name='Vessel %d'%(v+1),visible=True,count=len(P)))
doc=dict(version=1,name='Y test',planes=[dict(id='box%d'%k,name='Domain %s'%'XYZ'[k],parentId=['right','top','front'][k],offset=box[k],visible=True) for k in range(3)],
 baseVisibility=dict(front=True,top=True,right=True),baseNames=dict(front='Front Plane',top='Top Plane',right='Right Plane'),boundingBox=dict(planeIds=['box0','box1','box2']),
 pointSets=[dict(id='cl',name='Centerline points',visible=False,sourceFiles=[],count=len(xyz))],curves=curves)
mv.write('y.mvcad',dict(document=doc,point_id=['p%d'%i for i in range(len(xyz))],point_name=name,xyz=np.array(xyz,float),node=node))
