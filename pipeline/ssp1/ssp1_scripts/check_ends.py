"""Fail (exit 1) if any vessel ends inside the box. python check_ends.py NET.pkl
An end counts as on a face only if s3_graph.exit_face accepts it (within ~13 um of a side or bottom face, heading out).
Later steps (s4b_exits) put every such end exactly on the face; check.py on the mesh checks that again."""
import sys,pickle,numpy as np
from s3_graph import exit_face,SHAPE
N,E,ex,cuts=pickle.load(open(sys.argv[1],'rb')); edt=np.load('../work/edt.npy',mmap_mode='r')
deg={}; 
for e,(a,b,P) in E.items(): deg[a]=deg.get(a,0)+1; deg[b]=deg.get(b,0)+1
bad=[n for n,d in deg.items() if d==1 and n not in ex]
loops=[e for e,(a,b,P) in E.items() if a==b]
print('nodes %d segments %d openings %d interior dead ends %d self-loops %d'%(len(deg),len(E),len(ex),len(bad),len(loops)))
for n in bad[:20]: print('  interior end at s,r,c',np.round(N[n],1).tolist())
sys.exit(1 if bad else 0)
