import sys,numpy as np
M=np.load('work/v2_model.npz'); P,off,runs,D,J=M['P'],M['off'],M['runs'],M['D'],M['J']
def near(x,R=14):
    print('== at',np.round(x,1))
    for k in range(len(off)-1):
        p=P[off[k]:off[k+1]]; d=np.linalg.norm(p-x,axis=1); i=d.argmin()
        rr=[(a,b,q) for c,a,b,q in runs[runs[:,0]==k] if a<=i<=b]
        if d[i]-D[rr[0][2]]/2<R*.5:
            js=[(int(j),int(s),'through start end'.split()[kd],np.round(np.linalg.norm(p[s]-x),1)) for j,c,s,kd in J[J[:,1]==k] if np.linalg.norm(p[s]-x)<25]
            t=p[min(i+2,len(p)-1)]-p[max(i-2,0)]; t/=np.linalg.norm(t)
            print(' strand',k,'n',len(p),'i',i,'dist',d[i].round(2),'segs',[(int(q),float(D[q].round(1)),b-a) for a,b,q in rr],'dir',t.round(2),'joints',js)
for a in sys.argv[1:]: near(np.array([float(z) for z in a.split(',')]))
