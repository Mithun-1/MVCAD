"""original stack (724 pages = 2 channels x 362 slices, 1024 x 1024) -> vessel channel at full resolution"""
import numpy as np,tifffile,glob
f=glob.glob('C:/Users/Bagchi-Lab-6/Downloads/Hernandez_etal_NatureNeurosci_Panel_I/**/*21x011.tif',recursive=True)[0]
A=tifffile.imread(f); R=np.load('D:/Mithun_Files/Hernandez_Fig1_pointcloud/work/raw_vessel_channel_1um.npy',mmap_mode='r')
from scipy.ndimage import zoom
for n,V in (('interleaved 0',A[0::2]),('interleaved 1',A[1::2]),('first half',A[:362]),('second half',A[362:])):
    s=zoom(V[180].astype(float),560/1024,order=1); print(n,V.shape,'match with the 1 um volume r=%.3f'%np.corrcoef(s.ravel(),R[180].astype(float).ravel())[0,1])
