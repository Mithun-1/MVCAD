import numpy as np; from scipy import ndimage as ndi
from skimage.morphology import remove_small_objects
def local_edt(Z,edt):
    m=Z>np.maximum(3.0,.45*ndi.maximum_filter(Z,13)); m=ndi.median_filter(m,3); m=remove_small_objects(m,300); near=ndi.distance_transform_edt(edt==0,)<0
    e=ndi.distance_transform_edt(m).astype(np.float32); far=ndi.distance_transform_edt(edt<=0)>3
    return np.where((edt<=0)&far,e,edt).astype(np.float32)
