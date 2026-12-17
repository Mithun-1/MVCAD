"""decks for v2 from work/new.pkl and the real opening rims of the fine mesh, then a check of every patch on the lattice"""
import sys,csv,pickle,numpy as np,matplotlib.path as mp; sys.path.insert(0,'..'); from surf import load; from solve import *
LS,US,DT,HDT,TOL,OFF,VC=5.2,5e-3,1e-3,.35,.9375,1.5,46.; PS=MU*US/(LS*1e-6); BOX=np.array([580.,377.,580.]); NAME=['','Xmin','Xmax','Ymin','Ymax','Zmin','Zmax']; FC={1:1,3:2,2:3,4:4,5:5,6:6}; PL={1:'yz',2:'yz',3:'xz',4:'xz',5:'xy',6:'xy'}
X,T,od,oi,ring=load('../final/Hernandez_Fig1_v2_fine.surf'); Z=pickle.load(open('work/new.pkl','rb')); p=Z['p']; pos_={op[n]:i for i,n in enumerate(B)}; rim={}; R={}; pad=2.
for k in range(242): ax=(oi[k,0]-1)//2; o=[q for q in range(3) if q!=ax]; rim[k]=X[ring[k]][:,o]; R[k]=[*(rim[k].min(0)-pad),*(rim[k].max(0)+pad)]
for i in rim:
    for j in range(i+1,242):
        if oi[i,0]!=oi[j,0]: continue
        a_,b_=R[i],R[j]
        if min(a_[2],b_[2])>max(a_[0],b_[0]) and min(a_[3],b_[3])>max(a_[1],b_[1]):
            A_,B_=rim[i],rim[j]; g=np.maximum(A_.min(0)-B_.max(0),B_.min(0)-A_.max(0)); z=int(g.argmax()); lo,hi=(i,j) if A_[:,z].mean()<B_[:,z].mean() else (j,i); m=.5*(rim[lo][:,z].max()+rim[hi][:,z].min()); R[lo][2+z]=min(R[lo][2+z],m-1e-3); R[hi][z]=max(R[hi][z],m+1e-3)
for k in R: S2=BOX[[q for q in range(3) if q!=(oi[k,0]-1)//2]]; R[k]=[max(0,R[k][0]),max(0,R[k][1]),min(S2[0],R[k][2]),min(S2[1],R[k][3])]
with open('decks/pressureBC_InputDeck.csv','w',newline='\n') as f:
    f.write('ID,Plane,Face,dim1_min,dim1_max,dim2_min,dim2_max,Pr\n')
    for k in range(242): q=R[k]; f.write('%d,%s,%d,%.4f,%.4f,%.4f,%.4f,%.3f\n'%(k+1,PL[oi[k,0]],FC[int(oi[k,0])],q[0]/LS,q[2]/LS,q[1]/LS,q[3]/LS,p[pos_[k]]/PS))
TY={'A':'arteriole','V':'venule','-':'capillary'}; n=0; fr=[]
with open('decks/Injection_InputDeck.csv','w',newline='\n') as f,open('decks/Injection_FreqDeck.csv','w',newline='\n') as g,open('decks/openings_1d_flow.csv','w',newline='\n') as h:
    f.write('ID,face,delX,delY,delZ,dia,dia_tol,visc_tol,InjStatus,dupeProtection\n'); h.write('opening,face,x_um,y_um,z_um,diameter_um,type,direction,pressure_mmHg,flow_um3_per_s,mean_speed_mm_per_s,cells_injected,steps_between_cells\n')
    for k in range(242):
        i=pos_[k]; q=at[inv[k+1]][0]; d=2*np.sqrt(od[k,3]/np.pi); fl=abs(Z['out'][i])*1e18; st=''; inn=Z['out'][i]<0
        if inn:
            c=od[k,:3].copy(); ax=(oi[k,0]-1)//2; c[ax]=OFF if oi[k,0]%2 else BOX[ax]-OFF; st=max(1,round(VC/(HDT*fl)/(LS*1e-6/US)/DT)); fr.append(st); n+=1
            f.write('%d,%d,%.4f,%.4f,%.4f,%.4f,%.4f,1.20,1,1\n'%(k+1,FC[int(oi[k,0])],*(c/LS),d/LS,TOL)); g.write('0,%d\n'%st)
        h.write('%d,%s,%.3f,%.3f,%.3f,%.3f,%s,%s,%.2f,%.0f,%.2f,%d,%s\n'%(k+1,NAME[oi[k,0]],*od[k,:3],d,TY[str(cls[q])],'in' if inn else 'out',p[i]/MMHG,fl,abs(Z['v'][q])*1e3,int(inn),st))
print(n,'inlets on, steps between cells min/median/max',min(fr),np.median(fr),max(fr))
# check against the code's own cell assignment, for three lattices
rows=[l.split(',') for l in open('decks/pressureBC_InputDeck.csv').read().split('\n')[1:] if l]; assert len(rows)==242 and all(len(r)==8 for r in rows); D_={'yz':(1,2),'xz':(0,2),'xy':(0,1)}; FN={v:k for k,v in FC.items()}
for hu in (580/1440,580/1280,580/1600):
    tot=bad=0; lo=9e9
    for fc in range(1,7):
        d=D_[PL[FN[fc]]]; m=[int(round(BOX[q]/hu)) for q in d]; sp_=[BOX[q]/LS/z for q,z in zip(d,m)]; V=np.zeros(m,int); fl=lambda c,s,z: max(0,min(z-1,int(np.floor(c/s))))
        for r in rows:
            if int(r[2])==fc: assert r[1]==PL[FN[fc]]; a0,a1,b0,b1=map(float,r[3:7]); V[fl(a0,sp_[0],m[0]):fl(a1,sp_[0],m[0])+1,fl(b0,sp_[1],m[1]):fl(b1,sp_[1],m[1])+1]=int(r[0])
        gx=(np.arange(m[0])+.5)*sp_[0]*LS; gy=(np.arange(m[1])+.5)*sp_[1]*LS
        for k in range(242):
            if oi[k,0]!=FN[fc]: continue
            q=rim[k]; G_=np.array([(i,j) for i in np.where((gx>q[:,0].min())&(gx<q[:,0].max()))[0] for j in np.where((gy>q[:,1].min())&(gy<q[:,1].max()))[0]]); ins=mp.Path(q).contains_points(np.c_[gx[G_[:,0]],gy[G_[:,1]]]); G_=G_[ins]; w=V[G_[:,0],G_[:,1]]!=k+1; tot+=len(G_); bad+=w.sum(); lo=min(lo,len(G_))
    print('grid %.3f um: lumen cells on the faces %d, with a wrong pressure %d, fewest cells in an opening %d'%(hu,tot,bad,lo))
I_=[l.split(',') for l in open('decks/Injection_InputDeck.csv').read().split('\n')[1:] if l]; PR={int(r[0]):r for r in rows}; mis=0
for r in I_: q=PR[int(r[0])]; c=[float(z) for z in r[2:5]]; d=D_[q[1]]; mis+=not(q[2]==r[1] and float(q[3])<c[d[0]]<float(q[4]) and float(q[5])<c[d[1]]<float(q[6]))
print('injection rows',len(I_),'with the centre outside their own pressure patch',mis); t=list(csv.DictReader(open('decks/openings_1d_flow.csv'))); print('total flow in/out nL/s',*(round(sum(float(r['flow_um3_per_s']) for r in t if r['direction']==z)*1e-6,3) for z in ('in','out')))
u=list(csv.DictReader(open('../../flow_1d/box580/decks/openings_1d_flow.csv'))); print('against v1: total inflow',round(sum(float(r['flow_um3_per_s']) for r in u if r['direction']=='in')*1e-6,3),'directions changed',sum(x['direction']!=y['direction'] for x,y in zip(t,u)),'face changed',sum(x['face']!=y['face'] for x,y in zip(t,u)),'pressure change max %.1f mmHg'%max(abs(float(x['pressure_mmHg'])-float(y['pressure_mmHg'])) for x,y in zip(t,u)))
