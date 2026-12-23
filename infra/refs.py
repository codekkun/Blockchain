"""Resolve local administrator references without copying private material."""
from pathlib import Path
import json
base = Path(__file__).resolve().parents[1]
env = json.loads((base/'configs/common/environment.json').read_text())
org = base/'runtime/fabric-samples/blockchain-network/organizations'
def one(path):
    f, = [f for f in path.iterdir() if f.is_file()]
    return str(f)
refs = {}
for i in (1,2):
    name = f'org{i}.example.com'
    root = org/'peerOrganizations'/name
    msp = root/f'users/Admin@{name}/msp'
    ccp = root/f'connection-org{i}.json'
    cfg = json.loads(ccp.read_text())
    for section, scheme, ports in [('peers','grpcs','peer_ports'),('certificateAuthorities','https','ca_ports')]:
        expected = f"{scheme}://localhost:{env[ports][i-1]}"
        if [o['url'] for o in cfg[section].values()] != [expected]:
            raise ValueError(expected)
    refs[name] = dict(profile=str(ccp),cert=one(msp/'signcerts'),key=one(msp/'keystore'))
out = base/'runtime/generated_configs'
out.mkdir(exist_ok=True)
(out/'admins.json').write_text(json.dumps(refs,indent=2),encoding='utf8')
print('Verified profiles and unique admin references:',list(refs))
