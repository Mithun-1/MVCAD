"""writes 4_top_view_raw.png from depth_view.npz (run depth_view.py first)"""
from raw_make import *
q=np.load('depth_view.npz'); m=q['m']; t=q['t'].astype(float); O='../../v2_geometry/comparison_images/'
lo,hi=float(np.percentile(m,1)),float(np.percentile(m,99.8)); print('gray scale',lo,hi); S=2048/560
J=(1-np.exp(-.05*t)); b=cm(np.clip(J**.85*.74,0,1))[...,:3].repeat(2,0).repeat(2,1); a=gray(m,lo,hi).repeat(2,0).repeat(2,1)
def d(x): [(x[i].imshow(p,interpolation='none'),lab(x[i],n),bar(x[i],100,S,2048,2048)) for i,(p,n) in enumerate(((a,'Raw data, max projection, 362 depths'),(b,'Our model, same view')))]
fig(2048,2048,2,O+'4_top_view_raw.png',d)
# dim left side, stretched, with the model's big vessels outlined: are they in the image?
import tifffile; l=m[:,:260].astype(float); f,x=plt.subplots(1,2,figsize=(11,20)); e=np.clip((l-np.percentile(l,1))/(np.percentile(l,90)-np.percentile(l,1)),0,1)
for k in (0,1): x[k].imshow(e,cmap='gray'); x[k].axis('off')
x[1].contour(t[:,:260]>18,[.5],colors='r',linewidths=1); plt.tight_layout(); plt.savefig('p_l.jpg',dpi=60)
