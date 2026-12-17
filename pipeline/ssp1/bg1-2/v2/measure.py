"""one image diameter per vessel segment from the raw stack: straightened, station-averaged lateral profile + per-station spread. -> work/meas.pkl"""
import sys,pickle,numpy as np; from scipy import ndimage as ndi; from scipy.spatial import cKDTree
sys.path.insert(0,'../cfd_model/scripts'); from s4_geometry import frame,tang
V=np.load('../../Hernandez_Fig1_pointcloud/work/raw_vessel_channel_1um.npy').astype(np.float32); V[:,-1]=V[:,-2]; V[:,:,-1]=V[:,:,-2]; V=ndi.gaussian_filter(V,.6)
g=pickle.load(open('../cfd_model/work/geom10.pkl','rb')); net=pickle.load(open('../flow_1d/work/net_lab.pkl','rb')); S=net['S']; A=np.linspace(0,2*np.pi,24,endpoint=False); SH=np.array(V.shape)
XI=g['X0']; tree=cKDTree(g['X'][:,::-1]+10); out=[]
def fw(p,r):
    """half-maximum radius of one radial profile"""
    core=np.median(p[r<max(1.,.35*RG)]); lo=np.percentile(p[(r>1.5*RG)|(r>r[-1]*.7)],25); h=lo+.5*(core-lo); b=np.where(p<h)[0]; b=b[b>0]
    if core<=lo or not len(b): return np.nan,core,lo
    k=b[0]; return r[k-1]+(p[k-1]-h)/max(p[k-1]-p[k],1e-6)*(r[1]-r[0]),core,lo
for q,s in enumerate(S):
    i=tree.query(s['P'])[1]; P=XI[i]; L=s['s']; ra=max([S[j]['D']/2 for j in net['at'][s['a']] if j!=q] or [0]); rb=max([S[j]['D']/2 for j in net['at'][s['b']] if j!=q] or [0]); RG=max(s['D']/2,1.8)
    u=np.arange(0,L[-1]+.01,1.); Q=np.c_[tuple(np.interp(u,L,P[:,k]) for k in range(3))]; ina=((Q>0)&(Q<SH-1)).all(1); m=(u>min(ra+2,.4*L[-1]))&(u<L[-1]-min(rb+2,.4*L[-1]))&ina
    if m.sum()<2: m=ina if ina.sum()>=2 else np.ones(len(u),bool)
    T=tang(Q) if len(Q)>3 else np.repeat((Q[-1:]-Q[:1])/max(np.linalg.norm(Q[-1]-Q[0]),1e-6),len(Q),0); e1,e2=frame(T); d=np.cos(A)[None,:,None]*e1[:,None]+np.sin(A)[None,:,None]*e2[:,None]; R=np.arange(0,2.4*RG+6,.25)
    pr=ndi.map_coordinates(V,(Q[m][:,None,None]+d[m][:,:,None]*R[None,None,:,None]).reshape(-1,3).T,order=1,mode='nearest').reshape(m.sum(),24,len(R)); lat=np.abs(d[m][:,:,0])<.5
    lo=np.sort(pr.mean(2),1)[:,:1]; W=np.where(lat[...,None],pr,np.nan); ray=np.nanpercentile(W,35,axis=1)     # neighbours brighten some rays: lower side of the rays
    med=np.nanmedian(W.reshape(-1,len(R)),0); r_all,core,bg=fw(np.nanmedian(ray,0),R); st=np.array([fw(ndi.uniform_filter1d(ray,min(5,len(ray)),axis=0)[k],R)[0] for k in range(len(ray))]); ok=np.isfinite(st); zz=np.nanstd(V[tuple(np.clip(Q[m]+d[m][:,0]*R[-1],0,SH-1).astype(int).T)])
    out.append(dict(r=r_all,n=int(m.sum()),core=core,bg=bg,st=np.nanpercentile(st,[10,25,50,75,90]) if ok.sum()>1 else np.full(5,r_all),prof=st,u=u[m],vert=float(np.abs(T[:,0]).mean()),inside=float(ina.mean()),snr=(core-bg)/max(zz,1e-3)))
pickle.dump(out,open('work/meas.pkl','wb')); Dm=2*np.array([o['r'] for o in out]); D=np.array([s['D'] for s in S]); ok=np.isfinite(Dm); print('measured',ok.sum(),'of',len(S),'| ratio to v1 pct 5/25/50/75/95',np.percentile((Dm/D)[ok],[5,25,50,75,95]).round(2))
for a,b in ((0,5),(5,7),(7,10),(10,15),(15,35)): k=ok&(D>=a)&(D<b); print('v1 D %d-%d'%(a,b),k.sum(),np.percentile((Dm/D)[k],[5,25,50,75,95]).round(2),'spread inside (p90-p10)/p50',np.nanmedian([(o['st'][4]-o['st'][0])/o['st'][2] for o,z in zip(out,k) if z]).round(2))
