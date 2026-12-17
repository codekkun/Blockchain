"""Operate only the fedchain22 compose project; no global reset or pruning."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LAB = ROOT / ".lab"
MODULES = ROOT / ".deps/caliper/node_modules"
COMPOSE = ["docker", "compose", "-f", str(HERE / "compose.yaml")]
TOOLS = COMPOSE + ["exec", "-T", "tools", "bash", "/experiment/network.sh"]
PEER = "peer0.org1.example.com"


@contextmanager
def exclusive():
    """Serialize operations that can change the lab, including config restores."""
    LAB.mkdir(exist_ok=True)
    with (LAB / "operation.lock").open("a+b") as lock:
        try:
            if os.name == "nt":
                import msvcrt
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Another experiment or network operation is running") from exc
        yield


def output(*args, timeout=60):
    return subprocess.check_output(args, text=True, encoding="utf8", timeout=timeout)


def node_env(**extra):
    return dict(os.environ, NODE_PATH=str(MODULES), NODE_OPTIONS="--dns-result-order=ipv4first", **extra)


def connection():
    org = LAB / "organizations/peerOrganizations/org1.example.com"
    identity = "Admin@org1.example.com"
    msp = org / "users" / identity / "msp"
    key, = (msp / "keystore").glob("*_sk")
    cert, = (msp / "signcerts").glob("*.pem")
    root = (org / "peers" / PEER / "tls/ca.crt").read_text()
    profile = {
        "name": "fedchain22", "version": "1.0.0", "client": {"organization": "Org1"},
        "organizations": {"Org1": {"mspid": "Org1MSP", "peers": [PEER]}},
        "peers": {PEER: {"url": "grpcs://localhost:7051", "tlsCACerts": {"pem": root},
                         "grpcOptions": {"ssl-target-name-override": PEER, "hostnameOverride": PEER}}},
    }
    ccp = LAB / "connection.json"
    ccp.write_text(json.dumps(profile), encoding="utf8")
    config = {
        "name": "fedchain22", "version": "2.0.0", "caliper": {"blockchain": "fabric"},
        "channels": [{"channelName": "mychannel", "contracts": [{"id": "fedchain"}]}],
        "organizations": [{
            "mspid": "Org1MSP",
            "identities": {"certificates": [{"name": identity,
                "clientPrivateKey": {"path": str(key)}, "clientSignedCert": {"path": str(cert)}}]},
            "connectionProfile": {"path": str(ccp), "discover": True}
        }]
    }
    (LAB / "network.json").write_text(json.dumps(config, indent=2), encoding="utf8")


def status(min_height=0, timeout=180):
    deadline = time.monotonic() + timeout
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while True:
        raw = output(*TOOLS, "status")
        peers = [json.loads(x) for x in re.findall(r"Blockchain info: (\{.*?\})", raw)]
        with opener.open("http://127.0.0.1:19440/metrics", timeout=5) as response:
            match = re.search(r'^ledger_blockchain_height\{channel="mychannel"\} (\S+)',
                              response.read().decode(), re.MULTILINE)
        orderer = int(float(match[1])) if match else -1
        if len(peers) == 2 and peers[0] == peers[1] and int(peers[0]["height"]) == orderer >= min_height:
            return peers[0]
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Ledger not in sync at height {min_height}, orderer={orderer}: {raw}")
        time.sleep(1)


def batch(count, timeout="4s"):
    result = json.loads(output(*TOOLS, "batch", str(count), timeout))
    return int(result["block"])


def ready():
    """An open TCP port can precede the first Raft election by several seconds."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(60):
        try:
            with opener.open("http://127.0.0.1:19440/metrics", timeout=3) as response:
                metrics = response.read().decode()
            leaders = dict(re.findall(r'^consensus_etcdraft_is_leader\{channel="([^"]+)"\} (\S+)',
                                      metrics, re.MULTILINE))
            needed = {"system-channel"}
            if (LAB / "initialized").exists() or "mychannel" in leaders:
                needed.add("mychannel")
            if all(float(leaders.get(c, 0)) == 1 for c in needed):
                output(*TOOLS, "ready")
                return
        except (OSError, subprocess.CalledProcessError):
            pass
        time.sleep(1)
    raise RuntimeError("Raft leader or peer unavailable; inspect docker compose logs")


def up():
    LAB.mkdir(exist_ok=True)
    # These two caches may already exist from a standalone tools build.
    for name in ("fedchain22-gocache", "fedchain22-buildcache"):
        output("docker", "volume", "create", name)
    subprocess.run(COMPOSE + ["up", "-d", "tools"], check=True)
    if not (LAB / "initialized").exists():
        subprocess.run(TOOLS + ["prepare"], check=True)
    connection()
    subprocess.run(COMPOSE + ["up", "-d"], check=True)
    ready()
    if not (LAB / "initialized").exists():
        subprocess.run(TOOLS + ["deploy"], check=True)
    subprocess.run(TOOLS + ["anchors"], check=True)
    print(status())
    for attempt in range(15):
        probe = subprocess.run(["node", str(HERE / "blocks.js"), "--ready"], env=node_env(),
                               capture_output=True, timeout=30)
        if probe.returncode == 0:
            return
        time.sleep(1)
    raise RuntimeError(probe.stderr.decode(errors="replace"))


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["status"]:
        print(status())
    else:
        with exclusive():
            if args == ["up"]:
                up()
            elif args == ["stop"]:
                subprocess.run(COMPOSE + ["stop"], check=True)
            elif len(args) == 3 and args[0] == "batch":
                print(status(batch(*args[1:]) + 1))
            else:
                raise SystemExit("usage: python experiments/lab.py up|status|batch COUNT TIMEOUT|stop")
