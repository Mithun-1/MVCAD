# Per-slice corrections for d2_resample.py: (1) remove the step offsets at section boundaries but keep the slow drift
# (cumulative step minus its straight-line fit), (2) even out the background sawtooth inside sections (gain to a
# running median of the per-slice background).  Writes work/slice_corr.csv
import os, numpy as np, pandas as pd
from scipy import ndimage as ndi
ROOT=os.path.join(os.path.dirname(os.path.abspath(__file__)),'..')
S=pd.read_csv(ROOT+'/work/slices.csv'); T=pd.read_csv(ROOT+'/work/steps.csv')
sl=S.slice.values; sec=(sl-1401)//10
cr=np.r_[0,T.step_r.cumsum().values]; cc=np.r_[0,T.step_c.cumsum().values]; ks=np.r_[(1401-1401)//10, (T['first'].values-1401)//10]
k=np.arange(len(cr)); fr=np.polyval(np.polyfit(k,cr,1),k); fc=np.polyval(np.polyfit(k,cc,1),k)
# a section shifted by +s relative to the one before must be moved back by -s; keep the trend
dr=-(cr-fr); dc=-(cc-fc); sec_ix={kk:i for i,kk in enumerate(ks)}
D=pd.DataFrame(dict(slice=sl,dr=[dr[sec_ix[s]] for s in sec],dc=[dc[sec_ix[s]] for s in sec]))
med=S.med.values.astype(float); D['gain']=ndi.median_filter(med,21,mode='nearest')/med
D.to_csv(ROOT+'/work/slice_corr.csv',index=False); print(D.groupby(sec).first().round(2).to_string())
