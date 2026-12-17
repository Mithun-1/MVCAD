"""SSp1 copy. Array coords (s,r,c) = (y depth, 1000-z, x); the labels below say z/y/x as in BG1-2 = s/r/c here.
python view.py out.png s0 s1 r0 r1 c0 c1 [net.pkl|geom.pkl]
Left: image maximum over the box. Right: same with the network (colour = depth, circle = junction, star = exit, number = slice)."""
import sys,pickle,numpy as np; from scipy import ndimage as ndi
import matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt
import os; O=os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','work'))
def main(out,z0,z1,y0,y1,x0,x1,net=None):
    raw=np.load(O+r'\sm1.npy',mmap_mode='r'); B=np.asarray(raw[max(z0,0):z1,max(y0,0):y1,max(x0,0):x1]).astype(np.float32)
    N,E,ex,cuts=pickle.load(open(net or O+r'\net.pkl','rb')); W=x1-x0; fig,ax=plt.subplots(2,2,figsize=(22,11*((y1-y0)+(z1-z0))/W+1.5),gridspec_kw=dict(height_ratios=[y1-y0,z1-z0]))
    for row,(I,a1,a2,r1,r2,sl) in enumerate([(B.max(0),2,1,(x0,x1),(y0,y1),0),(B.max(1),2,0,(x0,x1),(z0,z1),1)]):
        for c in (0,1):
            a=ax[row,c]; a.imshow(I**.6,cmap='gray',extent=(max(r1[0],0)-.5,max(r1[0],0)+I.shape[1]-.5,max(r2[0],0)+I.shape[0]-.5,max(r2[0],0)-.5),vmin=np.percentile(I,3)**.6,vmax=np.percentile(I,99.7)**.6,aspect='equal')
            a.set_xlabel('x'); a.set_ylabel('r = 1000-z' if row==0 else 's = y depth'); a.set_xlabel('c = x'); a.set_xlim(*r1); a.set_ylim(r2[1],r2[0])
        for PP,cut in ((E.values(),0),([(None,None,P) for P in cuts],1)):
            for (_,_,P) in PP:
                s=((P>=[z0,y0,x0])&(P<=[z1,y1,x1])).all(1)
                if s.sum()<2: continue
                Q=P.copy(); Q[~s]=np.nan
                if cut: ax[row,1].plot(Q[:,a1],Q[:,a2],'--',lw=1,c='w'); continue
                ax[row,1].plot(Q[:,a1],Q[:,a2],lw=1.6,c=plt.cm.turbo((np.nanmean(Q[:,0])-z0)/max(1,z1-z0)))
                if row==0: m=np.nanargmin(abs(np.arange(len(Q))-np.where(s)[0].mean())+1e6*~s); ax[row,1].text(Q[m,2],Q[m,1],'%d'%Q[m,0],color='w',fontsize=7)
        for n,p in N.items():
            if ((p>=[z0,y0,x0])&(p<=[z1,y1,x1])).all(): ax[row,1].plot(p[a1],p[a2],'*' if n in ex else 'o',ms=9 if n in ex else 4,mfc='none' if n not in ex else 'lime',mec='lime' if n in ex else 'w')
    plt.tight_layout(); plt.savefig(out,dpi=70); plt.close()
if __name__=='__main__': main(sys.argv[1],*map(int,sys.argv[2:8]),*(sys.argv[8:9]))
