import sys,numpy as np; from surf import load
X,T,od,oi,ring=load(sys.argv[1]); M=np.load('work/v2_model.npz'); oe=M['open']; D=M['D']; runs=M['runs']; rows=[]
for k,(c,e) in enumerate(oe):
    R=runs[runs[:,0]==c]; d=D[R[0 if e==0 else -1][3]]; f=oi[k,0]; ax=(f-1)//2; o=[q for q in range(3) if q!=ax]; P=X[ring[k]][:,o]; cd=M['open_xyz'][k][o]; r=np.linalg.norm(P-cd,axis=1); r2=np.linalg.norm(P-od[k,:3][o],axis=1); rows.append((r.max()/r.min(),d,2*np.sqrt(od[k,3]/np.pi),np.linalg.norm(od[k,:3][o]-cd),r2.max()/r2.min(),k+1))
r=np.array(rows); print('round about the axis point median/max',np.median(r[:,0]).round(4),r[:,0].max().round(4),'about centroid',np.median(r[:,4]).round(4),r[:,4].max().round(4),'| diameter/design min/max',(r[:,2]/r[:,1]).min().round(4),(r[:,2]/r[:,1]).max().round(4),'| centre shift max',r[:,3].max().round(3))
for x in r[np.argsort(-r[:,0])][:8]: print(x.round(3))
