"""Run Fabric 2.2 on loopback under an ordinary Linux account. No daemon or sudo."""

from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from threading import Thread

import lab

PORTS = (7050, 7051, 7052, 9051, 9052, 19440, 19441, 19442)
EXTRA = {"config", "nodes", "orderer.log", "org1.log", "org2.log", "org1-commits.jsonl"}
TOOLS = ("peer", "orderer", "cryptogen", "configtxgen", "configtxlator")


def versions():
    binaries = {name: hashlib.sha256(Path(shutil.which(name)).read_bytes()).hexdigest() for name in TOOLS}
    return dict(backend="native", clock="CLOCK_MONOTONIC, Org1 log receipt", docker=None, images="[]", binaries=binaries,
                fabric=lab.output("peer", "version"), go=lab.output("go", "version").strip(),
                jq=lab.output("jq", "--version").strip())


def follow_peer(stream, log, stamps):
    """Record log delivery, keeping Fabric's separate wall-clock timestamp intact."""
    for line in stream:
        if b"Committed block" in line and b"[mychannel]" in line:
            stamp = lab.millis()
            match = re.search(rb"\[mychannel\] Committed block \[(\d+)\]", line)
            if match:
                print(json.dumps([int(match[1]), stamp]), file=stamps, flush=True)
            log.write(line)
            log.flush()
        else:
            log.write(line)


def commit_log(dest, start, end):
    """Use heights, not wall-clock grep, to select exactly this trial."""
    with (lab.LAB / "org1.log").open("rb") as src, dest.open("wb") as out:
        for line in src:
            m = re.search(rb"\[mychannel\] Committed block \[(\d+)\]", line)
            if m and start <= int(m[1]) < end:
                out.write(line)
    with (lab.LAB / "org1-commits.jsonl").open() as src, (dest.parent / "observed.jsonl").open("w") as out:
        for line in src:
            if start <= json.loads(line)[0] < end:
                out.write(line)


def preflight():
    if sys.platform != "linux" or os.geteuid() == 0:
        raise RuntimeError("Use an ordinary Linux or WSL2 account for native runs")
    if not (Path(lab.NATIVE_CONFIG) / "orderer.yaml").is_file():
        raise ValueError("FEDCHAIN_NATIVE_CONFIG must point to the Fabric 2.2.15 config directory")
    for name in (*TOOLS, "jq", "go", "node", "bash"):
        if not shutil.which(name):
            raise RuntimeError(f"Missing dependency: {name}")
    for name in ("peer", "orderer"):
        if not re.search(r"Version:\s+2\.2\.15\b", lab.output(name, "version")):
            raise RuntimeError(f"{name} must be version 2.2.15")
    for port in PORTS:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError as exc:
                raise RuntimeError(f"Native Fabric needs free loopback port {port}") from exc


def configure():
    parent = lab.LAB / "config"
    parent.mkdir(exist_ok=True)
    shutil.copyfile(Path(lab.NATIVE_CONFIG) / "orderer.yaml", parent / "orderer.yaml")
    core = (lab.ROOT / "fabric22/fabric-samples/blockchain-network/builder/core.yaml").read_text()
    builder = json.dumps(str(lab.LAB / "builder"))
    core = core.replace("path: /builder", f"path: {builder}")
    core = core.replace("endpoint: unix:///var/run/docker.sock", 'endpoint: ""')
    (parent / "core.yaml").write_text(core)


def orderer_env():
    ident = lab.LAB / "organizations/ordererOrganizations/example.com/orderers/orderer.example.com"
    tls = ident / "tls"
    data = lab.LAB / "nodes/orderer"
    return dict(ORDERER_GENERAL_LISTENADDRESS="127.0.0.1", ORDERER_GENERAL_LISTENPORT="7050",
                ORDERER_GENERAL_BOOTSTRAPMETHOD="file", ORDERER_GENERAL_BOOTSTRAPFILE=lab.LAB / "genesis.block",
                ORDERER_GENERAL_LOCALMSPID="OrdererMSP", ORDERER_GENERAL_LOCALMSPDIR=ident / "msp",
                ORDERER_GENERAL_TLS_ENABLED="true", ORDERER_GENERAL_TLS_PRIVATEKEY=tls / "server.key",
                ORDERER_GENERAL_TLS_CERTIFICATE=tls / "server.crt", ORDERER_GENERAL_TLS_ROOTCAS=f"[{tls}/ca.crt]",
                ORDERER_GENERAL_CLUSTER_CLIENTCERTIFICATE=tls / "server.crt",
                ORDERER_GENERAL_CLUSTER_CLIENTPRIVATEKEY=tls / "server.key",
                ORDERER_GENERAL_CLUSTER_ROOTCAS=f"[{tls}/ca.crt]",
                ORDERER_OPERATIONS_LISTENADDRESS="127.0.0.1:19440", ORDERER_METRICS_PROVIDER="prometheus",
                ORDERER_FILELEDGER_LOCATION=data / "blocks", ORDERER_CONSENSUS_WALDIR=data / "wal",
                ORDERER_CONSENSUS_SNAPDIR=data / "snapshots")


def peer_env(i):
    org = f"org{i}.example.com"
    name = "peer0." + org
    ident = lab.LAB / "organizations/peerOrganizations" / org / "peers" / name
    tls = ident / "tls"
    port = 7051 if i == 1 else 9051
    addr = f"localhost:{port}"
    return dict(CORE_PEER_ID=name, CORE_PEER_LOCALMSPID=f"Org{i}MSP",
                CORE_PEER_ADDRESS=addr, CORE_PEER_LISTENADDRESS=f"127.0.0.1:{port}",
                CORE_PEER_CHAINCODEADDRESS=f"localhost:{port+1}",
                CORE_PEER_CHAINCODELISTENADDRESS=f"127.0.0.1:{port+1}",
                CORE_PEER_GOSSIP_EXTERNALENDPOINT=addr, CORE_PEER_GOSSIP_BOOTSTRAP=addr,
                CORE_PEER_GOSSIP_USELEADERELECTION="true", CORE_PEER_GOSSIP_ORGLEADER="false",
                CORE_PEER_MSPCONFIGPATH=ident / "msp", CORE_PEER_FILESYSTEMPATH=lab.LAB / f"nodes/org{i}",
                CORE_PEER_TLS_ENABLED="true", CORE_PEER_TLS_CERT_FILE=tls / "server.crt",
                CORE_PEER_TLS_KEY_FILE=tls / "server.key", CORE_PEER_TLS_ROOTCERT_FILE=tls / "ca.crt",
                CORE_OPERATIONS_LISTENADDRESS=f"127.0.0.1:{19440+i}", CORE_METRICS_PROVIDER="prometheus",
                CORE_PEER_PROFILE_ENABLED="false")


def stop(proc):
    # Every node and its external chaincode child own one private process group.
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
    except ProcessLookupError:
        proc.wait()


def start(stack, name, argv, settings):
    out = stack.enter_context((lab.LAB / f"{name}.log").open("ab"))
    env = dict(os.environ, TZ="UTC", FABRIC_CFG_PATH=str(lab.LAB / "config"), FABRIC_LOGGING_SPEC="info",
               **{key: str(value) for key, value in settings.items()})
    if name == "org1":
        stamps = stack.enter_context((lab.LAB / "org1-commits.jsonl").open("a"))
    proc = subprocess.Popen(argv, env=env, cwd=lab.LAB, start_new_session=True,
                            stdout=subprocess.PIPE if name == "org1" else out, stderr=subprocess.STDOUT)
    if name == "org1":
        thread = Thread(target=follow_peer, args=(proc.stdout, out, stamps), daemon=True)
        thread.start()
        stack.callback(proc.stdout.close)
        stack.callback(thread.join, 10)
    stack.callback(stop, proc)
    return proc


def clean():
    if not lab.NATIVE_CONFIG or lab.LAB.resolve() != lab.ROOT / ".native-lab":
        raise RuntimeError("Refusing to remove a non-native deployment")
    if not lab.owner().get("native"):
        raise RuntimeError("Missing native ownership record")
    targets = [lab.LAB / name for name in lab.GENERATED | EXTRA]
    if any(p.is_symlink() or p.resolve().parent != lab.LAB for p in targets):
        raise RuntimeError("Redirected deployment file")
    for p in targets:
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink(missing_ok=True)
    lab.OWNER.unlink()


@contextmanager
def network(folder, previous, keep):
    preflight()
    if previous:
        raise ValueError("Use a standalone batch for native runs")
    state = dict(native=True, folder=str(folder.resolve()))
    if lab.owner() != state:
        if (folder / "plan.json").exists() or any(p.name != "operation.lock" for p in lab.LAB.iterdir()):
            raise RuntimeError("Refusing to mix native deployments. Resume the original batch or inspect .native-lab")
        lab.OWNER.write_text(json.dumps(state))
    if (folder / "plan.json").exists() and not all((lab.LAB / p).exists() for p in (
            "initialized", "nodes/orderer", "nodes/org1", "nodes/org2", "organizations", "genesis.block")):
        raise RuntimeError("Missing deployment for an existing batch")
    configure()
    subprocess.run(lab.TOOLS + ["prepare"], check=True)
    lab.connection()
    with ExitStack() as stack:
        nodes = [start(stack, "orderer", ["orderer"], orderer_env())]
        nodes.extend(start(stack, f"org{i}", ["peer", "node", "start"], peer_env(i)) for i in (1, 2))
        for _ in range(90):
            if any(proc.poll() is not None for proc in nodes):
                raise RuntimeError("Fabric process stopped. See .native-lab/orderer.log, org1.log and org2.log")
            try:
                lab.output(*lab.TOOLS, "ready", timeout=3)
                break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                time.sleep(.25)
        else:
            raise TimeoutError("Fabric listeners unavailable")
        lab.ready()
        if not (lab.LAB / "initialized").exists():
            subprocess.run(lab.TOOLS + ["deploy"], check=True)
        subprocess.run(lab.TOOLS + ["anchors"], check=True)
        lab.check_discovery()
        yield
    if not keep:
        if lab.owner() != state:
            raise RuntimeError("Native batch owner changed")
        clean()
