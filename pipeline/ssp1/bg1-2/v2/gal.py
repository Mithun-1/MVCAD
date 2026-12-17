import pickle,numpy as np,matplotlib; matplotlib.use('Agg'); import matplotlib.pyplot as plt; import sys
d=pickle.load(open('work/diam.pkl','rb')); net=pickle.load(open('../flow_1d/work/net_lab.pkl','rb')); S=net['S']; M=pickle.load(open('work/meas.pkl','rb')); V=np.load('../../Hernandez_Fig1_pointcloud/work/raw_vessel_channel_1um.npy',mmap_mode='r'); D,ref=d['D'],d['ref']
def show(ax,q,pad=32):
    P=S[q]['P']-10; lo=np.maximum(P.min(0)-pad,0).astype(int); hi=np.minimum(P.max(0)+pad,[560,560,362]).astype(int); axk=int(np.argmin(np.ptp(P,axis=0)))      # look along the shortest extent
    h=P[:,axk]; z0,z1=int(max(h.min()-D[q]*.7-2,0)),int(h.max()+D[q]*.7+3); sl=[slice(lo[k],hi[k]) for k in range(3)]; sl[axk]=slice(z0,z1); I=np.asarray(V[sl[2],sl[1],sl[0]]).max(2-axk).astype(float); u,v=[k for k in range(3) if k!=axk]; I=I if I.shape==(hi[v]-lo[v],hi[u]-lo[u]) else I.T
    ax.imshow(I,cmap='gray',vmax=np.percentile(I,99.5),vmin=np.percentile(I,5),extent=(lo[u],hi[u],hi[v],lo[v]))
    for s in range(len(S)):
        W=S[s]['P']-10; k=((W>=lo)&(W<hi)).all(1)&(W[:,axk]>z0-3)&(W[:,axk]<z1+3)
        if k.sum()<2: continue
        W=np.where(k[:,None],W,np.nan); t=np.gradient(W[:,[u,v]],axis=0); t/=np.maximum(np.hypot(*t.T),1e-6)[:,None]; nn=np.c_[-t[:,1],t[:,0]]
        for sg in (1,-1): ax.plot(W[:,u]+sg*nn[:,0]*S[s]['r'],W[:,v]+sg*nn[:,1]*S[s]['r'],color='#ffb000',lw=.6); ax.plot(W[:,u]+sg*nn[:,0]*D[s]/2,W[:,v]+sg*nn[:,1]*D[s]/2,color='#39d0ff' if s==q else '#4f8f5a',lw=1.3 if s==q else .7)
    ax.set_title('%d %s v1 %.1f img %.1f v2 %.1f  %s'%(q,d['cls'][q],d['D1'][q],d['Dm'][q],D[q],'xyz'[axk]),fontsize=9); ax.axis('off')
if __name__=='__main__':
    q=[int(z) for z in sys.argv[2:]]; fig,a=plt.subplots(3,4,figsize=(20,15.5)); [show(x,s) for x,s in zip(a.ravel(),q)]; fig.tight_layout(); fig.savefig(sys.argv[1],dpi=70)
