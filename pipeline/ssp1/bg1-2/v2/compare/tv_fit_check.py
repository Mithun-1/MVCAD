import re,sys,pandas as pd,cv2,matplotlib.pyplot as plt; from cast import *
S='C:/Users/Bagchi-Lab-6/AppData/Local/Temp/claude/s/387872378072/scratchpad/tec/'
p,t,a=np.radians([34,52,123]); e=np.array([-np.sin(p)*np.sin(t),-np.sin(p)*np.cos(t),np.cos(p)]); r0=np.array([-e[1],e[0],0]); r0/=np.linalg.norm(r0); u0=np.cross(e,r0)
rt=r0*np.cos(a)-u0*np.sin(a); up=r0*np.sin(a)+u0*np.cos(a)
D='../../v2_geometry/MyGeom_coarse.dat'; n,m=map(int,re.findall(r'N=(\d+),E=(\d+)',open(D).read(600))[0])
X=pd.read_csv(D,skiprows=4,nrows=n,sep=r'\s+',header=None,usecols=[0,1,2]).values; T=pd.read_csv(D,skiprows=4+n,nrows=m,sep=r'\s+',header=None).values-1
I=plt.imread(S+'tp_model.png')[...,:3]; tm=I.max(2)>.08; tms=cv2.resize(tm.astype(np.float32),(800,int(800*tm.shape[0]/tm.shape[1])),interpolation=cv2.INTER_AREA)>.5
def box(q): y,x=np.nonzero(q); return np.array([x.min(),x.max(),y.min(),y.max()],float)
C0=np.array([290,188.5,290]); B=box(tms)
def iou(dist,flip=1):
    if dist==0: Q=(X-C0)@np.c_[rt,up]; P=np.c_[Q[:,0],-Q[:,1]]
    else:
        V=C0+e*dist; Q=(X-V)@np.c_[rt,up,-e]; P=np.c_[Q[:,0]/Q[:,2],-Q[:,1]/Q[:,2]]
    Pm=P-P.min(0); k=(B[1]-B[0])/Pm[:,0].max(); Pm=Pm*k+[B[0],B[2]]
    Z,_=ras(np.c_[Pm,np.zeros(len(Pm))],T,tms.shape[1],tms.shape[0]); w=Z<1e8; return (w&tms).sum()/(w|tms).sum(), Pm[:,1].max()-B[3]
for dd in (0,5196,3000,2000,1500,1200,1000,800):
    print(dd, ['%.3f %.1f'%r for r in [iou(dd)]])
