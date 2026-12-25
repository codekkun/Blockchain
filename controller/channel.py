from pathlib import Path
import subprocess,sys
root=Path(__file__).resolve().parents[1]
def run(action,out,live=False):
    out=Path(out).resolve()
    import re
    search=action=='status' and re.fullmatch(r'results/02_saturation/search_[0-9]{3,}/01_coarse/cpu_(050|025|015)/batch_[0-9]{3,}/(warmup|raw)/tps[123]00/attempt_[0-9]+/ledger/(pre|post)',out.relative_to(root).as_posix())
    search=search or (action=='status' and re.fullmatch(r'results/02_saturation/search_003/02_fine/batch_001/raw/tps1[13579]0/attempt_01/ledger/(pre|post)',out.relative_to(root).as_posix()))
    adaptive=any(out.is_relative_to(root/'results/03_adaptive'/v/'static_load') for v in ('strategy_1/v001','strategy_2/v002','strategy_3/v001'))
    if live and not adaptive:raise ValueError(out)
    if not (adaptive or search or out.is_relative_to(root/'artifacts') or (action=='status' and out.is_relative_to(root/'results/02_saturation/02_coarse/batch_001/raw')) or any(out.is_relative_to(root/'results/01_figure7'/batch/'raw') for batch in ('batch_001','batch_002','batch_003'))) or str(action) not in ('10','20','30','40','50','status'):
        raise ValueError(action)
    out.mkdir(parents=True,exist_ok=False)
    with (out/'channel.log').open('w') as f:
        subprocess.run(['docker','run','--rm','--name','fcfresh-admin','--network','fcfresh_test',
          '-v',str(root/'runtime/fabric-samples/blockchain-network')+':/samples/blockchain-network:ro',
          '-v',str(root/'controller')+':/controller:ro','-v',str(out)+':/audit',
          '-w','/samples/blockchain-network','hyperledger/fabric-tools:2.2.15','bash','/controller/channel.sh',str(action),'live' if live else 'normal'],
          stdout=f,stderr=subprocess.STDOUT,check=True)
if __name__=='__main__':
    run(*sys.argv[1:])
