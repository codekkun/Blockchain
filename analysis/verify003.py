import json,csv
from pathlib import Path
s=Path('results/02_saturation/search_003')
a=json.loads((s/'checkpoint.json').read_text(encoding='utf8'))
for r in a['completed']:
    if r['kind']=='warmup':continue
    d=s/r['path'];l=d/'ledger'
    ids={};times={}
    for f in l.glob('tx-*.jsonl'):
        for line in f.read_text().splitlines():
            z=json.loads(line)
            if len(z)==4:ids[z[0]]=z[1]
    start=min(int(f.read_text()) for f in l.glob('start-*'))
    blocks={int(x['block']):int(x['commit_ms']) for x in csv.DictReader((l/'blocks.csv').open())}
    for z in json.loads((l/'ledger.json').read_text()):
        assert z[1] not in times and z[3:5]==['fedchain','UpdateLocalModel']
        times[z[1]]=blocks[z[0]]
    assert times.keys()==ids.keys()
    span=(max(times.values())-start)/1000
    actual=sum(start<=t<start+1000*r['send_s'] for t in ids.values())/r['send_s']
    assert abs(len(times)/span-r['total'])<1e-8 and actual==r['actual']
    assert all(x['quota_us']=='15000' and x['cpu']=='2' for x in csv.DictReader((d/'monitoring/cpu.csv').open()))
    print(r['kind'],r['target'],len(times),span,actual,r['total'])
