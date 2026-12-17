import sys,subprocess,json; from PIL import Image
pts=json.loads(sys.argv[2]); geom=sys.argv[3]; out=sys.argv[1]; h=int(sys.argv[4]) if len(sys.argv)>4 else 30; ps=[]
for k,(z,y,x) in enumerate(pts): ps+=[subprocess.Popen([sys.executable,'tubeview.py',f'../checks/_s{k}a.png',geom,'0',str(max(z-8,0)),str(z+9),str(y-h),str(y+h),str(x-h),str(x+h)]),subprocess.Popen([sys.executable,'tubeview.py',f'../checks/_s{k}b.png',geom,'1',str(max(0,y-8)),str(y+9),str(z-h),str(z+h),str(x-h),str(x+h)])]
[p.wait() for p in ps]; I=[[Image.open(f'../checks/_s{k}{c}.png').convert('RGB').resize((900,460)) for c in 'ab'] for k in range(len(pts))]; o=Image.new('RGB',(1800,460*len(pts)))
for k,(a,b) in enumerate(I): o.paste(a,(0,460*k)); o.paste(b,(900,460*k))
o.save(out)
