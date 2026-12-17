import scipy.ndimage as ndi,numpy as np,matplotlib.pyplot as plt; from cast import *; from surf import load; from matplotlib.colors import LinearSegmentedColormap as LC
V=np.load('vivo.npy').astype(np.float32); X,T=load('../final/Hernandez_Fig1_v2_fine.surf')[:2]
cm=LC.from_list('r',['#000000','#5a0a0c','#d42a22','#ff6a50','#ffc9b4','#ffffff'])
def clip(x0,x1,y0,y1,z0,z1): c=X[T].mean(1); return T[(c[:,0]>x0)&(c[:,0]<x1)&(c[:,1]>y0)&(c[:,1]<y1)&(c[:,2]>z0)&(c[:,2]<z1)]
def pair(c,T_,V_=V,fl=.25,rng=None,op=.25):
    v=c.vivo(V_,op=op); Z,N=c.model(X,T_); m=Z<1e8; lab,n=ndi.label(~m)
    for i,q in enumerate(ndi.find_objects(lab),1):   # a cut vessel whose far end is cut too is still filled
        q=tuple(slice(max(0,a.start-1),a.stop+1) for a in q); h=lab[q]==i
        if h.sum()<700*c.sc**2: e=ndi.binary_dilation(h)&~h&m[q]; f=e&c.inside[q]; (f.sum()>.28*max(e.sum(),1)) and (c.inside[q].__setitem__(h,True),Z[q].__setitem__(h,np.median(Z[q][f])),m[q].__setitem__(h,True))
    z0,z1=(np.percentile(Z[m],1),np.percentile(Z[m],97)) if rng is None else rng
    d=lambda z: np.clip(1-(1-fl)*np.clip((z-z0)/(z1-z0),0,1),fl,1)
    I=np.clip(v[...,0],0,1)*np.where(v[...,1]>0,d(v[...,1]),0); s=np.clip(-N@np.array([-.3,-.4,.87]),0,1); s=np.where(c.inside,.95,.2+.65*s+.3*s**24)   # looking into a cut vessel shows filled lumen, as the dye does
    M=np.where(m,s*d(np.where(m,Z,z0)),0); H,W=M.shape; down=lambda a: a[:H//2*2,:W//2*2].reshape(H//2,2,W//2,2,-1).mean((1,3))[...,:3]
    return down(cm(I*.8)),down(cm(np.clip(M*.78,0,1)))
def bar(a,um,sc,h,w): a.plot([w-30-um*sc,w-30],[h-34]*2,color='w',lw=5,solid_capstyle='butt'); a.text(w-30-um*sc/2,h-48,'%d µm'%um,color='w',ha='center',va='bottom',fontsize=19)
def side(a,b,sc,out,um=100,t=('In vivo','Our model'),w=10.5):
    h,ww=a.shape[:2]; f,x=plt.subplots(1,2,figsize=(2*w+.3,w*h/ww+.8),facecolor='k')
    for i,(q,n) in enumerate(zip((a,b),t)): x[i].imshow(q,interpolation='antialiased'); x[i].axis('off'); x[i].set_title(n,color='w',fontsize=32,fontweight='bold',pad=10); bar(x[i],um,sc,h,ww)
    f.subplots_adjust(0.005,.005,.995,1-.75/(w*h/ww+.8),.015); f.savefig(out,dpi=150,facecolor='k'); plt.close(f)
def split(a,b,sc,out,um=100,d=.0):
    h,w=a.shape[:2]; f,x=plt.subplots(figsize=(12,12*h/w+.75),facecolor='k'); q=a.copy(); yy,xx=np.mgrid[:h,:w]; m=xx>w/2+d*(yy-h/2); q[m]=b[m]; x.imshow(q); x.plot([w/2-d*h/2,w/2+d*h/2],[0,h],color='w',lw=2,ls=(0,(6,5))); x.set_xlim(0,w); x.set_ylim(h,0); x.axis('off')
    for k,n in ((.25,'In vivo'),(.75,'Our model')): x.text(k,1.012,n,transform=x.transAxes,color='w',fontsize=32,fontweight='bold',ha='center',va='bottom')
    bar(x,um,sc,h,w); f.subplots_adjust(.005,.005,.995,1-.7/(12*h/w+.75)); f.savefig(out,dpi=150,facecolor='k'); plt.close(f)
if __name__=='__main__':
    B=(10.5,570.5,0,371,9.5,569.5); S=3.
    c=Cam([.62,.62,-.72],[0,-1,0],[290,172,290],800,680,S); a,b=pair(c,T,fl=.25); side(a,np.clip(b*1.12,0,1),S/2,'whole_block_3d.png')
    for y0,y1 in ((95,155),(170,230),(240,300)):
        W=V.copy(); W[:int(y0-8)]=-1; W[int(y1-8):]=-1; c=Cam([0,1,0],[0,0,1],[290.5,188.5,289.5],560,560,S); a,b=pair(c,clip(10.5,570.5,y0,y1,9.5,569.5),W,fl=.5); side(a,b,S/2,'slice_%d_%d.png'%(y0-8,y1-8)); split(a,b,S/2,'split_%d_%d.png'%(y0-8,y1-8))
