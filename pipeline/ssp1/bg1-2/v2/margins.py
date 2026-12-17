"""patch of every opening against its rim, and what the solver grid sees: cells within two grid cells of a rim must lie in that opening's own patch only"""
import csv,numpy as np; from surf import load
X,T,od,oi,ring=load('final/Hernandez_Fig1_v2_fine.surf'); P=list(csv.DictReader(open('../v2_geometry/pressureBC_InputDeck.csv'))); box=[580,377,580]; m=[]; R=[]
for k in range(242):
    ax=(oi[k,0]-1)//2; o=[q for q in range(3) if q!=ax]; r=X[ring[k]][:,o]; a=[float(P[k][z])*5.2 for z in('dim1_min','dim1_max','dim2_min','dim2_max')]; R.append((int(oi[k,0]),a,r)); s=[(r[:,0].min()-a[0],a[0]<1e-3),(a[1]-r[:,0].max(),a[1]>box[o[0]]-.01),(r[:,1].min()-a[2],a[2]<1e-3),(a[3]-r[:,1].max(),a[3]>box[o[1]]-.01)]; m.append((min([v for v,e in s if not e]+[9]),k+1))
m.sort(); print('smallest margin between a rim and the edge of its patch, um',[(k,round(float(v),2)) for v,k in m[:5]]); ov=sum(R[i][0]==R[j][0] and min(R[i][1][1],R[j][1][1])>=max(R[i][1][0],R[j][1][0]) and min(R[i][1][3],R[j][1][3])>=max(R[i][1][2],R[j][1][2]) for i in range(242) for j in range(i+1,242)); print('patches that overlap',ov)
