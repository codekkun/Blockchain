"""Operate a dedicated Compose project, or a local Linux network when opted in."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import urllib.request

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
NATIVE_CONFIG = os.environ.get("FEDCHAIN_NATIVE_CONFIG")
# Linux Python and Node use CLOCK_MONOTONIC. Anchor once in the manager so
# sampling, workload and the Org1 log reader share a timeline across NTP steps.
OFFSET_MS = (time.time_ns() - time.monotonic_ns()) // 1_000_000 if NATIVE_CONFIG else None


def millis():
    if OFFSET_MS is not None:
        return OFFSET_MS + time.monotonic_ns() // 1_000_000
    return time.time_ns() // 1_000_000


LAB = ROOT / (".native-lab" if NATIVE_CONFIG else ".lab")
MODULES = ROOT / ".deps/caliper/node_modules"
PROJECT = "fedchain22"
COMPOSE = ["docker", "compose", "-p", PROJECT, "-f", str(HERE / "compose.yaml")]
TOOLS = COMPOSE + ["exec", "-T", "tools", "bash", "/experiment/network.sh"]
if NATIVE_CONFIG:
    TOOLS = ["env", "FC_NATIVE=1", f"FC_LAB={LAB}", f"FC_EXPERIMENT={HERE}",
             f"FC_SRC={ROOT / 'fabric22/fabric-samples'}", f"FABRIC_CFG_PATH={LAB / 'config'}",
             "bash", str(HERE / "network.sh")]
PEER = "peer0.org1.example.com"
LEDGERS = {key: f"{PROJECT}_{key}" for key in ("orderer", "peer1", "peer2")}
OWNER = LAB / "batch.json"
GENERATED = {
    "builder", "configtx", "organizations", "package", "channel.tx", "config.block",
    "connection.json", "current.json", "fedchain.tgz", "fedchain.tgz.tmp", "genesis.block",
    "initialized", "mychannel.block", "network.json", "org1.tx", "org2.tx",
    "org1anchor.tx", "org2anchor.tx",
}


@contextmanager
def exclusive():
    """Serialize operations that can change the lab, including config restores."""
    if LAB.is_symlink() or LAB.resolve() != LAB.absolute():
        raise RuntimeError("Refusing a redirected experiment directory")
    LAB.mkdir(exist_ok=True, mode=0o700)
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


def check_scope():
    """Reject other checkouts, foreign volumes and unexpected Compose overrides."""
    if LAB.resolve() != ROOT.resolve() / ".lab":
        raise RuntimeError("Refusing a redirected .lab directory")
    config = json.loads(output(*COMPOSE, "config", "--format", "json"))
    managed = {key: v["name"] for key, v in config["volumes"].items() if not v.get("external")}
    if config["name"] != PROJECT or managed != LEDGERS:
        raise RuntimeError("Unexpected project or ledger volume configuration")
    ids = output("docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={PROJECT}").split()
    if ids:
        for container in json.loads(output("docker", "inspect", *ids)):
            labels = container["Config"]["Labels"]
            if Path(labels.get("com.docker.compose.project.working_dir", "")).resolve() != HERE:
                raise RuntimeError("A different checkout owns the FedChain network")
    existing = set(output("docker", "volume", "ls", "-q").split()).intersection(LEDGERS.values())
    if existing:
        for volume in json.loads(output("docker", "volume", "inspect", *sorted(existing))):
            labels = volume.get("Labels") or {}
            key = labels.get("com.docker.compose.volume")
            if labels.get("com.docker.compose.project") != PROJECT or LEDGERS.get(key) != volume["Name"]:
                raise RuntimeError("Unrecognized ledger volume " + volume["Name"])
    return existing


def clean():
    """Called under exclusive(). Keep results, the lock, and external Go caches."""
    check_scope()
    targets = [LAB / name for name in GENERATED]
    for path in targets:
        if path.resolve() != LAB.resolve() / path.name or path.is_symlink():
            raise RuntimeError(f"Refusing redirected deployment artifact: {path}")
    subprocess.run(COMPOSE + ["down", "--volumes"], check=True)
    if check_scope():
        raise RuntimeError("Ledger removal incomplete; retaining local deployment state")
    for path in targets:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    OWNER.unlink(missing_ok=True)
    print("Removed fedchain22 ledgers and generated deployment files. Results retained.", flush=True)


def owner():
    return json.loads(OWNER.read_text(encoding="utf8")) if OWNER.is_file() else {}


@contextmanager
def batch_network(folder, previous=None, keep=False):
    """Hold exclusive() in the caller. A failed run or report must remain resumable."""
    if NATIVE_CONFIG:
        from native import network
        with network(folder, previous, keep):
            yield
        return
    volumes = check_scope()
    active = owner()
    state = {"folder": str(folder.resolve()), "previous": str(previous.resolve()) if previous else None}
    if active.get("folder") == state["folder"]:
        if active.get("previous") != state["previous"]:
            raise RuntimeError("Use the original --previous argument when resuming")
    elif (folder / "plan.json").exists():
        raise RuntimeError("Original ledger unavailable; cannot resume on a fresh network")
    elif previous:
        if not active.get("kept") or active.get("folder") != state["previous"]:
            raise RuntimeError("--previous needs the preceding batch retained with --keep-ledger")
    elif active or volumes or (LAB / "initialized").exists():
        raise RuntimeError("Existing deployment: resume its batch or inspect before running lab.py clean")
    if ((folder / "plan.json").exists() or previous) and (
            volumes != set(LEDGERS.values()) or not (LAB / "initialized").exists()):
        raise RuntimeError("Incomplete ledger or deployment; refusing to mix networks")
    temp = OWNER.with_suffix(".tmp")
    temp.write_text(json.dumps(state), encoding="utf8")
    temp.replace(OWNER)
    up()
    yield
    # Intentionally outside finally: audit, report and export errors retain the exact ledger.
    if owner() != state:
        raise RuntimeError("Ledger ownership changed during the campaign")
    if keep:
        OWNER.write_text(json.dumps(dict(state, kept=True)), encoding="utf8")
        print("Ledger retained by --keep-ledger", flush=True)
    else:
        clean()


def node_env(**extra):
    env = dict(os.environ, NODE_PATH=str(MODULES), NODE_OPTIONS="--dns-result-order=ipv4first", **extra)
    env.pop("FC_MONOTONIC_OFFSET", None)
    if OFFSET_MS is not None:
        env["FC_MONOTONIC_OFFSET"] = str(OFFSET_MS)
    return env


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
    result = json.loads(output(*TOOLS, "batch", str(count), timeout, timeout=150))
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
    check_discovery()


def check_discovery():
    print(status())
    # After restarting a native ledger, gossip can need a full reconnect interval.
    for attempt in range(60 if NATIVE_CONFIG else 15):
        probe = subprocess.run(["node", str(HERE / "blocks.js"), "--ready"], env=node_env(),
                               capture_output=True, timeout=30)
        if probe.returncode == 0:
            return
        time.sleep(1)
    raise RuntimeError(probe.stderr.decode(errors="replace"))


if __name__ == "__main__":
    args = sys.argv[1:]
    if NATIVE_CONFIG and args == ["clean"]:
        from native import clean
        with exclusive():
            clean()
        sys.exit(0)
    if NATIVE_CONFIG and args != ["status"]:
        raise SystemExit("Native processes belong to a batch. Use run.py or dynamic.py.")
    if args == ["status"]:
        print(status())
    else:
        with exclusive():
            if args == ["up"]:
                check_scope()
                up()
            elif args == ["clean"]:
                clean()
            elif args == ["stop"]:
                subprocess.run(COMPOSE + ["stop"], check=True)
            elif len(args) == 3 and args[0] == "batch":
                print(status(batch(*args[1:]) + 1))
            else:
                raise SystemExit("usage: python experiments/lab.py up|status|batch COUNT TIMEOUT|stop|clean")
