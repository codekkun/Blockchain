import sys,json,re
from experiments.saturation_search.state import configs,next_search
args=sys.argv[1:]
if args==['10','--plan-only']:
    print(json.dumps(dict(configs=configs(),proposed_new_search=str(next_search())),indent=2))
elif len(args)==3 and args[0]=='10' and args[1] in ('--start','--resume','--recover-warmup') and re.fullmatch('search_[0-9]{3,}',args[2]):
    from experiments.saturation_search.runner import execute
    execute(args[2],args[1]!='--start',args[1]=='--recover-warmup')
else:sys.exit('Use --capacity 10 --plan-only or --start/--resume search_NNN')
