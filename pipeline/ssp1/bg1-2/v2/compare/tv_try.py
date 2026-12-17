import sys; import matplotlib; matplotlib.use('Agg'); sys.argv=['x',sys.argv[1],sys.argv[2],'34','52','123']
exec(open('tecplot_view.py').read().split('v=front(R')[0])
a=mip(R,o,rt,-up,-e,W//3,H//3,k/3,Lr).astype(float); b=front(R,o,rt,-up,-e,W//3,H//3,k/3,Lr,45,170,.2)
f,x=plt.subplots(1,3,figsize=(36,11),facecolor='k')
x[0].imshow(np.clip((a-60)/(np.percentile(a,99.7)-60),0,1),cmap='gray'); x[0].set_title('max along each ray, linear',color='w',fontsize=24)
x[1].imshow(np.clip((a-60)/(np.percentile(a,99.7)-60),0,1)**.7,cmap='gray'); x[1].set_title('max along each ray, gamma .7',color='w',fontsize=24)
x[2].imshow(np.clip(b/np.percentile(b,99.5),0,1),cmap='gray'); x[2].set_title('front 45-170 op .2',color='w',fontsize=24)
[q.axis('off') for q in x]; plt.tight_layout(); plt.savefig(sys.argv[2],dpi=55,facecolor='k')
