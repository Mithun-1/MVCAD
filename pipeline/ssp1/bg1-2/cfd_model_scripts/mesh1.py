"""mesh every CAD piece with gmsh (batches), rings between pieces divided by length only so that neighbours agree.
python mesh1.py ../build/t5 [first last]"""
import sys,os,json,subprocess,numpy as np; from concurrent.futures import ThreadPoolExecutor
G=r'C:\Users\Bagchi-Lab-6\Desktop\gmsh.exe'; pre=os.path.abspath(sys.argv[1]); B=pre+'_breps'; W=pre+'_msh'; os.makedirs(W,exist_ok=True)
NR=14; HMAX=2.0; HMIN=.35
meta=json.load(open(B+'/meta.json')); 
if len(sys.argv)>3: meta=meta[int(sys.argv[2]):int(sys.argv[3])]
def one(m):
    i=m['i']; out=f'{W}/{i}.msh'
    if os.path.exists(out): return i,0,''
    keep=','.join(str(k+1) for k,c in enumerate(m['caps']) if not c)
    geo=f'''SetFactory("OpenCASCADE");
Geometry.OCCAutoFix=0;
Merge "{(B+"/"+str(i)+".brep").replace(chr(92),"/")}";
General.Verbosity=2;
Mesh.MeshSizeFromCurvature={NR}; Mesh.MeshSizeMax={HMAX}; Mesh.MeshSizeMin={HMIN}; Mesh.MeshSizeFromPoints=0; Mesh.MeshSizeExtendFromBoundary=1; Mesh.Algorithm=6; Mesh.Binary=0; Mesh.MshFileVersion=2.2;
s()={{{keep}}}; b()=CombinedBoundary{{Surface{{s()}};}};
For q In {{0:#b()-1}}
  L=Mass Curve{{Abs(b(q))}}; n=Ceil(L/{HMAX}); If (n<{NR}) n={NR}; EndIf Transfinite Curve{{Abs(b(q))}}=n+1;
EndFor
Physical Surface(1)={{s()}}; Physical Curve(2)={{b()}};
Mesh 2; Save "{out.replace(chr(92),"/")}";
'''
    f=f'{W}/{i}.geo'; open(f,'w').write(geo)
    try: r=subprocess.run([G,f,'-','-nt','1'],capture_output=True,text=True,timeout=240)
    except subprocess.TimeoutExpired: return i,2,'timeout'
    bad=[l for l in (r.stdout+r.stderr).splitlines() if 'rror' in l or 'arning' in l]
    if os.path.exists(out): os.remove(f)
    return i,(0 if os.path.exists(out) and not bad else 1),' | '.join(bad)[:300]
with ThreadPoolExecutor(11) as ex: R=list(ex.map(one,meta))
bad=[r for r in R if r[1]]; print('pieces',len(R),'with messages',len(bad)); [print(r) for r in bad[:30]]; json.dump(bad,open(pre+'_msh_bad.json','w'))
