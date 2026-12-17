"""check of tecplot_view.py: cast the model lumen on the stack's own grid (solid.npy) along the same rays; it must land on the Tecplot picture"""
import re,sys; import matplotlib; matplotlib.use('Agg'); sys.argv=['x',sys.argv[1],sys.argv[2],'34','52','123']
src=open('tecplot_view.py').read().split('v=front(R')[0]; exec(src)
M_=np.load('solid.npy').astype(np.uint16); v=front(M_,o,rt,-up,-e,W//2,H//2,k/2,Lr,0,1,.12); s=(v>.2).repeat(2,0).repeat(2,1); s=np.pad(s,((0,H-s.shape[0]),(0,W-s.shape[1])))
print('lumen cast vs Tecplot picture IoU %.3f'%((s&tm).sum()/(s|tm).sum()))
