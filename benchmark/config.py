import json,shutil,hashlib
from pathlib import Path
root=Path(__file__).resolve().parents[1]
rt=root/'runtime'
client=rt/'caliper'
workspace=rt/'fabric-samples/caliper-workspace'
def generate():
    refs=json.loads((rt/'generated_configs/admins.json').read_text())
    profile={}
    orgs=[]
    for n,ref in refs.items():
        part=json.loads(Path(ref['profile']).read_text())
        if not profile: profile=part
        for section in ['organizations','peers','certificateAuthorities']:
            profile[section].update(part[section])
        orgs.append(dict(mspid='Org'+n[3]+'MSP',identities=dict(certificates=[dict(name='Admin@'+n,clientPrivateKey=dict(path=ref['key']),clientSignedCert=dict(path=ref['cert']))]),connectionProfile=dict(path='profile.json',discover=False)))
    host='orderer.example.com'
    pem=(rt/'fabric-samples/blockchain-network/organizations/ordererOrganizations/example.com/orderers/orderer.example.com/tls/ca.crt').read_text()
    profile['orderers']={host:dict(url='grpcs://127.0.0.1:17050',tlsCACerts=dict(pem=pem),grpcOptions={'ssl-target-name-override':host,'hostnameOverride':host})}
    for peer in profile['peers'].values(): peer['url']=peer['url'].replace('localhost','127.0.0.1')
    profile['channels']={'mychannel':dict(orderers=[host],peers={k:dict(endorsingPeer=True,chaincodeQuery=True,ledgerQuery=True,eventSource=True) for k in profile['peers']})}
    net=dict(name='fcfresh',version='2.0.0',caliper=dict(blockchain='fabric'),channels=[dict(channelName='mychannel',contracts=[dict(id='fedchain')])],organizations=orgs)
    for name,data in [('network.yaml',net),('profile.json',profile)]:
        (client/name).write_text(json.dumps(data,indent=2),encoding='utf8')
    js=workspace/'workload/upload.js'
    if hashlib.sha256(js.read_bytes()).hexdigest()!=json.loads((root/'upstream/checksums.json').read_text())['caliper-workspace/workload/upload.js']: raise ValueError('upload.js')
    (client/'workload').mkdir(exist_ok=True)
    shutil.copyfile(js,client/'workload/upload.js')
    bench=(workspace/'benchmarks/myAssetBenchmark.yaml').read_text().split('monitors:')[0].replace('contractId: federated','contractId: fedchain')
    (client/'smoke.yaml').write_text(bench,encoding='utf8',newline='\n')
if __name__=='__main__': generate()
