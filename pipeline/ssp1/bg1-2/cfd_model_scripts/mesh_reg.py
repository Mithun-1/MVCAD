"""mesh the joined regions with gmsh: python mesh_reg.py ../build/t5 [alg] [ids]"""
import sys,os,json,subprocess,glob; from concurrent.futures import ThreadPoolExecutor
G=r'C:\Users\Bagchi-Lab-6\Desktop\gmsh.exe'; pre=os.path.abspath(sys.argv[1]).replace('\\','/'); W=pre+'_regmsh'; os.makedirs(W,exist_ok=True)
alg=int(sys.argv[2]) if len(sys.argv)>2 else 6; ids=sys.argv[3].split(',') if len(sys.argv)>3 else sorted([os.path.basename(f)[:-5] for f in glob.glob(pre+'_reg/*.brep')],key=lambda i:-os.path.getsize(f'{pre}_reg/{i}.brep'))
NR=12; H=1.3; HMAX=3.0; HMIN=.35
def one(i):
    out=f'{W}/{i}.msh'
    if os.path.exists(out): return i,0,''
    geo=f'''SetFactory("OpenCASCADE");
Geometry.OCCAutoFix=0;
Merge "{pre}_reg/{i}.brep";
General.Verbosity=4;
Mesh.MeshSizeFromCurvature={NR}; Mesh.MeshSizeMax={HMAX}; Mesh.MeshSizeMin={HMIN}; Mesh.MeshSizeFromPoints=0; Mesh.MeshSizeExtendFromBoundary=1; Mesh.Algorithm={alg}; Mesh.Binary=0; Mesh.MshFileVersion=2.2;
s()=Surface{{:}}; b()=CombinedBoundary{{Surface{{s()}};}};
For q In {{0:#b()-1}}
  L=Mass Curve{{Abs(b(q))}}; p()=PointsOf{{Curve{{Abs(b(q))}};}}; n=Ceil(L/{H}); If (#p()<2 || p(0)==p(1)) If (n<{NR}) n={NR}; EndIf If (n>{NR+12}) n=Ceil(n*.5)+{NR//2+6}; EndIf EndIf Transfinite Curve{{Abs(b(q))}}=n+1;
EndFor
Physical Surface(1)={{s()}}; Physical Curve(2)={{b()}};
Mesh 2; Save "{out}";
'''
    f=f'{W}/{i}.geo'; open(f,'w').write(geo)
    try: r=subprocess.run([G,f,'-','-nt','1'],capture_output=True,text=True,timeout=560)
    except subprocess.TimeoutExpired as e: open(f'{W}/{i}.log','w').write((e.stdout if isinstance(e.stdout,str) else (e.stdout or b'').decode(errors='ignore'))); return i,2,'timeout'
    t=r.stdout+r.stderr; bad=[l for l in t.splitlines() if ('rror' in l or 'arning' in l) and '---' not in l and 'full log' not in l and 'summary' not in l]; open(f'{W}/{i}.log','w').write(t)
    return i,(0 if os.path.exists(out) and not bad else 1),' | '.join(bad)[:400]
with ThreadPoolExecutor(11) as ex: R=list(ex.map(one,ids))
bad=[r for r in R if r[1]]; print('regions',len(R),'with messages',len(bad)); [print(r) for r in bad[:60]]; json.dump(bad,open(pre+'_regmsh_bad.json','w'))
