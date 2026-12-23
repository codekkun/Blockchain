"""Build from the exact Fabric package in an isolated Docker context."""
import hashlib, json, subprocess, tarfile, tempfile, shutil
from pathlib import Path
root = Path(__file__).resolve().parents[1]
pkg = root/'runtime/fabric-samples/blockchain-network/channel-artifacts/fedchain.tar.gz'
digest = hashlib.sha256(pkg.read_bytes()).hexdigest()
with tarfile.open(pkg) as t:
    label = json.load(t.extractfile('metadata.json'))['label']
    if label != 'fcfresh_fedchain_1':
        raise ValueError(label)
    with tarfile.open(fileobj=t.extractfile('code.tar.gz')) as src:
        for key, value in json.loads((root/'upstream/checksums.json').read_text()).items():
            if key.endswith('.go') and hashlib.sha256(src.extractfile('src/'+Path(key).name).read()).hexdigest()!=value:
                raise ValueError(key)
tags = []
for n in (1,2):
    name = f'dev-fcfresh-peer0.org{n}.example.com-{label}-{digest}'
    tags.extend(['-t',name+'-'+hashlib.sha256(name.encode()).hexdigest()])
with tempfile.TemporaryDirectory(dir=root/'runtime') as ctx:
    shutil.copy(pkg,ctx)
    shutil.copy(root/'infra/chaincode.Dockerfile',Path(ctx)/'Dockerfile')
    subprocess.run(['docker','build','--network=none','--progress=plain',*tags,ctx],check=True)
print('Package:',label+':'+digest)
