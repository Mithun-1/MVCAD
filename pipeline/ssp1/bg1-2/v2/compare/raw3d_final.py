"""whole block, stack's own pixel values against the filled model, same see-through renderer, seen from the side where the stack is bright"""
from raw3d import *
M_=np.load('solid.npy').astype(np.uint16); O='../../v2_geometry/comparison_images/'; S=2.6; g=([-.3,.75,.6],[0,-.6,1],[297,185,290],660,640)
e=Cam(*g,S); I=front(R,e.o,e.ex,e.ey,e.ez,e.W,e.H,e.sc,e.L,55,200,.3); a=gray(I,0,np.percentile(I,99.5))
e2=Cam(*g,2*S); J=front(M_,e2.o,e2.ex,e2.ey,e2.ez,e2.W,e2.H,e2.sc,e2.L,0,1,.055,.4); J=J[:e.H*2,:e.W*2].reshape(e.H,2,e.W,2).mean((1,3)); b=cm(np.clip(J*.82,0,1))[...,:3]
def d(x): [(x[i].imshow(q,interpolation='none'),lab(x[i],N[i]),bar(x[i],100,S,*q.shape[:2])) for i,q in enumerate((a,b))]
fig(e.W,e.H,2,O+'3_whole_block_3d_raw.png',d)
