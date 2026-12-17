import json,sys
r=json.load(open(sys.argv[1]+'_report.json'))
for x in r['report']:
    if not x['ok']: a=x['at']; print(x['i'],x['pieces'],[round(a[2]-10),round(a[1]-10),round(a[0]-10)] if isinstance(a,list) else a,x['error'][:120],x['names'][:8])
