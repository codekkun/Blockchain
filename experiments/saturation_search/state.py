from pathlib import Path
import json
ROOT = Path(__file__).resolve().parents[2]

def configs():
    base = ROOT / 'configs/02_saturation/version3'
    return {k: json.loads((base / (k+'.json')).read_text(encoding='utf8'))
            for k in ('cpu_profiles','coarse','fine','criteria')}

def next_search():
    base = ROOT / 'results/02_saturation'
    ids = [int(p.name[7:]) for p in base.glob('search_*') if p.name[7:].isdigit()]
    return base / f'search_{max(ids, default=0)+1:03d}'
