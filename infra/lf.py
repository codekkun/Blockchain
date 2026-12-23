from pathlib import Path
base = Path(__file__).resolve().parents[1]/'runtime/fabric-samples/blockchain-network/scripts'
for name in ('envVar.sh','utils.sh','configUpdate.sh','setAnchorPeer.sh'):
    path = base/name
    original = path.read_bytes()
    if b'\r\n' in original:
        path.write_bytes(original.replace(b'\r\n',b'\n'))
        print(name)
