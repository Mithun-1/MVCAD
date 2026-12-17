from raw_make import *
@nb.njit(parallel=True)
def front(V,o,ex,ey,ez,W,H,sc,L,lo,hi,op,step=.5):   # stored pixel values, nearest pixel, nearer vessels cover farther ones
    out=np.zeros((H,W)); nz,nr,nc=V.shape
    for j in nb.prange(H):
        for i in range(W):
            T=1.; I=0.
            for k in range(int(L/step)):
                t=k*step; p=o+ex*i/sc+ey*j/sc+ez*t; c=int(np.floor((p[0]-10.5)/PX)); s=int(np.round(p[1]-8)); r=int(np.floor((569.5-p[2])/PX))
                if c>=0 and s>=0 and r>=0 and c<nc and s<nz and r<nr:
                    e=min(1.,(V[s,r,c]-lo)/(hi-lo))
                    if e>0: al=1-np.exp(-op*e*e*step); I+=T*al*e; T*=1-al
                    if T<.01: break
            out[j,i]=I
    return out
if __name__=='__main__':
    e=Cam([.62,.62,-.72],[0,-1,0],[290,172,290],800,680,1.2); f,x=plt.subplots(2,2,figsize=(20,17),facecolor='k')
    for a,(lo,hi,op) in zip(x.ravel(),((55,200,.3),(65,200,.6),(60,160,.3),(75,220,1.5))): I=front(R,e.o,e.ex,e.ey,e.ez,e.W,e.H,e.sc,e.L,lo,hi,op); a.imshow(np.clip(I/np.percentile(I,99.7),0,1),cmap='gray'); a.set_title((lo,hi,op),color='w'); a.axis('off')
    plt.tight_layout(); plt.savefig('p_f.jpg',dpi=80,facecolor='k')
