from .detector import classify
from .state import configs
cfg=configs()['coarse']
plan=[('warmup',cfg['preheat_tps'],cfg['preheat_seconds'])]+[('raw',t,cfg['seconds']) for t in cfg['targets']]

def point(rows):
    assert [(r['kind'],r['target']) for r in rows]==[(k,t) for k,t,_ in plan[:len(rows)]]
    return plan[len(rows)] if len(rows)<len(plan) else None

def next_action(profile,*,valid,candidate):
    if not valid:return 'INTERRUPTED'
    return 'WAITING_FOR_APPROVAL' if candidate else 'NOT_FOUND'

def decision(rows,rules):
    ordered=sorted((r for r in rows if r['kind']=='raw'),key=lambda r:r['target'])
    last=None
    labels=[]
    for r in ordered:
        growth=r['delay']/last-1 if last and r['delay'] is not None else None
        label=classify(r['target'],r['actual'],r['total'],r['backlog'],growth,rules)
        r.update(label=label,delay_growth=growth)
        labels.append(label)
        last=r['delay'] if label!='INVALID' else None
    if len(labels)==3:
        for i in range(4):
            if labels==['TRACKING']*i+['OVERLOAD_CANDIDATE']*(3-i):
                return (100*i if i else None,100*(i+1) if i<3 else None)
    return None,None
