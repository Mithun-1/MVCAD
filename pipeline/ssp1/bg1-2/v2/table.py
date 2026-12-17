import csv,numpy as np
M=np.load('work/v2_model.npz'); P,off,runs,D,D1,Dm,cls=(M[k] for k in('P','off','runs','D','D1','Dm','cls')); STEP=[8,12,17,24]; R=[]
for c,a,b,q in sorted(runs.tolist(),key=lambda r:r[3]):
    p=P[off[c]+a:off[c]+b+1]; L=np.linalg.norm(np.diff(p,axis=0),axis=1).sum(); R.append((q+1,c+1,'C' if cls[q]=='-' else cls[q]+str(1+int(np.searchsorted(STEP,D[q],side='right'))),*p[len(p)//2].round(1),round(L,1),round(D1[q],2),round(Dm[q],2),round(D[q],2),round(100*(D[q]/D1[q]-1),1)))
with open('final/diameters_v1_v2.csv','w',newline='') as f: w=csv.writer(f); w.writerow('segment,vessel,order,x_um,y_um,z_um,length_um,v1_diameter_um,image_reading_um,v2_diameter_um,change_percent'.split(',')); w.writerows(R)
ch=np.array([r[-1] for r in R]); L=np.array([r[6] for r in R]); print(len(R),'segments | changed over 20%:',(abs(ch)>20).sum(),'= %.1f%% of length'%(100*L[abs(ch)>20].sum()/L.sum()),'| length mm',L.sum()/1e3,'| D range',min(r[9] for r in R),max(r[9] for r in R)); w=[r for r in R if abs(r[-1])>25 and r[7]>9]; print('wide ones',len(w)); [print([float(z) if not isinstance(z,str) else z for z in r]) for r in sorted(w,key=lambda r:-r[7])[:10]]
for t in ('A','V','C'): x=[(r[7],r[9]) for r in R if r[2][0]==t]; print(t,len(x),'median v1 %.1f v2 %.1f'%tuple(np.median(x,0)))
