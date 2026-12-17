"""read the big INP back, compare with the arrays, then search for self-intersections"""
import sys,numpy as np,time; sys.path.insert(0,'../verify_cfd'); from selfint import find_intersections
p=sys.argv[1]; d=np.load(p+'.npz'); X,T=d['X'],d['T']; order=np.argsort(d['comp'],kind='stable'); T=T[order]; mode=None; nn=ne=ns=0; bad=0; dx=0.
with open(p+'.inp') as f:
    buf=[]
    def flush():
        global nn,ne,bad,dx
        if not buf: return
        A=np.array([l.split(',') for l in buf],float); 
        if mode=='n': bad+=(A[:,0]!=np.arange(nn+1,nn+len(A)+1)).sum(); dx=max(dx,abs(A[:,1:]-X[nn:nn+len(A)]).max()); nn+=len(A)
        else: bad+=(A[:,0]!=np.arange(ne+1,ne+len(A)+1)).sum()+(A[:,1:]!=T[ne:ne+len(A)]+1).any(1).sum(); ne+=len(A)
        buf.clear()
    for l in f:
        if l[0]=='*':
            if mode in('n','e'): flush()
            u=l.upper(); mode='n' if u.startswith('*NODE') else 'e' if u.startswith('*ELEMENT') else None; ns+=u.startswith('*NSET'); continue
        if mode in ('n','e'):
            buf.append(l)
            if len(buf)==500000: flush()
print('read back: nodes',nn,len(X),'triangles',ne,len(T),'node sets',ns,'mismatches',bad,'largest coordinate rounding',dx,flush=True); del d
t=time.time(); P,tested,_=find_intersections(X,T.astype(np.int64)); print('intersecting triangle pairs',len(P),'tested',tested,'%.0fs'%(time.time()-t),flush=True)
if len(P): print(X[T[P]].mean((1,2)).round(1).tolist()[:20])
