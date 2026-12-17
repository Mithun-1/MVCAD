"""raw stack seen from the same 3D view as a Tecplot export of the model (Tecplot draws it orthographic here).
usage: python tecplot_view.py TECPLOT.png OUT.png PSI THETA ALPHA
The model outline is projected with Psi, Theta, Alpha and lined up with the picture by its outline box; the raw stack is then cast along the same rays and the brightest pixel on each ray is drawn (no filter, linear gray scale)."""
import re,sys,pandas as pd; from raw3d import *
tp,out=sys.argv[1:3]; psi,th,al=map(float,sys.argv[3:6])
p,t,a=np.radians([psi,th,al]); e=np.array([-np.sin(p)*np.sin(t),-np.sin(p)*np.cos(t),np.cos(p)]); r0=np.array([-e[1],e[0],0]); r0/=np.linalg.norm(r0); u0=np.cross(e,r0)
rt=r0*np.cos(a)-u0*np.sin(a); up=r0*np.sin(a)+u0*np.cos(a)   # screen right and up after Alpha
D='../../v2_geometry/MyGeom_coarse.dat'; n,m=map(int,re.findall(r'N=(\d+),E=(\d+)',open(D).read(600))[0])
X=pd.read_csv(D,skiprows=4,nrows=n,sep=r'\s+',header=None,usecols=[0,1,2]).values; T=pd.read_csv(D,skiprows=4+n,nrows=m,sep=r'\s+',header=None).values-1
I=plt.imread(tp)[...,:3]; tm=I.max(2)>.08; H,W=tm.shape; y_,x_=np.nonzero(tm); B=np.array([x_.min(),x_.max(),y_.min(),y_.max()],float)
C0=np.array([290,188.5,290]); P=np.c_[(X-C0)@rt,-(X-C0)@up]; mn=P.min(0); k=(B[1]-B[0])/(P[:,0].max()-mn[0]); print('pixels per um %.4f, height check %.1f px'%(k,(P[:,1].max()-mn[1])*k-(B[3]-B[2])))
Pm=(P-mn)*k+[B[0],B[2]]; Z,_=ras(np.c_[Pm,(X-C0)@(-e)],T,W,H); w=Z<1e8; print('overlap of the projected model with the Tecplot picture: %.3f (IoU)'%((w&tm).sum()/(w|tm).sum()))
# pixel (i,j) <-> point C0 + rt*(i/k + mn0 - B0/k) - up*(j/k + mn1 - B2/k) along -e
Lr=1100.; o=C0+rt*(mn[0]-B[0]/k)-up*(mn[1]-B[2]/k)+e*Lr/2
v=mip(R,o,rt,-up,-e,W//2,H//2,k/2,Lr).astype(float); lo,hi=60.,float(np.percentile(v,99.7)); print('gray scale',lo,hi); G=np.clip((v-lo)/(hi-lo),0,1)   # brightest stored pixel along each line of sight, linear.repeat(2,0).repeat(2,1); G=np.pad(G,((0,H-G.shape[0]),(0,W-G.shape[1])))
plt.imsave(out.replace('.png','_invivo_only.png'),G,cmap='gray',vmin=0,vmax=1)
f=plt.figure(figsize=(2*W/150+.2,H/150),dpi=150,facecolor='k')   # no titles
for i_,(q,nm) in enumerate(((np.repeat(G[...,None],3,2),'In vivo (raw data, max along each line of sight)'),(I,'Our model (Tecplot)'))):
    x=f.add_axes([i_*(W+30)/(2*W+30),0,W/(2*W+30),1]); x.imshow(q,interpolation='antialiased'); x.axis('off')
f.savefig(out,dpi=150,facecolor='k'); print('wrote',out)
