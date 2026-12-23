from pathlib import Path
import hashlib, json, difflib, re, shutil, subprocess

root = Path(__file__).resolve().parents[1]
up = root/'upstream'
author = up/'FedChain/on-chain'
official = up/'fabric-samples'
out = root/'runtime/fabric-samples'
log = root/'artifacts/setup'
commit = subprocess.check_output(['git','-C',str(official),'rev-parse','HEAD'],text=True).strip()
versions = {'FedChain':'eb62d9f6d51e09b8818fc4520b5d0f9d88b7a126','fabric-samples':commit}
if commit != 'e1c4fffee456651c21221a13ea321fdb68dd82dd':
    raise SystemExit('unexpected official commit')
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def save(path, obj):
    path.write_text(json.dumps(obj,indent=2)+'\n',encoding='utf8',newline='\n')
keys = ['chaincode/fedchain/go/contracts.go','chaincode/fedchain/go/access_control.go','caliper-workspace/workload/upload.js']
hashes = {k:sha(author/k) for k in keys}
if any(v.upper() not in (root/'docs/配置来源.md').read_text(encoding='utf8') for v in hashes.values()):
    raise SystemExit('author hash mismatch')
if out.exists():
    if not (log/'merge.json').exists() or any(sha(out/k)!=v for k,v in hashes.items()):
        raise SystemExit('incomplete or modified workspace')
    print('Protected hashes verified. Existing workspace preserved.')
    raise SystemExit()
shutil.copytree(official,out,ignore=shutil.ignore_patterns('.git'))
manifest = {}
for name in ('blockchain-network','caliper-workspace','chaincode/fedchain'):
    shutil.copytree(author/name,out/name,dirs_exist_ok=True)
    for f in (author/name).rglob('*'):
        if f.is_file():
            k=f.relative_to(author).as_posix()
            manifest[k]=sha(f)
            if sha(out/k)!=manifest[k]:
                raise SystemExit(k)
patch=[]
def edit(name, fn):
    f=out/'blockchain-network'/name
    a=f.read_text(encoding='utf8')
    b=fn(a)
    patch.extend(difflib.unified_diff(a.splitlines(True),b.splitlines(True),'a/'+name,'b/'+name))
    f.write_text(b,encoding='utf8',newline='\n')
def compose(s,tag):
    s=s.split('\n  cli:')[0].replace('$IMAGE_TAG',tag).replace('container_name: ','container_name: fcfresh-')
    s=s.replace('CORE_PEER_ID=peer','CORE_PEER_ID=fcfresh-peer').replace('      - CORE_PEER_PROFILE_ENABLED=true','      - CORE_PEER_PROFILE_ENABLED=true\n      - CORE_CHAINCODE_BUILDER=hyperledger/fabric-ccenv:2.2.15\n      - CORE_CHAINCODE_GOLANG_RUNTIME=hyperledger/fabric-baseos:2.2.15')
    return re.sub(r'(?m)^      - "?(\d{4}):(\d{4})"?$',r'      - "127.0.0.1:1\1:\2"',s)
edit('docker/docker-compose-ca.yaml',lambda s:compose(s,'1.5.7'))
edit('docker/docker-compose-test-net.yaml',lambda s:compose(s,'2.2.15'))
edit('organizations/ccp-generate.sh',lambda s:s.replace('PORT=','PORT=1'))
edit('organizations/fabric-ca/registerEnroll.sh',lambda s:s.replace('  set -x','  :'))
(log/'network.patch').write_text(''.join(patch),encoding='utf8',newline='\n')
save(up/'versions.json',versions)
save(up/'checksums.json',hashes)
save(log/'merge.json',manifest)
print(len(manifest), hashes)
