"""join the block STEP files into one file with one part: python merge_step.py OUT.step NAME IN1 IN2 ..."""
import re,sys; out,name,*src=sys.argv[1:]; num=re.compile(r'#(\d+)'); DROP=('SHAPE_REPRESENTATION','SHAPE_DEFINITION_REPRESENTATION','PRODUCT_DEFINITION_SHAPE','PRODUCT_DEFINITION','PRODUCT_DEFINITION_FORMATION','PRODUCT','PRODUCT_CONTEXT','PRODUCT_DEFINITION_CONTEXT','PRODUCT_RELATED_PRODUCT_CATEGORY','APPLICATION_CONTEXT','APPLICATION_PROTOCOL_DEFINITION')
kind=re.compile(r'#\d+ ?= ?([A-Z_0-9]*)'); off=0; total=0; items=[]; rep=None
with open(out,'w',newline='\n',buffering=1<<24) as g:
    for q,p in enumerate(src):
        mx=0; indata=False; ent=[]; dropped=set()
        def put():
            global rep,total
            s=''.join(ent); k=kind.match(s).group(1)
            if k=='SHAPE_REPRESENTATION': a,b=s.index('(',s.index(',')),s.index(')',s.index(',')); ids=[int(x)+off for x in num.findall(s[a:b])]; items.extend(ids if q==0 else ids[1:])
            if k=='SHAPE_REPRESENTATION' and q==0: rep=(int(num.match(s).group(1)),int(num.findall(s)[-1])); return
            if q and k in DROP: dropped.add(int(num.match(s).group(1))); return
            total+=1; g.write(num.sub(lambda m:'#%d'%(int(m.group(1))+off),s) if off else s)
        for l in open(p):
            if not indata:
                if q==0: g.write(l)
                indata=l.startswith('DATA;'); continue
            if l.startswith('ENDSEC'): break
            ent.append(l)
            if l.rstrip().endswith(';'): mx=max(mx,int(num.match(ent[0]).group(1))); put(); ent=[]
        assert not ent; off+=mx; print(p.split('/')[-1],'last id',mx,'dropped',len(dropped),flush=True)
    g.write('#%d = SHAPE_REPRESENTATION(\'\',(%s),#%d);\n'%(rep[0],',\n    '.join('#%d'%i for i in items),rep[1])); g.write('ENDSEC;\nEND-ISO-10303-21;\n')
print('entities',total+1,'shapes in the part',len(items)-1)
# every reference must point at something that exists
import numpy as np; d=np.zeros(off+2,bool); r=np.zeros(off+2,bool); n=0
for l in open(out):
    ids=num.findall(l)
    if l[0]=='#' and '=' in l[:14]: i=int(ids[0]); assert not d[i]; d[i]=1; n+=1; ids=ids[1:]
    for i in ids: r[int(i)]=1
print('read back entities',n,'dangling references',int((r&~d).sum()))
