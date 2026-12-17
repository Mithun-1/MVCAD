"""openings and pressure patches on the solver grid (0.403 um), before and after"""
import csv,numpy as np,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt,matplotlib.path as mp; from surf import load; from scipy.ndimage import binary_dilation
plt.rcParams.update({'font.family':'Segoe UI','font.size':10}); H=580/1440; S=[load('work/before_238/Hernandez_Fig1_v2_fine.surf'),load('final/Hernandez_Fig1_v2_fine.surf')]; K=[list(csv.DictReader(open(p+'/pressureBC_InputDeck.csv'))) for p in ('work/before_238','../v2_geometry')]
SETS=[((23,238),(0,42),(394,438)),((141,157),(436,470),(224,250))]; f,ax=plt.subplots(2,2,figsize=(11,10.2),facecolor='w')
for r,(ids,xl,yl) in enumerate(SETS):
    for c in (0,1):
        X,T,od,oi,ring=S[c]; a=ax[r,c]; fa=oi[ids[0]-1,0]; o=[q for q in range(3) if q!=(fa-1)//2]; gx=np.arange(int(xl[0]/H),int(xl[1]/H)+1); gy=np.arange(int(yl[0]/H),int(yl[1]/H)+1); G=np.stack(np.meshgrid((gx+.5)*H,(gy+.5)*H),-1); F=np.zeros(G.shape[:2],bool)
        for k in range(242):
            if oi[k,0]==fa: q=X[ring[k]][:,o]; F|=mp.Path(q).contains_points(G.reshape(-1,2)).reshape(F.shape)
        gh=binary_dilation(F)&~F; I=np.full((*F.shape,3),[.925,.925,.905]); I[F]=[.16,.47,.84]; I[gh]=[.93,.41,.2]; a.imshow(I,origin='lower',extent=(gx[0]*H,(gx[-1]+1)*H,gy[0]*H,(gy[-1]+1)*H),interpolation='none')
        for k in range(242):
            if oi[k,0]!=fa: continue
            d=[float(K[c][k][z])*5.2 for z in('dim1_min','dim1_max','dim2_min','dim2_max')]
            if d[1]>xl[0] and d[0]<xl[1] and d[3]>yl[0] and d[2]<yl[1]: a.add_patch(plt.Rectangle((d[0],d[2]),d[1]-d[0],d[3]-d[2],fill=False,ec='k',lw=1.6)); p=X[ring[k]][:,o].mean(0); a.text(*p,str(k+1),color='w',ha='center',va='center',fontsize=12,weight='bold',clip_on=True)
        a.set_xlim(xl); a.set_ylim(yl); a.set_xlabel('xyz'[o[0]]+' (µm)'); a.set_ylabel('xyz'[o[1]]+' (µm)'); a.set_title(('Before' if c==0 else 'After')+': openings %d and %d, %s face'%(*ids,('','x = 0','x = 580','y = 0','y = 377','z = 0','z = 580')[fa]),loc='left',weight='bold',fontsize=11.5)
f.legend([plt.Rectangle((0,0),1,1,fc=c,ec=e) for c,e in (((.16,.47,.84),'none'),((.93,.41,.2),'none'),('w','k'))],['cells inside the opening','first cell outside it','pressure patch'],loc='lower center',ncol=3,frameon=False); plt.tight_layout(rect=(0,.035,1,1)); plt.savefig('../v2_geometry/pressure_patches_before_after.png',dpi=170)
