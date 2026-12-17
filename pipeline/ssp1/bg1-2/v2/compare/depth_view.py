"""max projection of the raw stack through all 362 slices (the picture Mithun sent) next to the model, seen straight down, on the stack's own pixel grid"""
from raw3d import *
P0='C:/Users/Bagchi-Lab-6/.claude/uploads/1b103300-2e3b-49b4-886e-1ab89d11b9a4/fabb0513-image.png'
m=R.max(0); lo,hi=float(m.min()),float(np.percentile(m,99.8)); print('raw max projection',m.shape,m.min(),m.max(),'gray scale',lo,hi)
M_=np.load('solid.npy'); print('model on pixel grid',M_.shape)
# see-through model: light passes the lumen, 1 um step, nearer vessels do not hide deeper ones
t=M_.sum(0).astype(float); J=1-np.exp(-.055*t); sm=lambda a: np.clip(a,0,1)
# same picture from the surface itself, shaded, 2 x 2 samples per pixel
c=Cam([0,1,0],[0,0,1],[290.5,188.5,289.5],560.001,560.001,2*1024/560); Z,N_=c.model(X,clip(10.5,570.5,0,377,9.5,569.5)); np.savez_compressed('depth_view.npz',m=m,t=t.astype(np.float32),Z=Z.astype(np.float32),N=N_.astype(np.float32))
# does it line up: share of the model's thick and thin columns on bright pixels, and best shift
g=ndi.gaussian_filter(m.astype(float),1); g=g-ndi.gaussian_filter(g,20); q=sm(J)-ndi.gaussian_filter(sm(J),20); F=np.fft.ifft2(np.fft.fft2(g)*np.conj(np.fft.fft2(q))).real; s=np.unravel_index(F.argmax(),F.shape); print('best shift raw vs model, pixels (row, col):',[int((k+512)%1024-512) for k in s],'correlation at 0 shift %.3f'%np.corrcoef(g.ravel(),q.ravel())[0,1],'model flipped %.3f %.3f'%(np.corrcoef(g.ravel(),q[::-1].ravel())[0,1],np.corrcoef(g.ravel(),q[:,::-1].ravel())[0,1]))
# is the raw panel the picture that was sent
I=plt.imread(P0)[...,:3].mean(2); w=I[21:433,35:447]; from scipy.ndimage import zoom
print('match with the picture sent r=%.3f'%np.corrcoef(zoom(m.astype(float),np.array(w.shape)/1024,order=1).ravel(),w.ravel())[0,1])
f,x=plt.subplots(1,3,figsize=(30,10),facecolor='k'); x[0].imshow(m,cmap='gray',vmin=lo,vmax=hi); x[1].imshow(cm(sm(J*.82))); d=np.clip(1-.7*np.clip((Z-Z[Z<1e8].min())/362,0,1),0,1); s=np.clip(-N_@np.array([-.3,-.4,.87]),0,1); x[2].imshow(cm(np.clip(np.where(Z<1e8,(.2+.65*s)*d,0)*.9,0,1))); [a.axis('off') for a in x]; plt.tight_layout(); plt.savefig('p_d.jpg',dpi=85,facecolor='k')
