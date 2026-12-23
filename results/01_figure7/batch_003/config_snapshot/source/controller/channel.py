from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parents[1]
def run(action,out):
    out=Path(out).resolve()
    if not (out.is_relative_to(root/'artifacts') or any(out.is_relative_to(root/'results/01_figure7'/batch/'raw') for batch in ('batch_001','batch_002','batch_003'))) or str(action) not in ('10','20','30','40','50','status'):
        raise ValueError(action)
    out.mkdir(parents=True,exist_ok=False)
    with (out/'channel.log').open('w') as f:
        subprocess.run(['docker','run','--rm','--name','fcfresh-admin','--network','fcfresh_test',
          '-v',str(root/'runtime/fabric-samples/blockchain-network')+':/samples/blockchain-network:ro',
          '-v',str(root/'controller')+':/controller:ro','-v',str(out)+':/audit',
          '-w','/samples/blockchain-network','hyperledger/fabric-tools:2.2.15','bash','/controller/channel.sh',str(action)],
          stdout=f,stderr=subprocess.STDOUT,check=True)
if __name__=='__main__':
    run(*sys.argv[1:])
