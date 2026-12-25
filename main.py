"""FedChainFresh 离线测试与第 4 步入口。"""
import argparse
import subprocess
import sys
from pathlib import Path

if __name__ == "__main__":
    root=Path(__file__).resolve().parent
    parser=argparse.ArgumentParser()
    sub=parser.add_subparsers(dest="command",required=True)
    sub.add_parser("test").add_argument("module")
    sub.add_parser("figure7").add_argument("--batch",required=True,choices=["batch_001","batch_002","batch_003"])
    sub.add_parser("smoke")
    sub.add_parser("audit").add_argument("run_id")
    sub.add_parser("channel").add_argument("value",choices=["status","10","20","30","40","50"])
    sub.add_parser("strategy3")
    sub.add_parser("strategy2")
    sub.add_parser("strategy1").add_argument("--explore-210",action="store_true")
    sat=sub.add_parser("saturation")
    group=sat.add_mutually_exclusive_group(required=True)
    group.add_argument("--fine-approved",choices=["search_003"])
    group.add_argument("--start")
    group.add_argument("--resume")
    group.add_argument("--recover-warmup")
    group.add_argument("--plan-only",action="store_true")
    sat.add_argument("--capacity",required=True,choices=["10"])
    args=parser.parse_args()
    if args.command=="strategy3":
        from experiments.adaptive3 import execute
        sys.exit(execute())
    if args.command=="strategy2":
        from experiments.adaptive2 import execute
        sys.exit(execute())
    if args.command=="strategy1":
        from experiments.adaptive1 import execute
        sys.exit(execute(args.explore_210))
    if args.command=="saturation" and args.fine_approved:
        from experiments.saturation_search.fine import execute
        sys.exit(execute(args.fine_approved))
    if args.command=="saturation":
        sys.exit(subprocess.call([sys.executable,"-B","-m","experiments.saturation",args.capacity, *(["--plan-only"] if args.plan_only else (["--start",args.start] if args.start else (["--resume",args.resume] if args.resume else ["--recover-warmup",args.recover_warmup])))],cwd=root))
    if args.command=="figure7":
        sys.exit(subprocess.call([sys.executable,"-B","-m","experiments.figure7",args.batch],cwd=root))
    if args.command=="test":
        sys.exit(subprocess.call([sys.executable,"-B","-m","tests.test_interface",args.module],cwd=root))
    if args.command=="channel":
        from controller.channel import run
        from datetime import datetime
        folder=root/'artifacts/debug'/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        print(folder,flush=True)
        run(args.value,folder)
    else:
        if args.command=="smoke":
            subprocess.run([sys.executable,'-B','benchmark/smoke.py'],cwd=root,check=True)
            sys.exit(0)
        else:
            folder=(root/'artifacts/smoke_tests'/args.run_id).resolve()
        if folder.parent!=root/'artifacts/smoke_tests' or not (folder/'post/peer1.json').is_file():
            parser.error('缺少已完成的冒烟目录')
        if not (folder/'ledger.json').exists():
            subprocess.run(['node',str(root/'monitor/ledger.cjs'),str(folder)],cwd=root/'runtime/caliper',check=True)
        subprocess.run([sys.executable,'-B','monitor/audit.py',str(folder)],cwd=root,check=True)
