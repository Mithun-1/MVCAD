"""regions the mesher cannot finish: leave out the surfaces it is stuck on (filled later). python mesh_fix.py ../build/t6"""
import sys,os,re,glob,subprocess,json; from concurrent.futures import ThreadPoolExecutor; from collections import Counter
G=r'C:\Users\Bagchi-Lab-6\Desktop\gmsh.exe'; pre=os.path.abspath(sys.argv[1]).replace('\\','/'); W=pre+'_regmsh'
FORCE=json.loads(sys.argv[2]) if len(sys.argv)>2 else {}
for k in FORCE: os.path.exists(f'{W}/{k}.msh') and os.remove(f'{W}/{k}.msh')
ids=[i for i in (os.path.basename(f)[:-5] for f in glob.glob(pre+'_reg/*.brep')) if not os.path.exists(f'{W}/{i}.msh')]
def one(i):
    src=open(f'{W}/{i}.geo').read(); skip=set(FORCE.get(i,[]))
    for k in range(12):
        hide=f"Mesh.MeshOnlyVisible=1; Hide{{ Surface{{{','.join(map(str,sorted(skip)))}}}; }}\n" if skip else ''
        s=src.replace('Mesh 2;',hide+'Mesh 2;').replace('Physical Surface(1)={s()};','Physical Surface(1)={s()};'); f=f'{W}/{i}_fix.geo'; open(f,'w').write(s); log=f'{W}/{i}_fix.log'
        with open(log,'w') as L:
            try: subprocess.run([G,f,'-','-nt','1'],stdout=L,stderr=subprocess.STDOUT,timeout=75)
            except subprocess.TimeoutExpired: pass
        if os.path.exists(f'{W}/{i}.msh'): break
        c=re.findall(r'elements remain invalid in surface (\d+)',open(log,errors='ignore').read()); new=({int(c[-1])} if c else set())|{int(a) for a,n in Counter(c).items() if n>=4}
        if not new-skip: return i,'stuck without a message',sorted(skip)
        skip|=new
    return i,os.path.exists(f'{W}/{i}.msh'),sorted(skip)
with ThreadPoolExecutor(6) as ex: R=list(ex.map(one,ids))
print(R); json.dump(R,open(pre+'_regmsh_skip.json','w'))
