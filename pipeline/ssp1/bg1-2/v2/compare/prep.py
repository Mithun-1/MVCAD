"""in vivo vessel channel, full lateral resolution, smoothed lightly and with the brightness evened out over depth and field -> vivo.npy, axes (slice, row, col), 0.547 x 0.547 x 1 um"""
import numpy as np,tifffile,glob
from scipy.ndimage import gaussian_filter as g,percentile_filter,zoom,maximum_filter,median_filter
f=glob.glob('C:/Users/Bagchi-Lab-6/Downloads/Hernandez_etal_NatureNeurosci_Panel_I/**/*21x011.tif',recursive=True)[0]
V=tifffile.imread(f)[1::2].astype(np.float32); V=median_filter(V,(3,3,3)); V=g(V,(.6,.8,.8))
s=V[::4,::8,::8]; b=g(percentile_filter(s,30,(9,15,15)),(2,4,4)); m=g(percentile_filter(s,96,(11,17,17)),(3,5,5))-b
up=lambda a: zoom(a,np.array(V.shape)/a.shape,order=1)
b=up(b); m=up(np.maximum(m,14)); V=(V-b)/m; np.save('vivo.npy',np.clip(V,0,3).astype(np.float16)); print(np.percentile(V[::10],[5,50,90,95,99,99.9]))
