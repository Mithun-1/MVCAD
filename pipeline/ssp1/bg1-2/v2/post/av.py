"""arteries red, venules blue, capillaries faint gray, on the delivered v2 surface"""
import sys,numpy as np,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt; sys.path.insert(0,'../compare'); from cast import Cam
D=np.load('av.npz'); X,T,own,cl=D['X'],D['T'],D['own'],D['cl']; c=cl[own]; t=np.median(c[T],1).astype(int); SS=2
COL={1:np.array([.86,.13,.13]),2:np.array([.10,.36,.84]),11:np.array([1.,.56,.42]),12:np.array([.42,.74,1.]),0:np.array([.66,.67,.69])}
def layer(e,m):
    Z,N=e.model(X,T[m]); hit=Z<1e8; l=np.array([-.35,-.55,-.8]); l/=np.linalg.norm(l); d=np.clip(N@l,0,1); h=np.clip(N@((l-np.array([0,0,1.]))/np.linalg.norm(l-np.array([0,0,1.]))),0,1)**40; return Z,hit,d,h
def render(cam,S):
    e=Cam(*cam,S*SS); img=np.ones((e.H,e.W,3)); Zc,hc,dc,_=layer(e,t==0); Za=np.full((e.H,e.W),1e9); lay={k:layer(e,t==k) for k in (1,2,11,12)}
    g=COL[0]*(.62+.5*dc[...,None]); img[hc]=1-.42*(1-np.clip(g,0,1)[hc])           # capillaries, light
    z=np.where(hc,Zc,1e9); far=np.clip((z-450)/500,0,1)[...,None]; img=np.where(hc[...,None],img+(1-img)*.55*far,img)
    for k,(Z,h,d,s) in lay.items():
        m=h&(Z<Za); q=np.clip(COL[k]*(.5+.62*d[...,None])+.28*s[...,None],0,1); q=np.where((hc&(Zc<Z))[...,None],.80*q+.20*np.clip(g,0,1),q); img[m]=q[m]; Za[m]=Z[m]
    H,W=e.H//SS,e.W//SS; return img[:H*SS,:W*SS].reshape(H,SS,W,SS,3).mean((1,3)),e
def px(e,p): q=(np.asarray(p,float)-e.o)@np.c_[e.ex,e.ey,e.ez]; return q[:2]*e.sc/SS
V={'3d':(([-.3,.75,.6],[0,-.6,1],[290,185,290],730,710),2.5),'top':(([0,1,0],[0,0,1],[290,188,290],600,600),1.7),'side':(([0,0,1],[0,-1,0],[290,188,290],600,400),1.7)}
plt.rcParams.update({'font.family':'Segoe UI','text.color':'#1f2328'})
I={k:np.clip(render(*v)[0],0,1) for k,v in V.items()}; W,H=3000,2170; f=plt.figure(figsize=(W/200,H/200),dpi=200,facecolor='w')
def put(k,x,y,sc,title,sub):
    i=I[k]; h,w=i.shape[:2]; a=f.add_axes([x/W,1-(y+h)/H,w/W,h/H]); a.imshow(i,interpolation='none'); a.axis('off'); f.text(x/W,1-(y-22)/H,title,fontsize=12.5,weight='bold',va='bottom'); f.text((x+w)/W,1-(y-22)/H,sub,fontsize=10,color='#57606a',va='bottom',ha='right')
    b=100*sc; a.plot([w-30-b,w-30],[h-12]*2,color='#1f2328',lw=2.5,solid_capstyle='butt',clip_on=False); a.text(w-30-b/2,h-20,'100 µm',ha='center',va='bottom',fontsize=9,bbox=dict(fc='w',ec='none',alpha=.8,pad=1))
f.text(60/W,1-85/H,'Arteries and venules in the v2 model',fontsize=21,weight='bold',va='center')
x=60
for c,t in ((COL[1],'Artery'),(COL[2],'Venule'),(COL[11],'Artery, our call'),(COL[12],'Venule, our call'),(np.array([.80,.81,.82]),'Capillary')):
    f.patches.append(plt.Rectangle((x/W,1-182/H),38/W,30/H,fc=c,ec='none',transform=f.transFigure)); q=f.text((x+52)/W,1-167/H,t,fontsize=13,va='center'); f.canvas.draw(); x+=52+q.get_window_extent().width+60
f.text(60/W,1-2125/H,'Artery and venule follow the labels in Fig. 1e of Hernandez et al. "Our call" marks vessels the paper leaves unlabeled, judged from what they connect to and their size.',fontsize=10,color='#57606a',va='center')
put('3d',40,290,2.5,'Whole block','tilted view'); put('top',1920,290,1.7,'From above','same view as the microscope images'); put('side',1920,1390,1.7,'From the side','brain surface at the top')
f.savefig('../../v2_geometry/arteries_and_venules.png',facecolor='w')
