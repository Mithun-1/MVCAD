"""Reviewer edits to the network. All coordinates are image (z,y,x) um = (slice, row um, column um).
ops: {"op":"delete","at":[z,y,x]}                      remove the vessel segment nearest the point
     {"op":"trace","pts":[[z,y,x],...],"why":"..."}    follow the image from the first to the last point (through the others);
                                                       an end within 8 um (or the vessel radius) of the network joins it there
     {"op":"line","pts":[...]}                         same but straight lines between the points"""
import json,glob,numpy as np
from scipy import ndimage as ndi
from skimage.graph import route_through_array
from s3_graph import Net,plen,resample,O,SHAPE
_S=None
def image():
    global _S
    if _S is None: _S=np.load(O+r'\sm1.npy',mmap_mode='r')   # SSp1: sigma 1 smoothed volume, read block by block
    return _S
def trace(a,b):
    a,b=np.clip(np.round([a,b]).astype(int),0,SHAPE-1); lo=np.maximum(np.minimum(a,b)-25,0); hi=np.minimum(np.maximum(a,b)+26,SHAPE); B=np.asarray(image()[tuple(slice(l,h) for l,h in zip(lo,hi))],np.float32)
    p20,p99=np.percentile(B,[30,99]); c=1/(np.clip((B-p20)/(p99-p20),0,1)+.04)
    path,_=route_through_array(c,a-lo,b-lo,fully_connected=True,geometric=True); P=np.array(path,float)+lo; P=np.vstack([a,ndi.gaussian_filter1d(P,2,axis=0,mode='nearest')[1:-1],b]); return resample(P,1.)
def nearest(G,p):
    best=(1e9,None,None)
    for e,(a,b,P) in G.E.items():
        d=np.linalg.norm(P-p,axis=1); i=int(d.argmin())
        if d[i]<best[0]: best=(d[i],e,i)
    return best
def attach(G,p,edt):
    """node id at p: an existing node, a new node splitting the nearest vessel, or a new free node"""
    p=np.array(p,float); d,e,i=nearest(G,p); tol=max(8.,1.3*float(edt[tuple(np.clip(np.round(p).astype(int),0,SHAPE-1))]))
    new=max(G.N)+1
    if d>tol: G.N[new]=p; return new,p
    a,b,P=G.E[e]; s=plen(P[:i+1]); L=plen(P)
    if s<4: return a,G.N[a]
    if L-s<4: return b,G.N[b]
    q=P[i].copy(); k=max(G.E)+1; G.N[new]=q; G.E[e]=[a,new,P[:i+1]]; G.E[k]=[new,b,P[i:]]; G.adj[new]=[e,k]; G.adj[b]=[k if x==e else x for x in G.adj[b]] if a!=b else G.adj[b]; return new,q
def apply(G,files,edt,log=print):
    n=0
    for f in files:
        for E in json.load(open(f)):
            try:
                if E['op']=='delete':
                    d,e,_=nearest(G,np.array(E['at'],float))
                    if d>10: log('  delete: nothing near',E['at'],f); continue
                    G.E.pop(e); G.reindex()
                elif E['op']=='uncross':
                    nn=min(G.N,key=lambda k:np.linalg.norm(G.N[k]-E['at']))
                    if np.linalg.norm(G.N[nn]-E['at'])>6: log('  uncross: no junction near',E['at']); continue
                    es=sorted(set(G.adj[nn]),key=lambda e:0); pick=[min(es,key=lambda e:np.linalg.norm(G.E[e][2]-np.array(p,float),axis=1).min()) for p in E['keep']]
                    if len(set(pick))<2: log('  uncross: same vessel',E['at']); continue
                    k=max(G.N)+1; q=np.clip(G.N[nn]+E['shift'],0,SHAPE-1); G.N[k]=q
                    for e in pick:
                        a,b,P=G.E[e]; P=P.copy(); P[0 if a==nn else -1]=q; G.E[e]=[k if a==nn else a,k if a!=nn else b,P]
                    G.reindex()
                else:
                    pts=[np.array(p,float) for p in E['pts']]; a,pa=attach(G,pts[0],edt); pts[0]=pa; G.N[a]=pa; b,pb=attach(G,pts[-1],edt); pts[-1]=pb; N=dict(G.N)
                    P=np.vstack([(trace(x,y) if E['op']=='trace' else resample(np.array([x,y]),1.))[(1 if k else 0):] for k,(x,y) in enumerate(zip(pts[:-1],pts[1:]))]); P[0]=pa; P[-1]=pb
                    G.E[max(G.E)+1]=[a,b,P]; G.N=N; G.reindex()
                n+=1
            except Exception as x: log('  edit failed',E,repr(x))
    log('edits applied',n); return G
