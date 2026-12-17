"""tightest bend of every vessel against its radius: bend radius / vessel radius, measured on a smooth centerline"""
import numpy as np,sys
def curv(p):
    s=np.r_[0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]; k=np.zeros(len(p))
    a,b,c=p[:-2],p[1:-1],p[2:]; A=np.linalg.norm(np.cross(b-a,c-a),axis=1); k[1:-1]=2*A/np.maximum(np.linalg.norm(b-a,axis=1)*np.linalg.norm(c-b,axis=1)*np.linalg.norm(c-a,axis=1),1e-12); return s,k
if __name__=='__main__':
    M=np.load(sys.argv[1] if len(sys.argv)>1 else 'work/v2_model.npz'); P,off,runs,D,cls=(M[k] for k in('P','off','runs','D','cls')); oe=M['open']; R=[]
    num={}
    for k,(c,e) in enumerate(oe): num.setdefault(int(c),{})[int(e)]=k+1
    for c,a,b,q in runs.tolist():
        p=P[off[c]+a:off[c]+b+1]
        if len(p)<3: continue
        s,k=curv(p); f=k*D[q]/2; i=int(f.argmax()); R.append((f[i],q+1,c+1,cls[q],D[q],1/max(k[i],1e-9),p[i].round(1),round(min(s[i],s[-1]-s[i]),1),round(s[-1]),num.get(c,{})))
    R.sort(key=lambda r:-r[0]); print('segments whose wall folds (bend radius < vessel radius):',sum(r[0]>1 for r in R),'| within 1.25x:',sum(r[0]>.8 for r in R),'| within 1.5x',sum(r[0]>.667 for r in R))
    for r in R[:45]: print('fold %.2f seg %d vessel %d %s D %.1f bend radius %.1f at %s, %s um from segment end of %s, openings %s'%r)
