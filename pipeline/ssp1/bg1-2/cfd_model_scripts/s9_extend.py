"""Reviewed network + vessels found by the local-contrast search. Joins loose ends to the network, to each other, or to a face along bright paths; loose rest is pruned.
writes work/net_ext.pkl, work/edt2.npy"""
from s3_graph import *; import edits,glob,sys,pickle; from skimage.graph import MCP_Geometric; from collections import Counter
from s8_tools import local_edt
log=print; Z=np.load(O+r'\z.npy'); edt=np.load(O+r'\edt.npy')
nodes,edges=pickle.load(open(O+r'\skel_raw.pkl','rb')); G=Net(nodes,edges); G=simplify(G,edt); G=edits.apply(G,sorted(glob.glob(O+r'\..\edits\*.json')),edt)
import os
if os.path.exists(O+r'\edt2.npy'): edt2=np.load(O+r'\edt2.npy')
else: edt2=local_edt(Z,edt); np.save(O+r'\edt2.npy',edt2)
edt=edt2
R=lambda p:float(edt[tuple(np.clip(np.round(p).astype(int),0,SHAPE-1))]); ij=lambda P:tuple(np.clip(np.round(P).astype(int),0,SHAPE-1).T)
# add the missed pieces (not those lying inside an existing wide vessel)
T=np.vstack([p for *_,p in G.E.values()]); tr=cKDTree(T); tR=edt[ij(T)]; add=0.; new=set(); import json
DEL=cKDTree(np.array([q['at'] for f in glob.glob(O+r'\..\edits\*.json') for q in json.load(open(f)) if q['op']=='delete'],float))
for o in pickle.load(open(O+r'\missed_local.pkl','rb')):
    M=Net({},[]); ids={}
    for p in o['es']:
        ends=[]
        for q in (tuple(np.round(p[0],1)),tuple(np.round(p[-1],1))):
            if q not in ids: ids[q]=len(ids); M.N[ids[q]]=np.array(q,float)
            ends.append(ids[q])
        M.E[len(M.E)]=[*ends,p.astype(float)]
    M.reindex(); M.merge2()
    while True:   # spurs of the skeleton
        k=[e for e,(a,b,P) in M.E.items() if (M.deg(a)==1)!=(M.deg(b)==1) and plen(P)<9]
        if not k: break
        M.drop(k); M.merge2()
    bad=[]
    for e,(a,b,P) in M.E.items():
        d,i=tr.query(P); z=Z[ij(P)]
        if np.median(d-1.3*np.maximum(tR[i],2))<4 and plen(P)>6 or np.median(z)<4.2 or DEL.query(P)[0].min()<5 or np.median(P[:,0])<22 or edt[ij(P)].max()>7: bad.append(e)
    M.drop(bad); M.merge2()
    H=nx.Graph((a,b) for a,b,_ in M.E.values())
    for c in nx.connected_components(H):
        es={e for n in c for e in M.adj[n]}
        if sum(plen(M.E[e][2]) for e in es)<18: continue
        off=max(G.N)+1; mp={n:off+k for k,n in enumerate(c)}
        for n in c: G.N[mp[n]]=M.N[n]
        for e in es:
            a,b,P=M.E[e]; P=P.copy(); Q=ndi.gaussian_filter1d(P,1.5,axis=0,mode='nearest'); Q[0]=M.N[a]; Q[-1]=M.N[b]; k=max(G.E)+1; G.E[k]=[mp[a],mp[b],Q]; add+=plen(Q)
        new|=set(mp.values())
N=dict(G.N); G.reindex(); log('added pieces mm',round(add/1000,2)); 
# snap junction nodes of one piece that coincide up to rounding are shared already; now bridge loose ends
def bridge(G,maxlen=26):
    made=0; gl=0.
    owner=np.full(SHAPE,-1,np.int32)
    for e,(a,b,P) in G.E.items(): owner[ij(resample(P,.7))]=e
    for n in [n for n in G.N if G.deg(n)==1 and n in new]:
        if n not in G.N or G.deg(n)!=1: continue
        e=G.adj[n][0]; a,b,P=G.E[e]; Q=P if a==n else P[::-1]; p=G.N[n]
        if exit_face(Q,R(Q[min(len(Q)-1,8)])): continue
        c=np.clip(np.round(p).astype(int),0,SHAPE-1); lo=np.maximum(c-maxlen,0); hi=np.minimum(c+maxlen+1,SHAPE); sl=tuple(slice(l,h) for l,h in zip(lo,hi))
        z=Z[sl]; cost=1/(np.clip(z,0,8)/8+.06); t=endtan(resample(Q,1.)); gr=np.stack(np.meshgrid(*[np.arange(l,h) for l,h in zip(lo,hi)],indexing='ij'),-1)-p; dd=np.linalg.norm(gr,axis=-1)+1e-6; cosang=(gr@t)/dd; cost=cost*np.where(cosang>-.2,1,3.)
        own=owner[sl].copy(); ring=np.linalg.norm(resample(Q,1.)-p,axis=1)
        # own vessel only allowed as target far along itself
        mine=own==e; own[mine]=-1
        m=MCP_Geometric(cost,fully_connected=True); C,_=m.find_costs([tuple(c-lo)])
        tg=own>=0
        # cost to targets, discounted by being inside the target vessel
        best=None
        if tg.any():
            I=np.argwhere(tg); v=C[tg]-1.*np.minimum(edt[sl][tg],15); k=int(v.argmin()); best=('net',tuple(I[k]),v[k])
        fb=np.zeros(z.shape,bool)
        for ax in range(3):
            s=[slice(None)]*3
            if lo[ax]==0: s[ax]=0; fb[tuple(s)]=True
            s=[slice(None)]*3
            if hi[ax]==SHAPE[ax]: s[ax]=-1; fb[tuple(s)]=True
        if fb.any():
            I=np.argwhere(fb); v=C[fb]; k=int(v.argmin())
            if best is None or v[k]<.7*best[2]: best=('face',tuple(I[k]),v[k])
        if best is None: continue
        path=np.array(m.traceback(best[1]))+lo; L=plen(path.astype(float)) if len(path)>1 else 0
        zz=ndi.uniform_filter1d(Z[ij(path)],5,mode='nearest'); inside=np.zeros(len(path),bool)
        if best[0]=='net':
            q=path[-1]; inside=np.linalg.norm(path-q,axis=1)<1.2*R(q)+1
        zo=zz[~inside] if (~inside).any() else np.array([9.])
        ok=zo.mean()>3.6 and zo.min()>2.2 or (best[0]=='face' and L<8)
        if not ok or L>34: continue
        PP=path.astype(float); PP[0]=p
        if len(PP)>6: PP=ndi.gaussian_filter1d(PP,2,axis=0,mode='nearest'); PP[0]=p; PP[-1]=path[-1]
        if best[0]=='net':
            b2,q=edits.attach(G,PP[-1],np.zeros_like(edt) if False else edt); PP[-1]=q; keep=G.N[b2]=q
        else: b2=max(G.N)+1; G.N[b2]=PP[-1]
        if b2==n: continue
        if len(PP)<2: PP=np.vstack([p,G.N[b2]])
        k=max(G.E)+1; G.E[k]=[n,b2,PP]; G.N[n]=p; G.reindex()
        for f,(x,y,W) in G.E.items():
            if n in(x,y) or b2 in(x,y): owner[ij(resample(W,.7))]=f
        made+=1; gl+=L
    log('bridges',made,round(gl/1000,2),'mm'); return made
for k in range(3):
    if not bridge(G): break
    G.merge2()
G=simplify(G,edt)
E2=sys.argv[sys.argv.index('--edits2')+1].split(',') if '--edits2' in sys.argv else sorted(glob.glob(O+r'\..\edits2\*.json'))
if E2: G=edits.apply(G,E2,edt); G=simplify(G,edt)
G,ex,cuts=prune(G,edt)
H=nx.Graph((a,b) for a,b,_ in G.E.values()); comp=sorted(nx.connected_components(H),key=len)[::-1]; small=[]
for c in comp[1:]:
    es={e for n in c for e in G.adj[n]}; L=sum(plen(G.E[e][2]) for e in es); w=np.median(np.concatenate([edt[ij(G.E[e][2])] for e in es]))
    log('separate piece',len(c),'L',round(L),'R',round(float(w),1),np.round(G.N[next(iter(c))]),'kept' if L>=150 else 'dropped')
    if L<150: small+=es
G.drop(small); ex={n:f for n,f in ex.items() if n in G.N}
print('nodes',len(G.N),'edges',len(G.E),'mm',round(sum(plen(P) for *_,P in G.E.values())/1000,1),'deg',Counter(G.deg(n) for n in G.N)); print('exits',Counter(ex.values())); print('short <6um',sum(plen(P)<6 for *_,P in G.E.values()))
pickle.dump((G.N,G.E,ex,cuts),open(sys.argv[sys.argv.index('--out')+1] if '--out' in sys.argv else O+r'\net_ext.pkl','wb'))
