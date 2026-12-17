"""rounding with the radius lowered only where walls would touch: python fillet_loop.py IN.npz OUTPREFIX RHO"""
import sys,json,subprocess,numpy as np; inp,pre,RHO=sys.argv[1],sys.argv[2],float(sys.argv[3]); sys.argv=['x']; from fillet import *; sys.path.insert(0,'../verify_cfd'); from closeana import close_analysis,cluster
g,V=load_tubes(); PA=pairs(g,V,RHO); D=build(g,V,PA,RHO,{}); over={}
cp=np.array([D[0][D[5][p]:D[6][p]][min(np.searchsorted(D[2][D[5][p]:D[6][p]],D[7][p]),D[6][p]-D[5][p]-1)] for p in range(len(PA))])
def spots(f):
    d=np.load(f); r=close_analysis(d['X'],d['T'].astype(np.int64),.4,6.,False); k=r['facing']&r['far']; P=.5*(r['S'][r['s'][k]]+r['Q'][k]) if k.any() else np.zeros((0,3)); return np.vstack([P,d['bad']]) if 'bad' in d else P,len(d['bad']) if 'bad' in d else 0
old,_=spots(inp); to=cKDTree(old) if len(old) else None; print('wall gaps under 0.4 um before rounding',len(old),flush=True)
for it in range(6):
    json.dump(over,open(pre+'_over.json','w')); subprocess.run([sys.executable,'fillet.py',inp,pre+'_a.npz',str(RHO),pre+'_over.json'],check=True,stdout=subprocess.DEVNULL); o=subprocess.run([sys.executable,'remesh.py',pre+'_a.npz',pre+'_b.npz'],check=True,capture_output=True,text=True).stdout.splitlines(); print(*o[-3:],sep='\n')
    P,nb_=spots(pre+'_b.npz'); n=len(P); P=np.vstack([p for p in P if to is None or to.query(p)[0]>1.5 or any((p==q).all() for q in P[n-nb_:])] or [np.zeros((0,3))]); 
    if not len(P): print('no new contacts'); break
    q=np.unique(np.concatenate(cKDTree(cp).query_ball_point(P,7.))).astype(int); near1=np.unique(cKDTree(cp).query(P)[1]); q=np.union1d(q,near1)
    for k in q: over[int(k)]=over.get(int(k),1.)*.65
    print('round',it,'spots',len(P),P[:3].round(1).tolist(),'junction pairs lowered',len(q),'total',len(over),flush=True)
r=RHO*np.array([over.get(k,1.) for k in range(len(PA))]); print('radius per junction pair: 3 um',(r==RHO).sum(),'lower',(r<RHO).sum(),'lowest',r.min())
