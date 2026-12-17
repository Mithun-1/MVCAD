import pickle,csv,numpy as np
from build import B,lab,order,op,PN,Z,S,trimmed,LS,nb,st,C,T,KD,R,own,VM,face,DX,MMHG
O='../../v2_geometry/'; US=5000.; qs=US*LS*LS   # um3/s per code flow unit
X=[];nid={};E=[]
for b in B:
    n=b['n']; ids=[]
    for j in range(n+1):
        nd=b['u'] if j==0 else b['v'] if j==n else None
        if nd is not None and nd in nid: assert np.linalg.norm(X[nid[nd]-1]-b['x'][j])<1e-5; ids.append(nid[nd]); continue
        X.append(b['x'][j]); ids.append(len(X)); 
        if nd is not None: nid[nd]=len(X)
    E.append(ids)
with open(O+'BG1-2_CentMesh','w',newline='\n') as f:
    f.write('*Heading\n Hernandez Fig 1 network v2, centerlines, box 580 x 377 x 580 um\n*NODE\n'); f.writelines('%d, %.6f, %.6f, %.6f\n'%(i+1,*x) for i,x in enumerate(X)); f.write('******* E L E M E N T S *************\n'); e=0
    for k,ids in enumerate(E):
        f.write('*ELEMENT, type=T3D2, ELSET=Branch%d\n'%(k+1))
        for a,b in zip(ids[:-1],ids[1:]): e+=1; f.write('%d, %d, %d\n'%(e,a,b))
with open(O+'Branch_InputDeck.csv','w',newline='\n') as f: f.write('BranchID,trimStart,trimEnd,sign,flowFrac\n'); f.writelines('%d,%.3f,%.3f,0,%.4f\n'%(k+1,b['ta'],b['tb'],b['frac']) for k,b in enumerate(B))
open(O+'post_input3d.dat11','w',newline='\n').write("""0.0                 !! Centerline dx (Prior to Lstar Scaling)
0.0                 !! Centerline dy (Prior to Lstar Scaling)
0.0                 !! Centerline dz (Prior to Lstar Scaling)

1                   !! Collect Pressure Data
1                   !! Collect Flow Rate Data
1                   !! Collect Hematocrit Data
1                   !! Collect WSS Data

0                   !! Collect Time-Averaged Eulerian Fields (a 187 GB file at 1440 x 937 x 1440, and twice that while it is updated)

1                   !! Collect Cell-Free-Layer Data
100                 !! Cell-Free-Layer Samples per Bin

BG1-2_CentMesh
!! Required File for Loading Centerline
!! Branch_InputDeck.csv
""")
start={};end={}
for k,b in enumerate(B): start.setdefault(b['u'],[]).append(k+1); end.setdefault(b['v'],[]).append(k+1)
pu=.9615385/MMHG; rows=[]
with open(O+'Branch_Map.csv','w',newline='\n') as f:
    f.write('BranchID,segment,order,diameter_um,length_um,from_opening,to_opening,upstream_branches,downstream_branches,flow_1d_um3_per_s,flow_1d_code,speed_1d_mm_per_s,pressure_in_1d_mmHg,pressure_out_1d_mmHg,pressure_drop_1d_code,flow_face_x_um,flow_face_y_um,flow_face_z_um,flow_face_ratio\n')
    for k,b in enumerate(B):
        i=b['i']; a,e=trimmed(b); c=C[st[k]+b['jface']]; p0,p1=PN[b['u']],PN[b['v']]; up=[z for z in end.get(b['u'],[])]; dn=[z for z in start.get(b['v'],[])]
        f.write('%d,%d,%s,%.3f,%.2f,%s,%s,%s,%s,%.1f,%.6f,%.4f,%.3f,%.3f,%.4f,%.2f,%.2f,%.2f,%.3f\n'%(k+1,S[i]['old']+1,lab[i],b['D'],b['L'],*[op[z]+1 if z in op else '' for z in (b['u'],b['v'])],' '.join(map(str,up)),' '.join(map(str,dn)),b['Q'],b['Q']/qs,b['Q']/(np.pi/4*b['D']**2)/1e3,p0,p1,(p0-p1)/pu,*c,b['face']))
print('nodes',len(X),'elements',e if 0 else sum(len(i)-1 for i in E),'P range',PN.min(),PN.max(),'drops below zero',sum(PN[b['u']]<PN[b['v']] for b in B)); L=[lab[b['i']] for b in B]; print('ranges',{q:(L.index(q)+1,len(L)-L[::-1].index(q)) for q in dict.fromkeys(L)})
g=np.array([face(C[j],*(lambda t:(t[0],t[2]))(T[j]),b['D'],*(lambda q:(C[q],T[q],R[q],own[q]))(np.array(KD.query_ball_point(C[j],1.5*b['D']+12.))),VM,DX,936)/b['Q'] for k,b in enumerate(B) for j in [st[k]+(sum(trimmed(b))//2)]]); print('with flowFrac 0.5 everywhere: within 10%%: %d of %d'%((abs(g-1)<.1).sum(),len(g)))
