"""centerline of the MVCAD project -> 580 x 377 x 580 frame, same mapping as box580/scripts/rebox.py.  python rebox_curves.py IN.json OUT.json"""
import json,sys,numpy as np
d=json.load(open(sys.argv[1])); P=np.array(d['points'],float); B=np.array(d['box']); assert (B==[579,579,381]).all(); k=4.5/4
g=lambda c:np.where(c<4,c*k,np.where(c>575,580-(579-c)*k,c+.5))
z=P[:,2]-2; done={}; w_=[]
for c in d['curves']:                       # straight end sections on the old z faces: 2 um shorter, control points kept in proportion
    for e in (c['nodes'][:3],c['nodes'][::-1][:3]):
        p=P[e]; s=0 if p[0,2]<1e-6 else 1 if p[0,2]>381-1e-6 else None
        if s is None: continue
        h=p[:,2] if s==0 else 381-p[:,2]; w=h[2]; assert h[0]<1e-6 and 0<h[1]<w and w>2.5; hn=h*(w-2)/w; w_.append(w-2)
        for i,v in zip(e,hn if s==0 else 377-hn): assert i not in done or abs(done[i]-v)<1e-6; done[i]=float(v); z[i]=v
Q=np.c_[g(P[:,0]),z,580-g(P[:,1])].round(5); assert (Q>=0).all() and (Q<=[580,377,580]).all(),(Q.min(0),Q.max(0)); d['points']=Q.tolist(); d['box']=[580.,377.,580.]; json.dump(d,open(sys.argv[2],'w'))
L=0
for c in d['curves']: L=max(L,0)
print('y-face ends',len(w_),'square length left min/median',min(w_).__round__(2),np.median(w_).round(2)); o=[]
for c in d['curves']:
    D=np.linalg.norm(np.diff(Q[c['nodes']],axis=0),axis=1); o.append(D.min())
print('shortest span',min(o).round(3))
