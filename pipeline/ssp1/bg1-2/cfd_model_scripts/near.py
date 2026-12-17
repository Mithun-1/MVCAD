import sys,json,pickle,numpy as np; from s3_graph import plen
g=pickle.load(open(sys.argv[1],'rb')); r=float(sys.argv[3]) if len(sys.argv)>3 else 14
for q in json.loads(sys.argv[2]):
    print('==',q)
    for ci,c in enumerate(g['C']):
        for e,a,b in g['ename'][ci]:
            P=g['X'][c[a:b+1]]; d=np.linalg.norm(P-q,axis=1)
            if d.min()<r: k=len(P)//2; print('  V%04d e%d L%.0f R%.1f dist%.1f  %s -> mid %s -> %s'%(ci+1,e,plen(P),np.median(g['R'][c[a:b+1]]),d.min(),P[0].round().astype(int),P[k].round().astype(int),P[-1].round().astype(int)))
