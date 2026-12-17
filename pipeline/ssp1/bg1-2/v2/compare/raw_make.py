"""the three comparison images with the stack's own pixel values: brightest pixel along the view, linear gray scale, no filter, no background or gain correction"""
import tifffile,glob,numba as nb; from make import *
f=glob.glob('C:/Users/Bagchi-Lab-6/Downloads/Hernandez_etal_NatureNeurosci_Panel_I/**/*21x011.tif',recursive=True)[0]; R=tifffile.imread(f)[1::2]; print(R.shape,R.dtype,R.min(),R.max())
@nb.njit(parallel=True)
def mip(V,o,ex,ey,ez,W,H,sc,L,step=.5):   # nearest stored pixel, no interpolation
    out=np.zeros((H,W),np.uint16); nz,nr,nc=V.shape
    for j in nb.prange(H):
        for i in range(W):
            b=0
            for k in range(int(L/step)):
                t=k*step; p=o+ex*i/sc+ey*j/sc+ez*t; c=int(np.floor((p[0]-10.5)/PX)); s=int(np.round(p[1]-8)); r=int(np.floor((569.5-p[2])/PX))
                if c>=0 and s>=0 and r>=0 and c<nc and s<nz and r<nr and V[s,r,c]>b: b=V[s,r,c]
            out[j,i]=b
    return out
def gray(q,lo,hi): g=np.clip((q.astype(float)-lo)/(hi-lo),0,1); return np.repeat(g[...,None],3,2)
N=('In vivo (raw data)','Our model')
def lab(x,t): x.set_title(t,color='w',fontsize=32,fontweight='bold',pad=10)
def fig(w,h,n,out,draw):   # n axes of exactly w x h pixels
    d=150; T=110; G=24; W=(n*w+(n-1)*G); f=plt.figure(figsize=(W/d,(h+T)/d),dpi=d,facecolor='k'); ax=[f.add_axes([i*(w+G)/W,0,w/W,h/(h+T)]) for i in range(n)]; draw(ax); [a.axis('off') for a in ax]; f.savefig(out,dpi=d,facecolor='k'); plt.close(f)
if __name__=='__main__':
    O='../../v2_geometry/comparison_images/'; S=2048/560; w=2048
    def view(y0,y1):
        c=Cam([0,1,0],[0,0,1],[290.5,188.5,289.5],560.001,560.001,2*S); b=pair(c,clip(10.5,570.5,y0,y1,9.5,569.5),np.zeros((2,2,2),np.float32),fl=.5)[1]; m=R[y0-8:y1-8].max(0); return m,b
    def rng(m): return float(np.percentile(m,1)),float(np.percentile(m,99.7))
    m,b=view(95,155); lo,hi=rng(m); print('1 gray scale',lo,hi,b.shape); a=gray(m,lo,hi).repeat(2,0).repeat(2,1); assert np.array_equal(m,R[87:147].max(0))
    def d(x): [(x[i].imshow(q,interpolation='none'),lab(x[i],N[i]),bar(x[i],100,S,w,w)) for i,q in enumerate((a,b))]
    fig(w,w,2,O+'1_slice_side_by_side_raw.png',d)
    m,b=view(240,300); lo,hi=rng(m); print('2 gray scale',lo,hi); a=gray(m,lo,hi).repeat(2,0).repeat(2,1); q=a.copy(); q[:,w//2:]=b[:,w//2:]
    def d(x):
        x=x[0]; x.imshow(q,interpolation='none'); x.axvline(w/2,color='w',lw=2,ls=(0,(6,5))); bar(x,100,S,w,w)
        for k,n in ((.25,N[0]),(.75,N[1])): x.text(k,1.01,n,transform=x.transAxes,color='w',fontsize=32,fontweight='bold',ha='center',va='bottom')
    fig(w,w,1,O+'2_slice_half_and_half_raw.png',d)
    S=2.4; W_,H_=800,680; c=Cam([.62,.62,-.72],[0,-1,0],[290,172,290],W_,H_,2*S); b=pair(c,T,np.zeros((2,2,2),np.float32),fl=.25)[1]; b=np.clip(b*1.12,0,1); e=Cam([.62,.62,-.72],[0,-1,0],[290,172,290],W_,H_,S); m=mip(R,e.o,e.ex,e.ey,e.ez,e.W,e.H,e.sc,e.L); lo,hi=float(np.percentile(m[m>0],1)),float(np.percentile(m[m>0],99.7)); print('3 gray scale',lo,hi,m.shape,b.shape); a=gray(m,lo,hi)
    def d(x): [(x[i].imshow(q,interpolation='none'),lab(x[i],N[i]),bar(x[i],100,S,*q.shape[:2])) for i,q in enumerate((a,b))]
    fig(e.W,e.H,2,O+'3_whole_block_3d_raw.png',d)
